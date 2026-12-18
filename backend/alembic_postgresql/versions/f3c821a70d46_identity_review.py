"""Enforce login budgets at the PostgreSQL boundary and recheck workspace reads."""

from alembic import op

revision = "f3c821a70d46"
down_revision = "e5a91c7d4b02"
branch_labels = depends_on = None


WORKSPACE_TABLES = (
    "brew_template_run", "brew_review", "brew_observation", "experiment_variant", "brew_session",
    "recipe_step", "coffee_preferred_recipe", "brew_experiment", "brew_correction_grant", "tasting",
    "recipe_version", "recipe_favorite", "inventory_event", "coffee_photo", "visit_photo", "recipe",
    "import_source_record", "cupping_session", "coffee_tasting_note", "coffee_bag", "visit",
    "import_batch", "idempotency_key", "coffee", "roaster", "equipment",
    "sync_operation", "sync_device", "sync_change", "sync_workspace_state",
)


def replace(signature: str, result: str, body: str, *, stable: bool = False) -> None:
    # CREATE OR REPLACE preserves the explicit grants from the previous revisions.
    op.execute(f"""CREATE OR REPLACE FUNCTION public.bl_{signature} RETURNS {result}
        LANGUAGE plpgsql {"STABLE" if stable else "VOLATILE"} SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $fn$
        {body}
        $fn$""")


def credentials() -> None:
    # Match the application's Argon2id v19 PHC with 16-byte salt and 32-byte output.
    replace("challenge(email_key text)", "text", r"""
    BEGIN
      RETURN (SELECT array_to_string((string_to_array(password_hash, '$'))[1:5], '$')
              FROM public.user_account WHERE email_normalized=email_key
                AND password_hash ~ '^\$argon2id\$v=19\$m=[1-9][0-9]{0,5},t=[1-9][0-9]?,p=[1-9][0-9]?\$[A-Za-z0-9+/]{22}\$[A-Za-z0-9+/]{43}$');
    END
    """, stable=True)

    # Keep the original signature. The server sets all maxima, including export.
    replace("budget(kind text, k text, charge boolean, export_limit int DEFAULT 3)", "integer", """
    DECLARE
      t timestamptz;
      b public.auth_throttle;
      maximum integer := CASE kind WHEN 'login_account' THEN 5 WHEN 'login_client' THEN 30
        WHEN 'register_client' THEN 10 WHEN 'recovery_client' THEN 10 WHEN 'export_account' THEN 4 END;
    BEGIN
      IF maximum IS NULL THEN RAISE EXCEPTION 'unknown budget'; END IF;
      -- Serialise even first attempts. Read the clock after waiting for the lock.
      LOOP
        SELECT * INTO b FROM public.auth_throttle WHERE scope=kind AND key_hash=k FOR UPDATE;
        EXIT WHEN FOUND;
        INSERT INTO public.auth_throttle(scope,key_hash,window_started_at,failures)
          VALUES (kind,k,public.bl_now(),0) ON CONFLICT DO NOTHING RETURNING * INTO b;
        EXIT WHEN FOUND;
        -- A concurrent success can clear a competing insert before we lock it.
      END LOOP;
      t := public.bl_now();
      IF b.locked_until > t THEN RETURN floor(extract(epoch FROM b.locked_until - t))::int + 1; END IF;
      IF charge THEN
        IF b.window_started_at + interval '900 seconds' <= t THEN
          b.window_started_at := t;
          b.failures := 0;
        END IF;
        b.failures := b.failures + 1;
        UPDATE public.auth_throttle SET failures=b.failures, window_started_at=b.window_started_at,
          locked_until=CASE WHEN b.failures >= maximum THEN t + interval '900 seconds' END
          WHERE scope=kind AND key_hash=k;
        IF kind='export_account' AND b.failures >= maximum THEN RETURN 901; END IF;
      END IF;
      RETURN NULL;
    END
    """)
    replace("""login(email_key text, candidate text, rehash text, client_key text, device text, label text,
             pid uuid, atoken text, rtoken text, access_s int, idle_s int, absolute_s int)""", "jsonb", """
    DECLARE
      k text := public.bl_hash(coalesce(email_key,'invalid'));
      u public.user_account;
      t timestamptz;
      ws bigint;
      sid bigint;
    BEGIN
      IF public.bl_budget('login_account', k, false) IS NOT NULL THEN RETURN NULL; END IF;
      SELECT * INTO u FROM public.user_account WHERE email_normalized=email_key FOR UPDATE;
      SELECT workspace_id INTO ws FROM public.workspace_membership WHERE user_id=u.id AND role='owner';
      IF ws IS NULL OR u.disabled_at IS NOT NULL OR NOT public.bl_matches(u.password_hash, candidate) THEN
        PERFORM public.bl_budget('login_account', k, true);
        PERFORM public.bl_audit('login_failed', u.id);
        RETURN NULL;
      END IF;
      t := public.bl_now();
      IF rehash IS NOT NULL THEN
        UPDATE public.user_account SET password_hash=rehash, updated_at=t WHERE id=u.id;
        PERFORM public.bl_audit('password_rehashed',u.id);
      END IF;
      DELETE FROM public.auth_throttle WHERE scope='login_account' AND key_hash=k;
      INSERT INTO public.auth_session(public_id,user_id,workspace_id,client,device_label,
                                      access_expires_at,expires_at,created_at,last_seen_at)
        VALUES(pid,u.id,ws,device,label,t,t + make_interval(secs => least(absolute_s,7776000)),t,t)
        RETURNING id INTO sid;
      PERFORM public.bl_audit('login_succeeded',u.id,sid);
      RETURN public.bl_issue(sid,NULL,atoken,rtoken,access_s,idle_s);
    END
    """)
    replace("password(token text, candidate text, replacement text)", "boolean", """
    DECLARE
      sid bigint := public.bl_access(token);
      uid bigint;
      k text;
      u public.user_account;
    BEGIN
      SELECT a.id, public.bl_hash(a.email_normalized) INTO uid,k
        FROM public.auth_session s JOIN public.user_account a ON a.id=s.user_id WHERE s.id=sid;
      IF NOT FOUND THEN RETURN false; END IF;
      IF public.bl_budget('login_account', k, false) IS NOT NULL THEN RETURN NULL; END IF;
      -- Same order as account deletion: throttle, account, session. Revalidate
      -- the token in a fresh statement after acquiring both row locks.
      SELECT * INTO u FROM public.user_account WHERE id=uid FOR UPDATE;
      PERFORM 1 FROM public.auth_session WHERE id=sid AND user_id=uid FOR UPDATE;
      IF NOT FOUND OR public.bl_access(token) IS DISTINCT FROM sid THEN RETURN false; END IF;
      IF NOT public.bl_matches(u.password_hash, candidate) THEN
        PERFORM public.bl_budget('login_account', k, true);
        RETURN false;
      END IF;
      IF replacement IS NOT NULL THEN
        PERFORM public.bl_reset(u.id, replacement, sid);
        PERFORM public.bl_audit('password_changed', u.id, sid);
      END IF;
      RETURN true;
    END
    """)


def context() -> None:
    # A cached plan and a single join instead of multiple nested definer calls.
    replace("proof(s public.auth_session)", "text", """
    BEGIN
      RETURN encode(sha256(convert_to(pg_current_xact_id()::text || '/' || s.id::text || '/' ||
                                     s.workspace_id::text || '/' || s.access_token_hash, 'UTF8')), 'hex');
    END
    """)
    replace("bound()", "bigint", """
    DECLARE
      ws bigint;
      t timestamptz := public.bl_now();
    BEGIN
      SELECT s.workspace_id INTO ws FROM public.auth_session s
        JOIN public.user_account u ON u.id=s.user_id
        JOIN public.workspace_membership m ON m.user_id=u.id AND m.workspace_id=s.workspace_id
        WHERE s.id=nullif(current_setting('beanlog.session_id',true),'')::bigint
          AND s.workspace_id=nullif(current_setting('beanlog.workspace_id',true),'')::bigint
          AND current_setting('beanlog.proof',true)=public.bl_proof(s)
          AND m.role='owner' AND u.disabled_at IS NULL AND s.revoked_at IS NULL
          AND s.access_expires_at > t AND s.expires_at > t;
      RETURN ws;
    END
    """, stable=True)


def batch_capture() -> None:
    # Each row trigger would run two RLS-protected upserts with fresh proof
    # checks. Reserve one contiguous range under the same workspace counter
    # lock. Only direct entity inserts qualify. Parent bumps stay per row.
    for table, entity in (
        ("roaster", "roaster"), ("coffee", "coffee"), ("coffee_bag", "bag"),
        ("equipment", "equipment"), ("recipe", "recipe"), ("recipe_version", "recipe_version"),
        ("brew_session", "brew"), ("brew_observation", "brew_observation"),
        ("recipe_favorite", "recipe_favorite"),
    ):
        trigger = f"trg_{table}_sync_insert"
        op.execute(f"""CREATE OR REPLACE FUNCTION public.{trigger}() RETURNS trigger
            LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $fn$
            BEGIN
              WITH counters AS (
                INSERT INTO public.sync_workspace_state AS s (workspace_id,last_rev,floor_rev,epoch)
                  SELECT workspace_id,count(*),0,replace(gen_random_uuid()::text,'-','')
                  FROM inserted GROUP BY workspace_id ORDER BY workspace_id
                ON CONFLICT (workspace_id) DO UPDATE SET last_rev=s.last_rev+excluded.last_rev
                RETURNING workspace_id,last_rev
              ), revisions AS (
                SELECT workspace_id,i.public_id,
                  c.last_rev + 1 - row_number() OVER (PARTITION BY workspace_id ORDER BY i.id DESC) AS rev
                FROM inserted i JOIN counters c USING (workspace_id)
              )
              INSERT INTO public.sync_change (workspace_id,entity_type,entity_public_id,rev,deleted,changed_at)
                SELECT workspace_id,'{entity}',public_id,max(rev),0,now()
                FROM revisions GROUP BY workspace_id,public_id
              ON CONFLICT (workspace_id,entity_type,entity_public_id)
                DO UPDATE SET rev=excluded.rev,deleted=0,changed_at=excluded.changed_at;
              RETURN NULL;
            END $fn$""")
        op.execute(f"DROP TRIGGER {trigger} ON public.{table}")
        op.execute(f"""CREATE TRIGGER {trigger} AFTER INSERT ON public.{table}
            REFERENCING NEW TABLE AS inserted FOR EACH STATEMENT EXECUTE FUNCTION public.{trigger}()""")


def upgrade() -> None:
    op.execute("GRANT CREATE ON SCHEMA public TO beanlog_identity")
    op.execute("SET LOCAL ROLE beanlog_identity")
    credentials()
    context()
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM beanlog_identity")
    op.execute("""CREATE OR REPLACE FUNCTION public.beanlog_current_workspace() RETURNS bigint
        LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $fn$
        DECLARE ws bigint;
        BEGIN
          IF current_user = 'beanlog_owner' AND session_user IN ('beanlog_owner', 'beanlog_maint') THEN
            RETURN nullif(current_setting('beanlog.workspace_id', true), '')::bigint;
          END IF;
          ws := public.bl_bound();
          IF ws IS NULL AND nullif(current_setting('beanlog.session_id', true), '') IS NOT NULL THEN
            RAISE EXCEPTION 'session_invalid' USING ERRCODE='PBL01';
          END IF;
          RETURN ws;
        END $fn$""")
    batch_capture()
    # Uncorrelated scalar subqueries give each clause an InitPlan, also for WITH CHECK.
    op.execute("""ALTER POLICY own_workspace ON public.workspace
                  USING (id = (SELECT public.beanlog_current_workspace()))""")
    for table in WORKSPACE_TABLES:
        op.execute(f"""ALTER POLICY workspace_isolation ON public.{table}
            USING (workspace_id = (SELECT public.beanlog_current_workspace()))
            WITH CHECK (workspace_id = (SELECT public.beanlog_current_workspace()))""")


def downgrade() -> None:
    raise RuntimeError("Restore a backup from before this PostgreSQL security revision.")

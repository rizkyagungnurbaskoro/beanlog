"""Require a committed, candidate-specific charge before password comparison."""

from alembic import op

revision = "a91d7e4b82c6"
down_revision = "f3c821a70d46"
branch_labels = depends_on = None


def function(signature: str, result: str, body: str) -> None:
    op.execute(f"""CREATE OR REPLACE FUNCTION public.bl_{signature} RETURNS {result}
        LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $fn$
        {body}
        $fn$""")


def upgrade() -> None:
    op.execute("""CREATE TABLE public.auth_login_attempt (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        key_hash text NOT NULL,
        digest text NOT NULL,
        xid xid8 NOT NULL,
        expires_at timestamptz NOT NULL
    )""")
    op.execute("CREATE INDEX ix_attempt_match ON public.auth_login_attempt (key_hash, digest, id)")
    op.execute("CREATE INDEX ix_attempt_expiry ON public.auth_login_attempt (expires_at)")
    op.execute("ALTER TABLE public.auth_login_attempt ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE public.auth_login_attempt FORCE ROW LEVEL SECURITY")
    op.execute("""CREATE POLICY identity_internal ON public.auth_login_attempt TO beanlog_owner, beanlog_identity
                  USING (true) WITH CHECK (true)""")
    op.execute("REVOKE ALL ON public.auth_login_attempt FROM PUBLIC, beanlog_app")
    op.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON public.auth_login_attempt TO beanlog_identity")
    op.execute("GRANT SELECT, DELETE ON public.auth_login_attempt TO beanlog_maint")
    op.execute("GRANT SELECT ON SEQUENCE public.auth_login_attempt_id_seq TO beanlog_maint")

    # A bound runtime session must not be able to erase its own re-authentication
    # charges. Clean up inside the existing owner-only account deletion instead.
    op.execute("DROP POLICY own_login ON public.auth_throttle")
    op.execute("REVOKE ALL ON public.auth_throttle FROM beanlog_app")
    op.execute("""CREATE FUNCTION public.beanlog_forget_login() RETURNS trigger
        LANGUAGE plpgsql SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $fn$
        DECLARE k text := encode(sha256(convert_to(OLD.email_normalized, 'UTF8')), 'hex');
        BEGIN
          DELETE FROM public.auth_throttle WHERE scope='login_account' AND key_hash=k;
          DELETE FROM public.auth_login_attempt WHERE key_hash=k;
          RETURN OLD;
        END $fn$""")
    op.execute("REVOKE EXECUTE ON FUNCTION public.beanlog_forget_login() FROM PUBLIC")
    op.execute("""CREATE TRIGGER trg_account_forget_login AFTER DELETE ON public.user_account
                  FOR EACH ROW EXECUTE FUNCTION public.beanlog_forget_login()""")

    op.execute("GRANT CREATE ON SCHEMA public TO beanlog_identity")
    op.execute("SET LOCAL ROLE beanlog_identity")
    op.execute("DROP FUNCTION public.bl_own_budget()")
    function("login_attempt(email_key text, digest text)", "integer", """
    DECLARE
      k text := public.bl_hash(coalesce(email_key,'invalid'));
      retry integer;
      cutoff timestamptz := public.bl_now();
    BEGIN
      IF digest IS NULL OR digest !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid attempt digest';
      END IF;
      DELETE FROM public.auth_login_attempt WHERE id IN (
        SELECT a.id FROM public.auth_login_attempt a WHERE a.expires_at <= cutoff
        ORDER BY a.expires_at LIMIT 64 FOR UPDATE SKIP LOCKED
      );
      retry := public.bl_budget('login_account', k, true);
      IF retry IS NOT NULL THEN RETURN retry; END IF;
      INSERT INTO public.auth_login_attempt(key_hash,digest,xid,expires_at)
        VALUES(k,digest,pg_current_xact_id(),public.bl_now() + interval '60 seconds');
      RETURN NULL;
    END
    """)
    op.execute("REVOKE EXECUTE ON FUNCTION public.bl_login_attempt FROM PUBLIC")
    op.execute("GRANT EXECUTE ON FUNCTION public.bl_login_attempt TO beanlog_app")

    # The fifth reservation is valid even though the budget now refuses a sixth.
    # Skip a competing verifier's row, and never compare before consuming one.
    function("consume_attempt(k text, candidate text)", "boolean", """
    DECLARE d text := public.bl_hash(coalesce(candidate,''));
    BEGIN
      DELETE FROM public.auth_login_attempt WHERE id = (
        SELECT a.id FROM public.auth_login_attempt a
        WHERE a.key_hash=k AND a.digest=d AND a.xid <> pg_current_xact_id()
          AND a.expires_at > public.bl_now()
        ORDER BY a.id LIMIT 1 FOR UPDATE SKIP LOCKED
      );
      RETURN FOUND;
    END
    """)
    op.execute("REVOKE EXECUTE ON FUNCTION public.bl_consume_attempt FROM PUBLIC")
    function("""login(email_key text, candidate text, rehash text, client_key text, device text, label text,
             pid uuid, atoken text, rtoken text, access_s int, idle_s int, absolute_s int)""", "jsonb", """
    DECLARE
      k text := public.bl_hash(coalesce(email_key,'invalid'));
      u public.user_account;
      t timestamptz;
      ws bigint;
      sid bigint;
    BEGIN
      SELECT * INTO u FROM public.user_account WHERE email_normalized=email_key FOR UPDATE;
      IF NOT public.bl_consume_attempt(k, candidate) THEN RETURN NULL; END IF;
      SELECT workspace_id INTO ws FROM public.workspace_membership WHERE user_id=u.id AND role='owner';
      IF ws IS NULL OR u.disabled_at IS NOT NULL OR NOT public.bl_matches(u.password_hash, candidate) THEN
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
    function("password(token text, candidate text, replacement text)", "boolean", """
    DECLARE
      sid bigint := public.bl_access(token);
      uid bigint;
      k text;
      u public.user_account;
    BEGIN
      SELECT a.id, public.bl_hash(a.email_normalized) INTO uid,k
        FROM public.auth_session s JOIN public.user_account a ON a.id=s.user_id WHERE s.id=sid;
      IF NOT FOUND THEN RETURN false; END IF;
      -- Same order as account deletion: account, session, then budget. Revalidate
      -- the token in a fresh statement after acquiring both row locks.
      SELECT * INTO u FROM public.user_account WHERE id=uid FOR UPDATE;
      PERFORM 1 FROM public.auth_session WHERE id=sid AND user_id=uid FOR UPDATE;
      IF NOT FOUND OR public.bl_access(token) IS DISTINCT FROM sid THEN RETURN false; END IF;
      IF NOT public.bl_consume_attempt(k, candidate) THEN RETURN NULL; END IF;
      IF NOT public.bl_matches(u.password_hash, candidate) THEN
        RETURN false;
      END IF;
      IF replacement IS NOT NULL THEN
        PERFORM public.bl_reset(u.id, replacement, sid);
        PERFORM public.bl_audit('password_changed', u.id, sid);
      ELSE
        -- Re-authentication alone refunds this charge, preserving earlier failures.
        UPDATE public.auth_throttle SET failures=failures-1, locked_until=NULL
          WHERE scope='login_account' AND key_hash=k AND failures>0;
      END IF;
      RETURN true;
    END
    """)
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM beanlog_identity")


def downgrade() -> None:
    raise RuntimeError("Restore a backup from before this PostgreSQL security revision.")

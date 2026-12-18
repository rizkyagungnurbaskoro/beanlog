"""Separate identity secrets from the PostgreSQL runtime role (DB-3/4).

The cluster administrator provisions beanlog_identity and grants it to the
NOINHERIT migration role before upgrading. No schema change on SQLite.
"""

from alembic import op

revision = "d8f2a6c4b901"
down_revision = "c9f4a7d2e6b1"
branch_labels = depends_on = None

IDENTITY = {
    "user_account": "SELECT, INSERT, UPDATE",
    "workspace": "SELECT, INSERT, UPDATE",  # FOR SHARE
    "workspace_membership": "SELECT, INSERT",
    "auth_session": "SELECT, INSERT, UPDATE",
    "auth_refresh_token": "SELECT, INSERT, UPDATE",
    "auth_throttle": "SELECT, INSERT, UPDATE, DELETE",
    "registration_invite": "SELECT, UPDATE",
    "recovery_token": "SELECT, UPDATE",
    "auth_event": "INSERT",
}


def function(name: str, args: str, result: str, body: str, *, private: bool = False,
             language: str = "plpgsql", volatility: str = "VOLATILE") -> None:
    # One signature per name. Only the functions below are created under SET ROLE.
    op.execute(f"""CREATE FUNCTION public.bl_{name}({args}) RETURNS {result}
        LANGUAGE {language} {volatility} SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $fn$
        {body}
        $fn$""")
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.bl_{name} FROM PUBLIC")
    if not private:
        op.execute(f"GRANT EXECUTE ON FUNCTION public.bl_{name} TO beanlog_app")


def context() -> None:
    function("now", "", "timestamptz", "SELECT clock_timestamp()", private=True, language="sql")
    function("hash", "value text", "text", "SELECT encode(sha256(convert_to(value, 'UTF8')), 'hex')",
             language="sql", private=True, volatility="IMMUTABLE")
    function("live", "sid bigint", "boolean", """
        SELECT EXISTS (
          SELECT FROM public.auth_session s
          JOIN public.user_account u ON u.id = s.user_id
          JOIN public.workspace_membership m ON m.user_id = u.id AND m.workspace_id = s.workspace_id
          WHERE s.id = sid AND m.role = 'owner' AND u.disabled_at IS NULL
            AND s.revoked_at IS NULL AND s.expires_at > public.bl_now()
        )
    """, language="sql", private=True, volatility="STABLE")
    function("access", "token text", "bigint", """
        SELECT s.id FROM public.auth_session s
        WHERE s.access_token_hash = public.bl_hash(token)
          AND s.access_expires_at > public.bl_now() AND public.bl_live(s.id)
    """, language="sql", private=True, volatility="STABLE")
    function("principal", "token text", "jsonb", """
    DECLARE result jsonb;
    BEGIN
      SELECT jsonb_build_object(
        'user_id', u.id, 'user_public_id', u.public_id, 'email', u.email, 'display_name', u.display_name,
        'workspace_id', w.id, 'workspace_public_id', w.public_id, 'workspace_name', w.name,
        'session_id', s.id, 'session_public_id', s.public_id, 'client', s.client,
        'device_label', s.device_label, 'created_at', s.created_at, 'last_seen_at', s.last_seen_at,
        'expires_at', s.expires_at, 'account_created', u.created_at)
      INTO result FROM public.auth_session s JOIN public.user_account u ON u.id = s.user_id
      JOIN public.workspace w ON w.id = s.workspace_id WHERE s.id = public.bl_access(token);
      IF result IS NULL AND EXISTS (
        SELECT FROM public.auth_session s
        WHERE (s.access_token_hash = public.bl_hash(token) OR s.previous_access_token_hash = public.bl_hash(token))
          AND public.bl_live(s.id)
      ) THEN RETURN jsonb_build_object('expired',true); END IF;
      RETURN result;
    END
    """, volatility="STABLE")
    # No bearer or reusable digest in a GUC. Even a saved proof cannot be replayed
    # in another transaction. The access digest is a fixed-length secret suffix.
    function("proof", "s public.auth_session", "text", """
        SELECT public.bl_hash(pg_current_xact_id()::text || '/' || s.id::text || '/' ||
                              s.workspace_id::text || '/' || s.access_token_hash)
    """, language="sql", private=True)
    function("bind", "token text", "bigint", """
    DECLARE s public.auth_session;
    BEGIN
      SELECT * INTO s FROM public.auth_session WHERE id = public.bl_access(token);
      PERFORM set_config('beanlog.session_id', coalesce(s.id::text, ''), true);
      PERFORM set_config('beanlog.proof', coalesce(public.bl_proof(s), ''), true);
      PERFORM set_config('beanlog.workspace_id', coalesce(s.workspace_id::text, ''), true);
      RETURN s.workspace_id;
    END
    """)
    function("bound", "", "bigint", """
        SELECT s.workspace_id FROM public.auth_session s
        WHERE s.id = nullif(current_setting('beanlog.session_id', true), '')::bigint
          AND s.workspace_id = nullif(current_setting('beanlog.workspace_id', true), '')::bigint
          AND current_setting('beanlog.proof', true) = public.bl_proof(s)
          AND s.access_expires_at > public.bl_now() AND public.bl_live(s.id)
    """, language="sql", volatility="STABLE")
    function("lock_workspace", "", "boolean", """
    DECLARE ws bigint := public.bl_bound();
    BEGIN
      PERFORM 1 FROM public.workspace WHERE id = ws FOR SHARE;
      RETURN coalesce(ws = public.bl_bound(), false);
    END
    """)
    function("own_budget", "", "text", """
        SELECT public.bl_hash(u.email_normalized) FROM public.user_account u
        JOIN public.workspace_membership m ON u.id = m.user_id WHERE m.workspace_id = public.bl_bound()
    """, language="sql", volatility="STABLE")


def credentials() -> None:
    # Only salt and cost parameters leave PostgreSQL. The application derives
    # a candidate PHC string. Compare fixed-length digests inside the boundary.
    function("challenge", "email_key text", "text", """
        SELECT array_to_string((string_to_array(password_hash, '$'))[1:5], '$')
        FROM public.user_account WHERE email_normalized = email_key
    """, language="sql", volatility="STABLE")
    function("matches", "stored text, candidate text", "boolean", """
        SELECT coalesce(public.bl_hash(stored) = public.bl_hash(candidate), false)
    """, language="sql", private=True, volatility="IMMUTABLE")
    function("audit", "kind text, uid bigint, sid bigint DEFAULT NULL", "void", """
        INSERT INTO public.auth_event(event_type, user_id, session_id, created_at)
        VALUES (kind, uid, sid, public.bl_now())
    """, language="sql", private=True)
    function("budget", "kind text, k text, charge boolean, export_limit int DEFAULT 3", "integer", """
    DECLARE
      t timestamptz := public.bl_now();
      b public.auth_throttle;
      maximum integer := CASE kind WHEN 'login_account' THEN 5 WHEN 'login_client' THEN 30
        WHEN 'register_client' THEN 10 WHEN 'recovery_client' THEN 10 WHEN 'export_account' THEN export_limit + 1 END;
    BEGIN
      IF maximum IS NULL THEN RAISE EXCEPTION 'unknown budget'; END IF;
      SELECT * INTO b FROM public.auth_throttle WHERE scope = kind AND key_hash = k FOR UPDATE;
      IF b.locked_until > t THEN RETURN floor(extract(epoch FROM b.locked_until - t))::int + 1; END IF;
      IF charge THEN
        IF b.window_started_at IS NULL OR b.window_started_at + interval '900 seconds' <= t THEN
          b.window_started_at := t;
          b.failures := 0;
        END IF;
        b.failures := b.failures + 1;
        INSERT INTO public.auth_throttle(scope,key_hash,window_started_at,failures,locked_until)
        VALUES (kind,k,b.window_started_at,b.failures,
                CASE WHEN b.failures >= maximum THEN t + interval '900 seconds' END)
        ON CONFLICT (scope,key_hash) DO UPDATE SET failures=excluded.failures,
          window_started_at=excluded.window_started_at,locked_until=excluded.locked_until;
        IF kind = 'export_account' AND b.failures >= maximum THEN RETURN 901; END IF;
      END IF;
      RETURN NULL;
    END
    """)
    function("password", "token text, candidate text, replacement text", "boolean", """
    DECLARE
      s public.auth_session;
      u public.user_account;
    BEGIN
      SELECT * INTO s FROM public.auth_session WHERE id = public.bl_access(token) FOR UPDATE;
      SELECT * INTO u FROM public.user_account WHERE id = s.user_id FOR UPDATE;
      IF NOT public.bl_matches(u.password_hash, candidate) THEN RETURN false; END IF;
      IF replacement IS NOT NULL THEN
        PERFORM public.bl_reset(u.id, replacement, s.id);
        PERFORM public.bl_audit('password_changed', u.id, s.id);
      END IF;
      RETURN true;
    END
    """)
    function("reset", "uid bigint, replacement text, keep bigint", "void", """
    DECLARE t timestamptz := public.bl_now(); email_key text;
    BEGIN
      UPDATE public.user_account SET password_hash = replacement, updated_at = t, password_changed_at = t
        WHERE id = uid RETURNING email_normalized INTO email_key;
      UPDATE public.auth_session SET revoked_at=t, revoke_reason='password_changed', access_token_hash=NULL
        WHERE user_id=uid AND revoked_at IS NULL AND id IS DISTINCT FROM keep;
      DELETE FROM public.auth_throttle WHERE scope='login_account' AND key_hash=public.bl_hash(email_key);
    END
    """, private=True)


def sessions() -> None:
    function("issue", "sid bigint, parent bigint, atoken text, rtoken text, access_s int, idle_s int", "jsonb", """
    DECLARE t timestamptz := public.bl_now(); s public.auth_session; idle timestamptz;
    BEGIN
      UPDATE public.auth_session SET previous_access_token_hash=access_token_hash,
        access_token_hash=public.bl_hash(atoken), last_seen_at=t,
        access_expires_at=least(expires_at, t + make_interval(secs => least(access_s, 900)))
        WHERE id=sid RETURNING * INTO s;
      idle := least(s.expires_at, t + make_interval(secs => least(idle_s, 1209600)));
      INSERT INTO public.auth_refresh_token(session_id,token_hash,created_at,expires_at,parent_id)
        VALUES(sid,public.bl_hash(rtoken),t,idle,parent);
      RETURN jsonb_build_object('client',s.client,'last_seen_at',t,
        'access_expires_at',s.access_expires_at,'refresh_expires_at',idle);
    END
    """, private=True)
    function("login", """email_key text, candidate text, rehash text, client_key text, device text, label text,
             pid uuid, atoken text, rtoken text, access_s int, idle_s int, absolute_s int""", "jsonb", """
    DECLARE
      u public.user_account;
      t timestamptz := public.bl_now();
      ws bigint;
      sid bigint;
    BEGIN
      SELECT * INTO u FROM public.user_account WHERE email_normalized=email_key FOR UPDATE;
      SELECT workspace_id INTO ws FROM public.workspace_membership WHERE user_id=u.id AND role='owner';
      IF ws IS NULL OR u.disabled_at IS NOT NULL OR NOT public.bl_matches(u.password_hash, candidate) THEN
        PERFORM public.bl_audit('login_failed', u.id);
        RETURN NULL;
      END IF;
      IF rehash IS NOT NULL THEN
        UPDATE public.user_account SET password_hash=rehash, updated_at=t WHERE id=u.id;
      END IF;
      DELETE FROM public.auth_throttle WHERE scope='login_account' AND key_hash=public.bl_hash(email_key);
      UPDATE public.auth_throttle SET failures=failures-1 WHERE scope='login_client'
        AND key_hash=client_key AND failures>0 AND locked_until IS NULL;
      INSERT INTO public.auth_session(public_id,user_id,workspace_id,client,device_label,
                                      access_expires_at,expires_at,created_at,last_seen_at)
        VALUES(pid,u.id,ws,device,label,t,t + make_interval(secs => least(absolute_s,7776000)),t,t)
        RETURNING id INTO sid;
      PERFORM public.bl_audit('login_succeeded',u.id,sid);
      RETURN public.bl_issue(sid,NULL,atoken,rtoken,access_s,idle_s);
    END
    """)
    function("refresh", "token text, atoken text, rtoken text, access_s int, idle_s int", "jsonb", """
    DECLARE
      r public.auth_refresh_token;
      s public.auth_session;
      t timestamptz;
    BEGIN
      SELECT a.* INTO s FROM public.auth_session a JOIN public.auth_refresh_token f ON a.id=f.session_id
        WHERE f.token_hash=public.bl_hash(token) FOR UPDATE OF a;
      IF NOT public.bl_live(s.id) THEN RETURN NULL; END IF;
      SELECT * INTO r FROM public.auth_refresh_token WHERE token_hash=public.bl_hash(token)
        AND session_id=s.id FOR UPDATE;
      t := public.bl_now();
      IF r.id IS NULL THEN RETURN NULL; END IF;
      IF r.used_at IS NULL THEN
        IF r.expires_at <= t THEN RETURN NULL; END IF;
        UPDATE public.auth_refresh_token SET used_at=t,
          expires_at=CASE WHEN id=r.id THEN expires_at ELSE t END
          WHERE session_id=s.id AND parent_id IS NOT DISTINCT FROM r.parent_id AND used_at IS NULL;
      ELSIF r.expires_at > t AND r.used_at + interval '30 seconds' >= t THEN
        PERFORM public.bl_audit('refresh_grace_reissue',s.user_id,s.id);
      ELSE
        UPDATE public.auth_session SET revoked_at=t,revoke_reason='reuse_detected',access_token_hash=NULL
          WHERE id=s.id;
        PERFORM public.bl_audit('refresh_reuse_detected',s.user_id,s.id);
        RETURN jsonb_build_object('reuse',true);
      END IF;
      RETURN public.bl_issue(s.id,r.id,atoken,rtoken,access_s,idle_s);
    END
    """)
    function("sessions", "token text", "jsonb", """
        SELECT jsonb_agg(jsonb_build_object('id',a.id,'public_id',a.public_id,'client',a.client,
          'device_label',a.device_label,'created_at',a.created_at,'last_seen_at',a.last_seen_at,
          'expires_at',a.expires_at) ORDER BY a.last_seen_at DESC,a.id DESC)
        FROM public.auth_session a JOIN public.auth_session s ON s.user_id=a.user_id
        WHERE s.id=public.bl_access(token) AND a.revoked_at IS NULL AND a.expires_at>public.bl_now()
    """, language="sql", volatility="STABLE")
    function("revoke", "token text, action text, target uuid", "boolean", """
    DECLARE s public.auth_session; sid bigint; t timestamptz := public.bl_now();
    BEGIN
      IF action='refresh_logout' THEN
        SELECT a.* INTO s FROM public.auth_session a JOIN public.auth_refresh_token r ON a.id=r.session_id
          WHERE r.token_hash=public.bl_hash(token) AND r.used_at IS NULL AND r.expires_at>t
          AND public.bl_live(a.id) FOR UPDATE OF a;
        action := 'logout';
      ELSE
        SELECT * INTO s FROM public.auth_session WHERE id=public.bl_access(token) FOR UPDATE;
      END IF;
      IF s.id IS NULL THEN RETURN false; END IF;
      sid := s.id;
      IF action='device_revoked' THEN
        SELECT id INTO sid FROM public.auth_session WHERE public_id=target
          AND user_id=s.user_id AND revoked_at IS NULL FOR UPDATE;
        IF sid IS NULL THEN RETURN false; END IF;
      ELSIF action NOT IN ('logout','logout_all') THEN RETURN false;
      END IF;
      UPDATE public.auth_session SET access_token_hash=NULL, revoked_at=t, revoke_reason=action
        WHERE user_id=s.user_id AND revoked_at IS NULL AND (id=sid OR action='logout_all');
      PERFORM public.bl_audit(CASE WHEN action='device_revoked' THEN 'session_revoked' ELSE action END,
                              s.user_id,sid);
      RETURN true;
    END
    """)


def redemption() -> None:
    function("recover", "token text, replacement text", "text", """
    DECLARE r public.recovery_token; email_key text;
    BEGIN
      SELECT * INTO r FROM public.recovery_token WHERE token_hash=public.bl_hash(token) FOR UPDATE;
      IF r.id IS NULL OR r.used_at IS NOT NULL OR r.expires_at<=public.bl_now() THEN RETURN NULL; END IF;
      SELECT email_normalized INTO email_key FROM public.user_account
        WHERE id=r.user_id AND disabled_at IS NULL FOR UPDATE;
      IF email_key IS NOT NULL AND replacement IS NOT NULL THEN
        UPDATE public.recovery_token SET used_at=public.bl_now() WHERE id=r.id;
        PERFORM public.bl_reset(r.user_id,replacement,NULL);
        PERFORM public.bl_audit('password_recovered',r.user_id);
      END IF;
      RETURN email_key;
    END
    """)
    function("register", """code text, address text, email_key text, label text, phc text,
             account_pid uuid, workspace_pid uuid""", "text", """
    DECLARE inv public.registration_invite; uid bigint; ws bigint; t timestamptz;
    BEGIN
      SELECT * INTO inv FROM public.registration_invite WHERE code_hash=public.bl_hash(code) FOR UPDATE;
      t := public.bl_now();
      IF inv.id IS NULL OR inv.used_at IS NOT NULL OR inv.expires_at<=t OR
         (inv.email_normalized IS NOT NULL AND inv.email_normalized IS DISTINCT FROM email_key)
        THEN RETURN 'invalid'; END IF;
      IF phc IS NULL THEN RETURN 'valid'; END IF;
      INSERT INTO public.user_account(public_id,email,email_normalized,display_name,password_hash,
                                      password_changed_at,created_at,updated_at)
        VALUES(account_pid,address,email_key,label,phc,t,t,t)
        ON CONFLICT (email_normalized) DO NOTHING RETURNING id INTO uid;
      IF uid IS NULL THEN RETURN 'taken'; END IF;
      INSERT INTO public.workspace(public_id,name,kind,legacy_unclaimed,created_at)
        VALUES(workspace_pid,'Personal workspace','personal',false,t) RETURNING id INTO ws;
      INSERT INTO public.workspace_membership(workspace_id,user_id,role,created_at) VALUES(ws,uid,'owner',t);
      UPDATE public.registration_invite SET used_at=t, used_by_user_id=uid WHERE id=inv.id;
      PERFORM public.bl_audit('account_registered',uid);
      RETURN 'created';
    END
    """)


def upgrade() -> None:
    op.execute("GRANT USAGE, CREATE ON SCHEMA public TO beanlog_identity")
    for table, grants in IDENTITY.items():
        op.execute(f"REVOKE ALL ON public.{table} FROM PUBLIC, beanlog_app")
        op.execute(f"ALTER TABLE public.{table} ENABLE ROW LEVEL SECURITY")
        op.execute(f"ALTER TABLE public.{table} FORCE ROW LEVEL SECURITY")
        op.execute(f"""CREATE POLICY identity_internal ON public.{table} TO beanlog_owner, beanlog_identity
                       USING (true) WITH CHECK (true)""")
        op.execute(f"GRANT {grants} ON public.{table} TO beanlog_identity")
        if table != "auth_throttle":
            op.execute(f"REVOKE USAGE ON SEQUENCE public.{table}_id_seq FROM beanlog_app")
            if "INSERT" in grants:
                op.execute(f"GRANT USAGE ON SEQUENCE public.{table}_id_seq TO beanlog_identity")
    op.execute("SET LOCAL ROLE beanlog_identity")
    context()
    credentials()
    sessions()
    redemption()
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM beanlog_identity")
    op.execute("GRANT SELECT ON public.workspace TO beanlog_app")
    op.execute("""CREATE POLICY own_workspace ON public.workspace FOR SELECT TO beanlog_app
                  USING (id = public.bl_bound())""")
    # The existing purge path deletes the caller's login budget before entering
    # beanlog_purge_account. No other account's budget is visible to the runtime.
    op.execute("GRANT SELECT (scope,key_hash), DELETE ON public.auth_throttle TO beanlog_app")
    op.execute("""CREATE POLICY own_login ON public.auth_throttle TO beanlog_app
                  USING (scope='login_account' AND key_hash=public.bl_own_budget()) WITH CHECK (false)""")
    # Invoker wrapper: the owner needs its original context for import, maintenance
    # and the existing purge definer. No caller-controlled setting chooses this branch.
    op.execute("""CREATE OR REPLACE FUNCTION public.beanlog_current_workspace() RETURNS bigint
        LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $fn$
        BEGIN
          IF current_user = 'beanlog_owner' THEN
            RETURN nullif(current_setting('beanlog.workspace_id', true), '')::bigint;
          END IF;
          RETURN public.bl_bound();
        END $fn$""")


def downgrade() -> None:
    raise RuntimeError("Identity privilege separation cannot be downgraded in place. Restore a backup taken before this revision.")

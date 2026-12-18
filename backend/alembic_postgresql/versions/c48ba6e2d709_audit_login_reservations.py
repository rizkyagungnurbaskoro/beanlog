"""Audit each accepted password reservation in the transaction that charges it."""

from alembic import op

revision = "c48ba6e2d709"
down_revision = "a91d7e4b82c6"
branch_labels = depends_on = None


def upgrade() -> None:
    # CREATE OR REPLACE keeps the runtime-only execution grant.
    op.execute("GRANT CREATE ON SCHEMA public TO beanlog_identity")
    op.execute("SET LOCAL ROLE beanlog_identity")
    op.execute("""CREATE OR REPLACE FUNCTION public.bl_login_attempt(email_key text, digest text)
        RETURNS integer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $fn$
    DECLARE
      k text := public.bl_hash(coalesce(email_key,'invalid'));
      retry integer;
      uid bigint;
      cutoff timestamptz := public.bl_now();
    BEGIN
      IF digest IS NULL OR digest !~ '^[0-9a-f]{64}$' THEN
        RAISE EXCEPTION 'invalid attempt digest';
      END IF;
      -- The audit FK needs a key-share lock. Take it before the throttle
      -- lock, in the same order as account deletion and password change.
      SELECT id INTO uid FROM public.user_account WHERE email_normalized=email_key FOR KEY SHARE;
      DELETE FROM public.auth_login_attempt WHERE id IN (
        SELECT a.id FROM public.auth_login_attempt a WHERE a.expires_at <= cutoff
        ORDER BY a.expires_at LIMIT 64 FOR UPDATE SKIP LOCKED
      );
      retry := public.bl_budget('login_account', k, true);
      IF retry IS NOT NULL THEN RETURN retry; END IF;
      INSERT INTO public.auth_login_attempt(key_hash,digest,xid,expires_at)
        VALUES(k,digest,pg_current_xact_id(),public.bl_now() + interval '60 seconds');
      PERFORM public.bl_audit('login_attempt_reserved', uid);
      RETURN NULL;
    END
    $fn$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM beanlog_identity")


def downgrade() -> None:
    raise RuntimeError("Restore a backup from before this PostgreSQL security revision.")

"""Support the bounded assistant explanation budget in PostgreSQL."""

from alembic import op

revision = "d54ac7812e30"
down_revision = "c48ba6e2d709"
branch_labels = depends_on = None


def upgrade() -> None:
    # Preserve the function owner and existing execution grant while extending
    # the fixed-scope allowlist with the application's bounded assistant limit.
    op.execute("GRANT CREATE ON SCHEMA public TO beanlog_identity")
    op.execute("SET LOCAL ROLE beanlog_identity")
    op.execute("""CREATE OR REPLACE FUNCTION public.bl_budget(
        kind text, k text, charge boolean, export_limit int DEFAULT 3)
        RETURNS integer LANGUAGE plpgsql VOLATILE SECURITY DEFINER
        SET search_path = pg_catalog, pg_temp AS $fn$
    DECLARE
      t timestamptz;
      b public.auth_throttle;
      maximum integer := CASE kind
        WHEN 'login_account' THEN 5
        WHEN 'login_client' THEN 30
        WHEN 'register_client' THEN 10
        WHEN 'recovery_client' THEN 10
        WHEN 'export_account' THEN 4
        WHEN 'assistant_explain' THEN least(greatest(coalesce(export_limit, 12), 1), 1000) + 1
      END;
    BEGIN
      IF maximum IS NULL THEN RAISE EXCEPTION 'unknown budget'; END IF;
      -- Serialize even first attempts. Read the clock after waiting for the lock.
      LOOP
        SELECT * INTO b FROM public.auth_throttle WHERE scope=kind AND key_hash=k FOR UPDATE;
        EXIT WHEN FOUND;
        INSERT INTO public.auth_throttle(scope,key_hash,window_started_at,failures)
          VALUES (kind,k,public.bl_now(),0) ON CONFLICT DO NOTHING RETURNING * INTO b;
        EXIT WHEN FOUND;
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
        IF kind IN ('export_account','assistant_explain') AND b.failures >= maximum THEN RETURN 901; END IF;
      END IF;
      RETURN NULL;
    END
    $fn$""")
    op.execute("RESET ROLE")
    op.execute("REVOKE CREATE ON SCHEMA public FROM beanlog_identity")


def downgrade() -> None:
    raise RuntimeError("Restore a backup from before this PostgreSQL revision.")

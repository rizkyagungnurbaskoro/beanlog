"""Bind runtime account deletion to the authenticated transaction (BL-T2).

PostgreSQL only. The identity role can validate a proof but cannot purge data.
The purge owner can delete guarded rows but cannot use its own RLS context as
evidence of authentication. The maintenance login is the sole operator path.
"""

from alembic import op

revision = "e5a91c7d4b02"
down_revision = "d8f2a6c4b901"
branch_labels = depends_on = None

# Fixed child-first order. Sync capture runs on DELETE, so its rows go last.
PURGE_ORDER = (
    "brew_template_run", "brew_review", "brew_observation", "experiment_variant", "brew_session",
    "recipe_step", "coffee_preferred_recipe", "brew_experiment", "brew_correction_grant", "tasting",
    "recipe_version", "recipe_favorite", "inventory_event", "coffee_photo", "visit_photo", "recipe",
    "import_source_record", "cupping_session", "coffee_tasting_note", "coffee_bag", "visit",
    "import_batch", "idempotency_key", "coffee", "roaster", "equipment",
    "sync_operation", "sync_device", "sync_change", "sync_workspace_state",
)
_ARRAY = ", ".join(f"'{t}'" for t in PURGE_ORDER)

RUNTIME_TARGET = """
  SELECT s.user_id, s.workspace_id INTO p_user_id, p_workspace_id
    FROM public.auth_session s
    WHERE s.id = nullif(current_setting('beanlog.session_id', true), '')::bigint
      AND s.workspace_id = public.bl_bound();
  IF NOT FOUND THEN
    RAISE EXCEPTION 'account_not_found' USING ERRCODE = 'P0002';
  END IF;"""

OPERATOR_CHECK = """
  IF session_user <> 'beanlog_maint' THEN
    RAISE insufficient_privilege;
  END IF;"""

RECHECK = """
  -- Lock the session, then use a fresh snapshot after any wait.
  PERFORM 1 FROM public.auth_session
    WHERE id = nullif(current_setting('beanlog.session_id', true), '')::bigint
      AND user_id = p_user_id AND workspace_id = p_workspace_id FOR UPDATE;
  IF NOT FOUND OR public.bl_bound() IS DISTINCT FROM p_workspace_id THEN
    RAISE EXCEPTION 'account_not_found' USING ERRCODE = 'P0002';
  END IF;"""


def create_purge(*, operator: bool) -> None:
    # Existing trigger bodies call helpers in the locked public schema.
    signature = ("beanlog_operator_purge(p_user_id bigint, p_workspace_id bigint)"
                 if operator else "beanlog_purge_account()")
    grantee = "beanlog_maint" if operator else "beanlog_app"
    op.execute(f"""
CREATE FUNCTION public.{signature} RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public, pg_temp AS $$
DECLARE
  {"" if operator else "p_user_id bigint; p_workspace_id bigint;"}
  t text;
  n bigint;
  rows jsonb := '{{}}'::jsonb;
  keys text[];
  previous text := coalesce(current_setting('beanlog.workspace_id', true), '');
BEGIN
  {OPERATOR_CHECK if operator else RUNTIME_TARGET}
  PERFORM pg_advisory_xact_lock(1122631681, (p_workspace_id % 2147483648)::int);
  -- Wait for both advisory-locked product writes and writers holding FOR SHARE.
  PERFORM 1 FROM public.workspace WHERE id = p_workspace_id FOR UPDATE;
  PERFORM 1 FROM public.workspace_membership AS m
    JOIN public.user_account AS u ON u.id = m.user_id
    WHERE m.user_id = p_user_id AND m.workspace_id = p_workspace_id AND m.role = 'owner'
    FOR UPDATE OF m, u;
  IF NOT FOUND THEN
    RAISE EXCEPTION 'account_not_found' USING ERRCODE = 'P0002';
  END IF;
  {"" if operator else RECHECK}

  PERFORM set_config('beanlog.workspace_id', p_workspace_id::text, true);
  PERFORM set_config('beanlog.purging', 'on', true);
  SELECT coalesce(array_agg(k), '{{}}') INTO keys FROM (
    SELECT storage_key AS k FROM public.coffee_photo WHERE workspace_id = p_workspace_id
    UNION ALL SELECT storage_key FROM public.visit_photo WHERE workspace_id = p_workspace_id) p;
  FOREACH t IN ARRAY ARRAY[{_ARRAY}] LOOP
    EXECUTE format('DELETE FROM public.%I WHERE workspace_id = $1', t) USING p_workspace_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    IF n > 0 THEN rows := rows || jsonb_build_object(t, n); END IF;
  END LOOP;
  -- RLS must not have hidden rows due to expiry mid-purge.
  {"" if operator else RECHECK}
  UPDATE public.registration_invite SET used_by_user_id = NULL WHERE used_by_user_id = p_user_id;
  DELETE FROM public.recovery_token WHERE user_id = p_user_id;
  UPDATE public.auth_event SET user_id = NULL, session_id = NULL WHERE user_id = p_user_id;
  DELETE FROM public.auth_refresh_token WHERE session_id IN (SELECT id FROM public.auth_session WHERE user_id = p_user_id);
  DELETE FROM public.auth_session WHERE user_id = p_user_id;
  DELETE FROM public.workspace_membership WHERE user_id = p_user_id;
  DELETE FROM public.user_account WHERE id = p_user_id;
  UPDATE public.workspace SET name = 'deleted' WHERE id = p_workspace_id;
  INSERT INTO public.auth_event (event_type, created_at) VALUES ('account_deleted', now());
  PERFORM set_config('beanlog.purging', 'off', true);
  PERFORM set_config('beanlog.workspace_id', previous, true);
  RETURN jsonb_build_object('rows', rows, 'photo_keys', to_jsonb(keys));
END $$""")
    op.execute(f"REVOKE EXECUTE ON FUNCTION public.{signature} FROM PUBLIC")
    op.execute(f"GRANT EXECUTE ON FUNCTION public.{signature} TO {grantee}")


def upgrade() -> None:
    op.execute("DROP FUNCTION public.beanlog_purge_account(bigint,bigint)")
    op.execute("SET LOCAL ROLE beanlog_identity")
    op.execute("GRANT EXECUTE ON FUNCTION public.bl_bound() TO beanlog_owner")
    op.execute("RESET ROLE")
    # A runtime login inside an owner definer must still prove its binding.
    op.execute("""CREATE OR REPLACE FUNCTION public.beanlog_current_workspace() RETURNS bigint
        LANGUAGE plpgsql STABLE SECURITY INVOKER SET search_path = pg_catalog, pg_temp AS $fn$
        BEGIN
          IF current_user = 'beanlog_owner' AND session_user IN ('beanlog_owner', 'beanlog_maint') THEN
            RETURN nullif(current_setting('beanlog.workspace_id', true), '')::bigint;
          END IF;
          RETURN public.bl_bound();
        END $fn$""")
    create_purge(operator=False)
    create_purge(operator=True)


def downgrade() -> None:
    raise RuntimeError("Purge authorization cannot be downgraded in place. Restore a backup taken before this revision.")

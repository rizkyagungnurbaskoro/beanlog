"""PostgreSQL: the account purge takes the workspace lock (Phase 8A review, P2-2)

Revision ID: c9f4a7d2e6b1
Revises: b3e8a5c1d7f9
Create Date: 2026-12-17 16:00:00

PostgreSQL-only. ``beanlog_purge_account`` now takes the same transaction-scoped advisory lock as the
application's workspace write transactions (namespace ``WORKSPACE_LOCK_NS`` 0x42EA0001, key
``workspace_id % 2**31``) before it checks and deletes. A write that began earlier completes first; a
write queued behind the purge proceeds only after the membership is gone, where the application's
flush guard (``app.db.ownership``) refuses it. Writers that take no workspace lock (library edits)
hold the workspace row ``FOR SHARE`` in that guard; the purge's first statement, an UPDATE of that row,
waits for them and blocks newcomers, so the guard needs no advisory lock and never delays them. Only the function body changes; grants are kept by
``CREATE OR REPLACE``. Downgrade is refused like the other PostgreSQL revisions.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "c9f4a7d2e6b1"
down_revision: Union[str, None] = "b3e8a5c1d7f9"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

PURGE_ORDER = (
    "brew_template_run", "brew_review", "brew_observation", "experiment_variant", "brew_session",
    "recipe_step", "coffee_preferred_recipe", "brew_experiment", "brew_correction_grant", "tasting",
    "recipe_version", "recipe_favorite", "inventory_event", "coffee_photo", "visit_photo", "recipe",
    "import_source_record", "cupping_session", "coffee_tasting_note", "coffee_bag", "visit",
    "import_batch", "idempotency_key", "coffee", "roaster", "equipment",
    "sync_operation", "sync_device", "sync_change", "sync_workspace_state",
)
_ARRAY = ", ".join(f"'{t}'" for t in PURGE_ORDER)

STATEMENTS = [
    f"""CREATE OR REPLACE FUNCTION beanlog_purge_account(p_user_id bigint, p_workspace_id bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  t text;
  n bigint;
  rows jsonb := '{{}}'::jsonb;
  keys text[];
  previous text := coalesce(current_setting('beanlog.workspace_id', true), '');
BEGIN
  -- Same lock key as write_transaction() takes for this workspace: a request that wrote (or waits to write)
  -- finishes before the purge starts, and one queued behind it finds the membership gone.
  PERFORM pg_advisory_xact_lock(1122631681, (p_workspace_id % 2147483648)::int);
  IF NOT EXISTS (SELECT 1 FROM workspace_membership
                 WHERE user_id = p_user_id AND workspace_id = p_workspace_id AND role = 'owner') THEN
    RAISE EXCEPTION 'account_not_found' USING ERRCODE = 'P0002';
  END IF;
  -- Row lock first: waits for in-flight workspace writers (they hold the workspace row FOR SHARE, see
  -- app.db.ownership.require_live_workspace) and makes later ones queue until this transaction ends.
  UPDATE workspace SET name = 'deleted' WHERE id = p_workspace_id;
  PERFORM set_config('beanlog.workspace_id', p_workspace_id::text, true);
  PERFORM set_config('beanlog.purging', 'on', true);
  SELECT coalesce(array_agg(k), '{{}}') INTO keys FROM (
    SELECT storage_key AS k FROM coffee_photo WHERE workspace_id = p_workspace_id
    UNION ALL SELECT storage_key FROM visit_photo WHERE workspace_id = p_workspace_id) p;
  FOREACH t IN ARRAY ARRAY[{_ARRAY}] LOOP
    EXECUTE format('DELETE FROM %I WHERE workspace_id = $1', t) USING p_workspace_id;
    GET DIAGNOSTICS n = ROW_COUNT;
    IF n > 0 THEN rows := rows || jsonb_build_object(t, n); END IF;
  END LOOP;
  UPDATE registration_invite SET used_by_user_id = NULL WHERE used_by_user_id = p_user_id;
  DELETE FROM recovery_token WHERE user_id = p_user_id;
  UPDATE auth_event SET user_id = NULL, session_id = NULL WHERE user_id = p_user_id;
  DELETE FROM auth_refresh_token WHERE session_id IN (SELECT id FROM auth_session WHERE user_id = p_user_id);
  DELETE FROM auth_session WHERE user_id = p_user_id;
  DELETE FROM workspace_membership WHERE user_id = p_user_id;
  DELETE FROM user_account WHERE id = p_user_id;
  UPDATE workspace SET name = 'deleted' WHERE id = p_workspace_id;
  INSERT INTO auth_event (event_type, created_at) VALUES ('account_deleted', now());
  PERFORM set_config('beanlog.purging', 'off', true);
  PERFORM set_config('beanlog.workspace_id', previous, true);
  RETURN jsonb_build_object('rows', rows, 'photo_keys', to_jsonb(keys));
END $$""",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError(
        "The PostgreSQL purge-lock revision cannot be downgraded in place: restore a backup taken before it instead."
    )

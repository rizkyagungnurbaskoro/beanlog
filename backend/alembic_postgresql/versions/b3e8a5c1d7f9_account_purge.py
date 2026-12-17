"""PostgreSQL: reviewed account purge function (Phase 8A, S-2)

Revision ID: b3e8a5c1d7f9
Revises: a1d6f3b8c2e4
Create Date: 2026-12-17 11:00:00

PostgreSQL-only revision; the SQLite schema does not change, so SQLite head
``e7b2c9d4a186`` still pairs with it (tests/test_migration_pairing.py).

Why: deleting an account must remove ledger rows, bags, brews, completed cupping
sessions and the workspace's data, which the invariant triggers refuse by design and
which the runtime role has no DELETE privilege for. Instead of giving the runtime role
broader rights or switching triggers off, this revision adds ONE reviewed entry point:

* ``beanlog_purge_account(user_id, workspace_id) RETURNS jsonb`` is ``SECURITY DEFINER``
  (owner: the migration role, ``search_path`` pinned). ``EXECUTE`` is revoked from PUBLIC
  and granted to the runtime and maintenance roles only. It checks that the user owns the
  workspace, publishes that workspace to row-level security itself, deletes every
  workspace-owned table child-first (names are a fixed list, a test compares it with the
  catalog), then the account, sessions, refresh tokens, recovery tokens and membership; the
  workspace row stays as an anonymous tombstone (``trg_workspace_no_delete`` is kept). It
  returns the row counts and the photo storage keys so the caller can remove the files.
* ``beanlog_purging()`` is true only while that function runs: its transaction-local flag is
  set AND ``current_user`` is the function owner (inside a definer function ``current_user``
  is the owner; a runtime session that sets the flag itself stays ``beanlog_app`` and gets
  nothing). ``beanlog_abort()`` (DELETE triggers only) and ``beanlog_fail()`` consult it, so
  the delete-guard triggers let the purge through and nothing else.

Residual risk (accepted with DB-3/DB-4, docs/beta-readiness.md): a compromised runtime role
can already read and write identity tables and set the workspace context; it can now also
call the purge for a workspace id it knows. The function never touches other tables or roles.

Downgrade is refused like the other PostgreSQL revisions.
"""

from typing import Sequence, Union

from alembic import op

revision: str = "b3e8a5c1d7f9"
down_revision: Union[str, None] = "a1d6f3b8c2e4"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

APP = "beanlog_app"
MAINT = "beanlog_maint"
ABORT_SQLSTATE = "23B01"

# Children before parents; the sync bookkeeping goes last because change capture (AFTER DELETE
# triggers on the product tables) keeps writing to it while rows are deleted.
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
    """CREATE FUNCTION beanlog_purging() RETURNS boolean
LANGUAGE sql STABLE AS
$$ SELECT coalesce(current_setting('beanlog.purging', true), '') = 'on'
   AND current_user = (SELECT pg_get_userbyid(p.proowner) FROM pg_proc p
                       WHERE p.proname = 'beanlog_purge_account' AND p.pronamespace = 'public'::regnamespace) $$""",
    f"""CREATE OR REPLACE FUNCTION beanlog_abort() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
  IF TG_OP = 'DELETE' AND beanlog_purging() THEN
    RETURN OLD;
  END IF;
  RAISE EXCEPTION USING ERRCODE = '{ABORT_SQLSTATE}', MESSAGE = TG_ARGV[0];
END $$""",
    f"""CREATE OR REPLACE FUNCTION beanlog_fail(token text) RETURNS void
LANGUAGE plpgsql AS $$
BEGIN
  IF beanlog_purging() THEN
    RETURN;
  END IF;
  RAISE EXCEPTION USING ERRCODE = '{ABORT_SQLSTATE}', MESSAGE = token;
END $$""",
    f"""CREATE FUNCTION beanlog_purge_account(p_user_id bigint, p_workspace_id bigint) RETURNS jsonb
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, public AS $$
DECLARE
  t text;
  n bigint;
  rows jsonb := '{{}}'::jsonb;
  keys text[];
  previous text := coalesce(current_setting('beanlog.workspace_id', true), '');
BEGIN
  IF NOT EXISTS (SELECT 1 FROM workspace_membership
                 WHERE user_id = p_user_id AND workspace_id = p_workspace_id AND role = 'owner') THEN
    RAISE EXCEPTION 'account_not_found' USING ERRCODE = 'P0002';
  END IF;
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
    "REVOKE ALL ON FUNCTION beanlog_purge_account(bigint, bigint) FROM PUBLIC",
    f"GRANT EXECUTE ON FUNCTION beanlog_purge_account(bigint, bigint) TO {APP}, {MAINT}",
]


def upgrade() -> None:
    for statement in STATEMENTS:
        op.execute(statement)


def downgrade() -> None:
    raise RuntimeError(
        "The PostgreSQL purge revision cannot be downgraded in place: restore a backup taken before it instead."
    )

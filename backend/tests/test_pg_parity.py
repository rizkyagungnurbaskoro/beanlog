"""Executable invariant parity matrix for PostgreSQL (Phase 7B).

Every trigger PostgreSQL must carry (``app.ops.pg_schema.REQUIRED_TRIGGERS``) has a case
here that makes it fire with raw SQL and checks its token; most cases also show the
accepted boundary. ``test_matrix_covers_every_required_trigger`` keeps the matrix
complete. The SQLite counterparts are tests/test_inventory_triggers.py,
tests/test_library_constraints.py and the raw-SQL tests in the domain test files.

Raw SQL runs as the schema OWNER: it holds every table privilege, so what refuses the
write is the trigger itself and not a missing GRANT (the runtime role is narrower still,
tests/test_pg_security.py). The owner is subject to FORCE ROW LEVEL SECURITY, so the
connection pins workspace 1, the workspace of the ``api`` client. Each case gets its own
connection and everything it does is rolled back.
"""

from __future__ import annotations

from typing import Callable

import pytest

from app.ops import pg_schema
from app.sync import schema_checks as sync_checks
from tests import dbraw
from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import cancel, consume, mk_bag, post

pytestmark = pytest.mark.postgresql_only

S = "/api/v1/brews"
R = "/api/v1/recipes"
X = "/api/v1/experiments"
C = "/api/v1/cupping"
V = "/api/v1/visits"
E = "/api/v1/equipment"
NOW = "2026-01-01 00:00:00+00"


def _ok(r, status=(200, 201)):
    assert r.status_code in (status if isinstance(status, tuple) else (status,)), r.text
    return r.json()


@pytest.fixture(scope="module")
def _world(pg_cluster, tmp_path_factory):
    """Build the world once per module through the API into its own database, then freeze
    that database as a template. Every test gets a fresh clone (``w``), so isolation is
    the same as building it per test, without ~0.8 s of API calls per case."""
    from app.db.session import reset_db_state
    from tests.auth_helpers import authed_client
    from tests.conftest import next_pg_name, seed_fixture_workspace, use_pg_database

    name = next_pg_name()
    pg_cluster.create_database(name, template=pg_cluster.template)
    try:
        with pytest.MonkeyPatch.context() as mp:  # same guards as isolated_db
            from app.core.config import Settings

            for key in [k for k in __import__("os").environ if k.startswith("BEANLOG_")]:
                mp.delenv(key)
            mp.setitem(Settings.model_config, "env_file", None)
            data = tmp_path_factory.mktemp("world")
            mp.setenv("BEANLOG_DATA_DIR", str(data))
            use_pg_database(mp, pg_cluster, name)
            seed_fixture_workspace()
            with authed_client(claim=True) as api:
                ids = _build_world(api)
            reset_db_state()  # no connection may remain open on a template
        reset_db_state()
        pg_cluster.mark_template(name)
        yield name, ids
    finally:
        pg_cluster.drop_database(name)


@pytest.fixture
def w(pg_cluster, _world, monkeypatch):
    """A private copy of the world (workspace 1, signed-in account included)."""
    from tests.conftest import next_pg_name, use_pg_database

    template, ids = _world
    name = next_pg_name()
    pg_cluster.create_database(name, template=template)
    use_pg_database(monkeypatch, pg_cluster, name)
    yield ids
    from app.db.session import reset_db_state

    reset_db_state()
    pg_cluster.drop_database(name)


def _build_world(api) -> dict:
    """One of everything, built through the API in workspace 1."""
    roaster = make_roaster(api)
    a = make_coffee(api, "A", roaster_id=roaster["id"], tasting_notes=["jasmine"])
    b = make_coffee(api, "B")
    a1 = mk_bag(api, a["id"], 250_000)["bag"]["id"]
    a2 = mk_bag(api, a["id"], 250_000)["bag"]["id"]
    _ok(cancel(api, a2))
    b1 = mk_bag(api, b["id"], 250_000)["bag"]["id"]
    b2 = mk_bag(api, b["id"], 1_000)["bag"]["id"]
    _ok(consume(api, b2, 1_000))
    cons = _ok(consume(api, a1, 1_000))["events"][0]["id"]
    _ok(_equipment := api.post(E, json={"category": "brewer", "name": "V60"}), 201)
    recipe = _ok(api.post(R, json={
        "name": "House", "coffee_id": a["id"], "dose_mg": 15_000, "water_mg": 250_000,
        "steps": [{"kind": "bloom", "start_s": 0, "water_target_mg": 30_000}],
    }), 201)
    other = _ok(api.post(R, json={"name": "Other", "coffee_id": a["id"], "dose_mg": 15_000, "water_mg": 250_000}), 201)
    _ok(api.put(f"/api/v1/coffees/{a['id']}/preferred-recipe", json={"recipe_id": recipe["id"]}))
    exp = _ok(api.post(X, json={"coffee_id": a["id"], "title": "T", "objective": "sweetness",
                                "baseline_version_id": recipe["current_version"]["id"]}), 201)
    _ok(api.post(f"{X}/{exp['id']}/variants", json={"label": "Finer", "changes": {"grind_setting": "21"}}), 201)
    draft = _ok(post(api, S, {"bag_id": a1}), 201)["id"]
    done = _ok(post(api, S, {"bag_id": a1}), 201)["id"]
    brew_event = _ok(post(api, f"{S}/{done}/complete", {"dose_mg": 15_000}))["inventory_event_ids"][0]
    _ok(api.put(f"{S}/{done}/review", json={"enjoyment": 6}))
    cup_done = _ok(api.post(C, json={"title": "Done"}), 201)["id"]
    s1 = _ok(api.post(f"{C}/{cup_done}/samples", json={"coffee_label": "one"}), 201)["samples"][0]["id"]
    _ok(api.post(f"{C}/{cup_done}/samples", json={"coffee_label": "two"}), 201)
    _ok(post(api, f"{C}/{cup_done}/complete", {"preferred_sample_id": s1}))
    cup_draft = _ok(api.post(C, json={"title": "Draft"}), 201)["id"]
    d1 = _ok(api.post(f"{C}/{cup_draft}/samples", json={"coffee_label": "x"}), 201)["samples"][0]["id"]
    visit = _ok(api.post(V, json={"venue_name": "Cafe"}), 201)["id"]
    _ok(api.post("/api/v1/tastings", json={"visit_id": visit, "context": "cafe"}), 201)
    sync = _build_sync_world(api)
    con = dbraw.raw(role="owner")
    purchase = con.execute("SELECT id FROM inventory_event WHERE bag_id=? AND event_type='purchase'", (a1,)).fetchone()[0]
    for key, sql in SYNC_IDS.items():
        sync[key] = con.execute(sql).fetchone()[0]
    con.execute(PHOTO, (a["id"], None, f"{1:032x}.png", f"{1:064x}", False, 0))
    con.execute(VISIT_PHOTO, (visit, f"{2:032x}.png", f"{2:064x}", 0))
    con.commit()
    con.close()
    return dict(roaster=roaster["id"], a=a["id"], b=b["id"], a1=a1, a2=a2, b1=b1, b2=b2, cons=cons, purchase=purchase,
                recipe=recipe["id"], v1=recipe["current_version"]["id"], other_v=other["current_version"]["id"],
                exp=exp["id"], draft=draft, done=done, brew_event=brew_event, cup_done=cup_done, s1=s1,
                cup_draft=cup_draft, d1=d1, visit=visit, **sync)


SYNC_IDS = {
    "historical": "SELECT id FROM brew_observation WHERE stock_status='historical' ORDER BY id LIMIT 1",
    "pending": "SELECT id FROM brew_observation WHERE stock_status='pending'",
    "untracked": "SELECT id FROM brew_observation WHERE stock_status='not_tracked'",
    "run": "SELECT id FROM brew_template_run WHERE session_id IS NOT NULL",
    "obs_run": "SELECT id FROM brew_template_run WHERE observation_id IS NOT NULL",
    "synced_brew": "SELECT session_id FROM brew_template_run WHERE session_id IS NOT NULL",
    "s_coffee": "SELECT id FROM coffee WHERE name='S'",
    "batch": "SELECT id FROM import_batch",
    "favorite": "SELECT id FROM recipe_favorite",
    "device": "SELECT id FROM sync_device",
}


def _build_sync_world(api) -> dict:
    """Sync rows of every kind (Phase 7C) through the sync and import APIs."""
    import json as _json
    from pathlib import Path as _Path

    from tests.sync_helpers import brew_payload, one, register_coffee

    golden = _json.loads((_Path(__file__).parent / "fixtures" / "brewbench_golden_v1.json").read_text())["cases"][0]
    run = {"template_id": golden["template_id"], "engine_version": 1, "inputs": golden["inputs"],
           "calculated": golden["calculated"]}
    coffee, bag = register_coffee(api, name="S", weight=20_000)
    assert one(api, "complete_brew", brew_payload(coffee, bag, dose=18_000, template=run))["outcome"] == "applied"
    assert one(api, "complete_brew", brew_payload(coffee, bag, dose=18_000, template=run))["outcome"] == "recorded_with_conflict"
    assert one(api, "complete_brew", brew_payload(coffee, None))["outcome"] == "applied"
    export = _json.loads((_Path(__file__).parent / "fixtures" / "brewbench_export_synthetic.json").read_text())
    _ok(api.post("/api/v1/imports/brewbench", json={"export": export}))
    return {}


PHOTO = ("INSERT INTO coffee_photo (workspace_id, public_id, coffee_id, bag_id, kind, storage_key, content_type, byte_size,"
         " width, height, sha256, is_primary, position, created_at) VALUES (1, gen_random_uuid(), ?, ?, 'package', ?,"
         " 'image/png', 10, 1, 1, ?, ?, ?, '2026-01-01 00:00:00+00')")
VISIT_PHOTO = ("INSERT INTO visit_photo (workspace_id, public_id, visit_id, storage_key, content_type, byte_size, width,"
               " height, sha256, position, created_at) VALUES (1, gen_random_uuid(), ?, ?, 'image/png', 10, 1, 1, ?, ?,"
               " '2026-01-01 00:00:00+00')")


def copy_row(con, table: str, row_id: int, **override) -> None:
    """INSERT a copy of a row with overrides (fresh id and public_id)."""
    cols = [c for c in con.columns(table) if c != "id"]
    exprs, params = [], []
    for c in cols:
        if c in override:
            exprs.append("?")
            params.append(override[c])
        elif c == "public_id":
            exprs.append("gen_random_uuid()")
        else:
            exprs.append(c)
    con.execute(f"INSERT INTO {table} ({', '.join(cols)}) SELECT {', '.join(exprs)} FROM {table} WHERE id=?",
                (*params, row_id))


def event(con, w, bag: int, kind: str, delta: int, corrects: int | None = None, reason: str | None = None) -> None:
    copy_row(con, "inventory_event", w["cons"], bag_id=bag, event_type=kind, delta_mg=delta,
             corrects_event_id=corrects, reason=reason)


def rejects(con, token: str, sql: str, params=()) -> None:
    with pytest.raises(dbraw.IntegrityError, match=token):
        con.execute(sql, params)


CASES: dict[str, Callable] = {}


def case(*triggers: str):
    def register(fn):
        for t in triggers:
            CASES[t] = fn
        return fn
    return register


# --- inventory ------------------------------------------------------------------------


@case("trg_inventory_event_no_update", "trg_inventory_event_no_delete")
def _ledger_append_only(con, w):
    rejects(con, "inventory_event_immutable", "UPDATE inventory_event SET reason='x' WHERE id=?", (w["cons"],))
    rejects(con, "inventory_event_immutable", "DELETE FROM inventory_event WHERE id=?", (w["cons"],))


@case("trg_coffee_bag_no_delete")
def _bag_undeletable(con, w):
    rejects(con, "coffee_bag_undeletable", "DELETE FROM coffee_bag WHERE id=?", (w["a1"],))


@case("trg_coffee_bag_opened_sticky")
def _opened_sticky(con, w):
    con.execute("UPDATE coffee_bag SET opened_on='2026-01-02' WHERE id=?", (w["a1"],))
    con.execute("UPDATE coffee_bag SET opened_on='2026-01-03' WHERE id=?", (w["a1"],))  # re-dating is allowed
    rejects(con, "coffee_bag_opened_irreversible", "UPDATE coffee_bag SET opened_on=NULL WHERE id=?", (w["a1"],))


@case("trg_coffee_bag_immutable")
def _bag_immutable(con, w):
    rejects(con, "coffee_bag_immutable", "UPDATE coffee_bag SET purchased_weight_mg=1 WHERE id=?", (w["a1"],))
    rejects(con, "coffee_bag_immutable", "UPDATE coffee_bag SET coffee_id=? WHERE id=?", (w["b"], w["a1"]))
    con.execute("UPDATE coffee_bag SET notes='fine' WHERE id=?", (w["a1"],))


@case("trg_coffee_bag_cancelled_readonly")
def _cancelled_readonly(con, w):
    rejects(con, "coffee_bag_cancelled_readonly", "UPDATE coffee_bag SET notes='x' WHERE id=?", (w["a2"],))


@case("trg_coffee_bag_close")
def _close_rules(con, w):
    rejects(con, "coffee_bag_close_requires_zero", "UPDATE coffee_bag SET finished_at=now() WHERE id=?", (w["a1"],))
    rejects(con, "coffee_bag_cancel_requires_event", "UPDATE coffee_bag SET cancelled_at=now() WHERE id=?", (w["b2"],))
    con.execute("UPDATE coffee_bag SET finished_at=now() WHERE id=?", (w["b2"],))  # empty bag: finishing is fine


@case("trg_inventory_event_insert")
def _ledger_rules(con, w):
    with pytest.raises(dbraw.IntegrityError, match="inventory_negative_balance"):
        event(con, w, w["a1"], "consumption", -10_000_000)
    with pytest.raises(dbraw.IntegrityError, match="inventory_bag_closed"):
        event(con, w, w["a2"], "consumption", -1)
    with pytest.raises(dbraw.IntegrityError, match="inventory_purchase_invalid"):
        event(con, w, w["a1"], "purchase", 250_000)
    with pytest.raises(dbraw.IntegrityError, match="inventory_correction_invalid"):
        event(con, w, w["a1"], "correction", 1, corrects=w["purchase"], reason="r")
    with pytest.raises(dbraw.IntegrityError, match="inventory_correction_bounds"):
        event(con, w, w["a1"], "correction", 2_000, corrects=w["cons"], reason="r")  # would flip the sign
    with pytest.raises(dbraw.IntegrityError, match="inventory_balance_overflow"):
        event(con, w, w["a1"], "adjustment", 49_800_000, reason="r")
    event(con, w, w["a1"], "consumption", -1)  # the boundary that is fine
    event(con, w, w["a1"], "correction", 500, corrects=w["cons"], reason="r")


@case("trg_inventory_event_brew_correction", "trg_inventory_event_brew_grant_used", "trg_brew_correction_grant_insert")
def _brew_owned_corrections(con, w):
    with pytest.raises(dbraw.IntegrityError, match="brew_owned_event_correction"):
        event(con, w, w["a1"], "correction", 1_000, corrects=w["brew_event"], reason="r")
    rejects(con, "brew_correction_grant_invalid",
            "INSERT INTO brew_correction_grant (workspace_id, event_id) VALUES (1, ?)", (w["cons"],))
    con.execute("INSERT INTO brew_correction_grant (workspace_id, event_id) VALUES (1, ?)", (w["brew_event"],))
    event(con, w, w["a1"], "correction", 1_000, corrects=w["brew_event"], reason="r")  # the grant allows one
    assert con.execute("SELECT count(*) FROM brew_correction_grant").fetchone()[0] == 0  # and is consumed


# --- photos -----------------------------------------------------------------------------


@case("trg_coffee_photo_limit")
def _coffee_photo_limit(con, w):
    for n in range(2, 11):  # the fixture holds one
        con.execute(PHOTO, (w["a"], None, f"{n + 100:032x}.png", f"{n + 100:064x}", False, n))
    rejects(con, "coffee_photo_limit", PHOTO, (w["a"], None, f"{999:032x}.png", f"{999:064x}", False, 11))


@case("trg_coffee_photo_bag_insert", "trg_coffee_photo_bag_update")
def _coffee_photo_bag(con, w):
    rejects(con, "coffee_photo_bag_mismatch", PHOTO, (w["a"], w["b1"], f"{300:032x}.png", f"{300:064x}", False, 5))
    con.execute(PHOTO, (w["a"], w["a1"], f"{301:032x}.png", f"{301:064x}", False, 6))
    rejects(con, "coffee_photo_bag_mismatch", "UPDATE coffee_photo SET bag_id=? WHERE sha256=?", (w["b1"], f"{301:064x}"))


@case("trg_coffee_photo_immutable")
def _coffee_photo_immutable(con, w):
    rejects(con, "coffee_photo_immutable", "UPDATE coffee_photo SET sha256=? WHERE coffee_id=?", ("d" * 64, w["a"]))
    con.execute("UPDATE coffee_photo SET caption='ok' WHERE coffee_id=?", (w["a"],))


@case("trg_visit_photo_limit")
def _visit_photo_limit(con, w):
    for n in range(2, 11):
        con.execute(VISIT_PHOTO, (w["visit"], f"{n + 200:032x}.png", f"{n + 200:064x}", n))
    rejects(con, "sensory_visit_photo_limit", VISIT_PHOTO, (w["visit"], f"{998:032x}.png", f"{998:064x}", 11))


@case("trg_visit_photo_immutable")
def _visit_photo_immutable(con, w):
    rejects(con, "sensory_visit_photo_immutable", "UPDATE visit_photo SET sha256=? WHERE visit_id=?", ("d" * 64, w["visit"]))


# --- brewing ---------------------------------------------------------------------------


@case("trg_recipe_version_immutable", "trg_recipe_step_immutable")
def _recipes_immutable(con, w):
    rejects(con, "brew_recipe_version_immutable", "UPDATE recipe_version SET dose_mg=1 WHERE id=?", (w["v1"],))
    rejects(con, "brew_recipe_step_immutable", "UPDATE recipe_step SET start_s=5 WHERE recipe_version_id=?", (w["v1"],))


@case("trg_coffee_preferred_recipe_insert", "trg_coffee_preferred_recipe_update")
def _preferred_recipe(con, w):
    cols = con.columns("coffee_preferred_recipe")
    sel = ", ".join("?" if c == "coffee_id" else c for c in cols)
    rejects(con, "brew_preferred_recipe_mismatch",
            f"INSERT INTO coffee_preferred_recipe ({', '.join(cols)}) SELECT {sel} FROM coffee_preferred_recipe WHERE coffee_id=?",
            (w["b"], w["a"]))
    rejects(con, "brew_preferred_recipe_mismatch",
            "UPDATE coffee_preferred_recipe SET recipe_version_id=? WHERE coffee_id=?", (w["other_v"], w["a"]))


@case("trg_brew_session_bag_insert", "trg_brew_session_bag_update")
def _session_bag(con, w):
    with pytest.raises(dbraw.IntegrityError, match="brew_session_bag_mismatch"):
        copy_row(con, "brew_session", w["draft"], bag_id=w["b1"])
    rejects(con, "brew_session_bag_mismatch", "UPDATE brew_session SET bag_id=? WHERE id=?", (w["b1"], w["draft"]))


@case("trg_brew_session_arm_insert", "trg_brew_session_arm_update")
def _session_arm(con, w):
    with pytest.raises(dbraw.IntegrityError, match="brew_session_experiment_arm"):
        copy_row(con, "brew_session", w["draft"], experiment_id=w["exp"], recipe_version_id=w["other_v"])
    rejects(con, "brew_session_experiment_arm", "UPDATE brew_session SET experiment_id=?, recipe_version_id=? WHERE id=?",
            (w["exp"], w["other_v"], w["draft"]))
    con.execute("UPDATE brew_session SET experiment_id=?, recipe_version_id=? WHERE id=?", (w["exp"], w["v1"], w["draft"]))


@case("trg_brew_session_locked")
def _session_locked(con, w):
    rejects(con, "brew_session_locked", "UPDATE brew_session SET brewed_at=brewed_at + interval '1 minute' WHERE id=?",
            (w["done"],))
    con.execute("UPDATE brew_session SET brewed_at=brewed_at + interval '1 minute' WHERE id=?", (w["draft"],))


@case("trg_brew_session_status")
def _session_status(con, w):
    rejects(con, "brew_session_status_transition", "UPDATE brew_session SET status='draft' WHERE id=?", (w["done"],))


@case("trg_brew_session_event_insert", "trg_brew_session_event_update")
def _session_event(con, w):
    with pytest.raises(dbraw.IntegrityError, match="brew_session_event_mismatch"):
        copy_row(con, "brew_session", w["draft"], consumption_event_id=w["purchase"])
    rejects(con, "brew_session_event_mismatch", "UPDATE brew_session SET consumption_event_id=? WHERE id=?",
            (w["cons"], w["done"]))


@case("trg_brew_session_ledger_insert", "trg_brew_session_ledger_update")
def _session_ledger(con, w):
    with pytest.raises(dbraw.IntegrityError, match="brew_session_ledger_mismatch"):
        copy_row(con, "brew_session", w["done"], consumption_event_id=w["cons"], dose_mg=999)
    rejects(con, "brew_session_ledger_mismatch", "UPDATE brew_session SET dose_mg=dose_mg + 1 WHERE id=?", (w["done"],))


@case("trg_brew_session_undeletable")
def _session_undeletable(con, w):
    rejects(con, "brew_session_undeletable", "DELETE FROM brew_session WHERE id=?", (w["done"],))
    con.execute("DELETE FROM brew_session WHERE id=?", (w["draft"],))  # drafts may go


@case("trg_brew_review_completed")
def _review_needs_completed(con, w):
    cols = con.columns("brew_review")
    sel = ", ".join("?" if c == "session_id" else c for c in cols)
    rejects(con, "brew_review_requires_completed",
            f"INSERT INTO brew_review ({', '.join(cols)}) SELECT {sel} FROM brew_review WHERE session_id=?",
            (w["draft"], w["done"]))


# --- sensory ----------------------------------------------------------------------------


@case("trg_tasting_sample_insert")
def _sample_insert(con, w):
    with pytest.raises(dbraw.IntegrityError, match="sensory_cupping_completed"):
        copy_row(con, "tasting", w["s1"], sample_label="Z", sample_position=9, is_preferred=0)


@case("trg_tasting_sample_delete")
def _sample_delete(con, w):
    rejects(con, "sensory_cupping_completed", "DELETE FROM tasting WHERE id=?", (w["s1"],))
    con.execute("DELETE FROM tasting WHERE id=?", (w["d1"],))


@case("trg_tasting_sample_session_fixed")
def _sample_session_fixed(con, w):
    rejects(con, "sensory_sample_session_fixed", "UPDATE tasting SET cupping_session_id=NULL WHERE id=?", (w["d1"],))
    rejects(con, "sensory_sample_session_fixed", "UPDATE tasting SET cupping_session_id=? WHERE id=?", (w["cup_done"], w["d1"]))


@case("trg_tasting_sample_identity_fixed")
def _sample_identity_fixed(con, w):
    rejects(con, "sensory_cupping_completed", "UPDATE tasting SET sample_label='Q' WHERE id=?", (w["s1"],))
    rejects(con, "sensory_cupping_completed", "UPDATE tasting SET is_preferred=0 WHERE id=?", (w["s1"],))
    con.execute("UPDATE tasting SET enjoyment=5 WHERE id=?", (w["s1"],))  # observations stay editable


@case("trg_cupping_session_completed_fixed")
def _cupping_fixed(con, w):
    rejects(con, "sensory_cupping_completed", "UPDATE cupping_session SET status='draft', completed_at=NULL WHERE id=?",
            (w["cup_done"],))
    rejects(con, "sensory_cupping_completed", "UPDATE cupping_session SET held_at=held_at - interval '1 day' WHERE id=?",
            (w["cup_done"],))


@case("trg_cupping_session_undeletable")
def _cupping_undeletable(con, w):
    rejects(con, "sensory_cupping_undeletable", "DELETE FROM cupping_session WHERE id=?", (w["cup_done"],))


# --- sync (Phase 7C) ------------------------------------------------------------------------


@case("trg_brew_observation_immutable")
def _observation_immutable(con, w):
    rejects(con, "observation_immutable", "UPDATE brew_observation SET note='x' WHERE id=?", (w["historical"],))
    rejects(con, "observation_immutable", "UPDATE brew_observation SET dose_mg=1 WHERE id=?", (w["pending"],))
    rejects(con, "observation_immutable", "UPDATE brew_observation SET stock_status='pending', stock_conflict="
            "'insufficient_stock', bag_id=(SELECT bag_id FROM brew_observation WHERE id=?) WHERE id=?",
            (w["pending"], w["untracked"]))
    con.execute("UPDATE brew_observation SET note='reviewed', enjoyment=7 WHERE id=?", (w["pending"],))  # allowed
    con.execute("UPDATE brew_observation SET stock_status='resolved_no_deduction', resolution_reason='r',"
                " resolved_at=now() WHERE id=?", (w["pending"],))
    rejects(con, "observation_immutable", "UPDATE brew_observation SET stock_status='pending', resolution_reason=NULL,"
            " resolved_at=NULL WHERE id=?", (w["pending"],))


@case("trg_brew_observation_undeletable")
def _observation_undeletable(con, w):
    rejects(con, "observation_undeletable", "DELETE FROM brew_observation WHERE id=?", (w["untracked"],))


@case("trg_brew_observation_resolution")
def _observation_resolution(con, w):
    con.execute("ALTER TABLE brew_observation DISABLE TRIGGER trg_brew_observation_immutable")
    rejects(con, "observation_resolution_invalid", "UPDATE brew_observation SET stock_status='resolved_deducted',"
            " resolved_session_id=?, resolved_at=now() WHERE id=?", (w["draft"], w["pending"]))
    rejects(con, "observation_resolution_invalid", "UPDATE brew_observation SET stock_status='resolved_deducted',"
            " resolved_session_id=?, resolved_at=now() WHERE id=?", (w["done"], w["pending"]))  # other coffee
    con.execute("UPDATE brew_observation SET stock_status='resolved_deducted', resolved_session_id=?, resolved_at=now()"
                " WHERE id=?", (w["synced_brew"], w["pending"]))


@case("trg_brew_template_run_immutable")
def _template_run_immutable(con, w):
    rejects(con, "template_run_immutable", "UPDATE brew_template_run SET engine_version=2 WHERE id=?", (w["run"],))


@case("trg_sync_operation_immutable", "trg_sync_operation_undeletable")
def _sync_operation_immutable(con, w):
    rejects(con, "sync_operation_immutable", "UPDATE sync_operation SET outcome='rejected'")
    rejects(con, "sync_operation_immutable", "DELETE FROM sync_operation")


@case("trg_import_source_record_immutable")
def _source_record_immutable(con, w):
    rejects(con, "source_record_immutable", "UPDATE import_source_record SET source_values='{}'")


@case("trg_import_batch_immutable")
def _import_batch_immutable(con, w):
    rejects(con, "import_batch_immutable", "UPDATE import_batch SET report_json='{}' WHERE id=?", (w["batch"],))


# Capture: every trigger records its change. Each case disables every other user trigger
# of the table (rolled back), fires exactly the trigger under test and checks that the
# workspace revision advanced and the newest change names the expected entity type.
CAPTURE_ROWS = {  # table -> (entity type, world row, unique overrides for a copy)
    "roaster": ("roaster", "roaster", {"name": "Copy"}),
    "coffee": ("coffee", "b", {"name": "Copy"}),
    "coffee_bag": ("bag", "b1", {}),
    "equipment": ("equipment", None, {"name": "Copy"}),
    "recipe": ("recipe", None, {"name": "Copy"}),
    "recipe_version": ("recipe_version", "v1", {"version_number": 99}),
    "brew_session": ("brew", "draft", {}),
    "brew_observation": ("brew_observation", "untracked", {}),
    "recipe_favorite": ("recipe_favorite", "favorite", {"template_id": "classic"}),
}
CHILD_ROWS = {  # table -> (parent entity type, insert sql, update sql, delete sql)
    "coffee_tasting_note": ("coffee",
        "INSERT INTO coffee_tasting_note (workspace_id, coffee_id, position, note) VALUES (1, :b, 9, 'zz')",
        "UPDATE coffee_tasting_note SET note=note WHERE coffee_id=:a",
        "DELETE FROM coffee_tasting_note WHERE coffee_id=:a"),
    "coffee_preferred_recipe": ("coffee",
        "INSERT INTO coffee_preferred_recipe (workspace_id, coffee_id, recipe_id, set_at)"
        " SELECT 1, :b, recipe_id, set_at FROM coffee_preferred_recipe WHERE coffee_id=:a",
        "UPDATE coffee_preferred_recipe SET set_at=set_at WHERE coffee_id=:a",
        "DELETE FROM coffee_preferred_recipe WHERE coffee_id=:a"),
    "coffee_photo": ("coffee", None,
        "UPDATE coffee_photo SET position=position WHERE coffee_id=:a",
        "DELETE FROM coffee_photo WHERE coffee_id=:a"),
    "inventory_event": ("bag", None, None, None),
    "recipe_step": ("recipe_version",
        "INSERT INTO recipe_step (workspace_id, recipe_version_id, position, kind, start_s)"
        " VALUES (1, :v1, 9, 'pour', 10)", None, None),
    "brew_review": ("brew",
        "INSERT INTO brew_review (workspace_id, session_id, enjoyment, observed_notes, created_at, updated_at)"
        " SELECT 1, :draft, enjoyment, observed_notes, created_at, updated_at FROM brew_review WHERE session_id=:done",
        "UPDATE brew_review SET enjoyment=enjoyment WHERE session_id=:done",
        "DELETE FROM brew_review WHERE session_id=:done"),
}


def _named(sql: str, w: dict) -> tuple[str, tuple]:
    import re as _re

    names = _re.findall(r":([a-z0-9_]+)", sql)
    return _re.sub(r":[a-z0-9_]+", "?", sql), tuple(w[n] for n in names)


def _capture_case(trigger: str):
    table, _, event = trigger.removeprefix("trg_").partition("_sync_")
    event, _, variant = event.partition("_")

    def run(con, w):
        con.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        con.execute(f"ALTER TABLE {table} ENABLE TRIGGER {trigger}")

        def rev():
            return con.execute("SELECT last_rev FROM sync_workspace_state WHERE workspace_id=1").fetchone()[0]

        def first_id(etype_table):
            return con.execute(f"SELECT max(id) FROM {etype_table}").fetchone()[0]

        if table == "brew_template_run":
            expected = "brew" if variant == "session" else "brew_observation"
            col, target = ("session_id", w["draft"]) if variant == "session" else ("observation_id", w["untracked"])
            before = rev()
            con.execute(f"INSERT INTO brew_template_run (workspace_id, {col}, template_id, engine_version, inputs_json,"
                        " created_at) VALUES (1, ?, 'classic', 1, '{}', now())", (target,))
        elif table in CAPTURE_ROWS:
            expected, row_key, override = CAPTURE_ROWS[table]
            row = w[row_key] if row_key else first_id(table)
            if event == "insert":
                before = rev()
                copy_row(con, table, row, **override)
            elif event == "update":
                before = rev()
                con.execute(f"UPDATE {table} SET workspace_id=workspace_id WHERE id=?", (row,))
            else:
                copy_row(con, table, row, **override)  # a fresh row without dependants
                before = rev()
                con.execute(f"DELETE FROM {table} WHERE id=(SELECT max(id) FROM {table})")
        else:
            expected, ins, upd, dele = CHILD_ROWS[table]
            if table == "inventory_event":
                before = rev()
                event_row = con.execute("SELECT id FROM inventory_event WHERE bag_id=? ORDER BY id DESC LIMIT 1",
                                        (w["b1"],)).fetchone()[0]
                copy_row(con, "inventory_event", event_row, event_type="adjustment", delta_mg=-1, reason="parity",
                         corrects_event_id=None)
            elif table == "coffee_photo" and event == "insert":
                before = rev()
                con.execute(PHOTO, (w["b"], None, f"{9:032x}.png", f"{9:064x}", False, 0))
            else:
                sql = {"insert": ins, "update": upd, "delete": dele}[event]
                before = rev()
                con.execute(*_named(sql, w))
        after = rev()
        assert after > before, (trigger, before, after)
        newest = con.execute("SELECT entity_type FROM sync_change WHERE workspace_id=1 AND rev=?", (after,)).fetchone()
        assert newest is not None and newest[0] == expected, (trigger, newest)
    return run


for _t in sync_checks.CAPTURE:
    CASES[_t] = _capture_case(_t)


# --- identity ---------------------------------------------------------------------------


@case("trg_workspace_no_delete")
def _workspace_undeletable(con, w):
    rejects(con, "workspace_undeletable", "DELETE FROM workspace WHERE id=1")


OWNED_WITH_PUBLIC = {t for t, public in (
    ("roaster", 1), ("coffee", 1), ("coffee_bag", 1), ("inventory_event", 1), ("coffee_photo", 1), ("equipment", 1),
    ("recipe", 1), ("recipe_version", 1), ("brew_experiment", 1), ("brew_session", 1), ("visit", 1),
    ("cupping_session", 1), ("tasting", 1), ("visit_photo", 1),
) if public}


def _ownership_case(table: str):
    def run(con, w):
        # Isolate the trigger under test: other BEFORE UPDATE triggers of the table (e.g. the
        # ledger's append-only trigger) would otherwise fire first. Rolled back on close.
        con.execute(f"ALTER TABLE {table} DISABLE TRIGGER USER")
        con.execute(f"ALTER TABLE {table} ENABLE TRIGGER trg_{table}_workspace_update")
        if table == "brew_correction_grant":
            con.execute("INSERT INTO brew_correction_grant (workspace_id, event_id) VALUES (1, ?)", (w["brew_event"],))
        assert con.execute(f"SELECT count(*) FROM {table}").fetchone()[0] > 0, table
        rejects(con, "workspace_isolation_violation", f"UPDATE {table} SET workspace_id = workspace_id + 1")
        if table in OWNED_WITH_PUBLIC:
            rejects(con, "workspace_isolation_violation", f"UPDATE {table} SET public_id = gen_random_uuid()")
    return run


for _t in sorted(t.removeprefix("trg_").removesuffix("_workspace_update")
                 for t in pg_schema.REQUIRED_TRIGGERS if t.endswith("_workspace_update")):
    CASES[f"trg_{_t}_workspace_update"] = _ownership_case(_t)


# --- the matrix ---------------------------------------------------------------------------


def test_matrix_covers_every_required_trigger():
    assert set(CASES) == set(pg_schema.REQUIRED_TRIGGERS)


@pytest.mark.parametrize("trigger", sorted(pg_schema.REQUIRED_TRIGGERS))
def test_trigger(trigger, w):
    con = dbraw.raw(role="owner")
    try:
        CASES[trigger](con, w)
    finally:
        con.close()  # rolls back


def test_trigger_errors_use_the_beanlog_sqlstate(w):
    import psycopg

    con = dbraw.raw(role="owner")
    try:
        with pytest.raises(psycopg.IntegrityError) as exc:
            con.execute("DELETE FROM coffee_bag WHERE id=?", (w["a1"],))
        assert exc.value.sqlstate == "23B01" and exc.value.diag.message_primary == "coffee_bag_undeletable"
    finally:
        con.close()


# --- declarative constraints spot checks --------------------------------------------------

BLANKS = {"empty": "", "spaces": "   ", "tab": "\t", "nbsp": " ", "zero_width_space": "​", "bom": "﻿",
          "ideographic_space": "　", "mixed": " ​\t  "}


@pytest.mark.parametrize("value", BLANKS.values(), ids=list(BLANKS))
def test_blank_or_invisible_names_rejected(api, value):
    con = dbraw.raw(role="owner")
    try:
        rejects(con, dbraw.CHECK, "INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at)"
                " VALUES (1, gen_random_uuid(), ?, FALSE, now(), now())", (value,))
    finally:
        con.close()


@pytest.mark.parametrize("value", ["Café", "珈琲", "Kaffee ☕", "x"])
def test_international_names_accepted(api, value):
    con = dbraw.raw(role="owner")
    try:
        con.execute("INSERT INTO roaster (workspace_id, public_id, name, is_favorite, created_at, updated_at)"
                    " VALUES (1, gen_random_uuid(), ?, FALSE, now(), now())", (value,))
    finally:
        con.close()


@pytest.mark.parametrize("sql, params", [
    ("UPDATE coffee_bag SET rest_days=-1 WHERE id=?", "a1"),
    ("UPDATE coffee_bag SET price_minor=1, currency=NULL WHERE id=?", "a1"),
    ("UPDATE coffee_bag SET price_minor=-1, currency='USD' WHERE id=?", "a1"),
    ("UPDATE coffee SET altitude_min_m=2000, altitude_max_m=1000 WHERE id=?", "a"),
    ("UPDATE tasting SET observed_notes='{\"a\": 1}' WHERE cupping_session_id IS NULL AND id > ?", None),
])
def test_check_constraints_reject(w, sql, params):
    con = dbraw.raw(role="owner")
    try:
        rejects(con, dbraw.CHECK, sql, (w[params] if params else 0,))
    finally:
        con.close()


def test_exact_money_up_to_the_documented_maximum(w):
    from app.inventory.models import MAX_PRICE_MINOR

    con = dbraw.raw(role="owner")
    try:
        con.execute("UPDATE coffee_bag SET price_minor=?, currency='USD' WHERE id=?", (MAX_PRICE_MINOR, w["a1"]))
        assert con.execute("SELECT price_minor FROM coffee_bag WHERE id=?", (w["a1"],)).fetchone()[0] == MAX_PRICE_MINOR
        rejects(con, dbraw.CHECK, "UPDATE coffee_bag SET price_minor=? WHERE id=?", (MAX_PRICE_MINOR + 1, w["a1"]))
    finally:
        con.close()


def test_identity_ids_are_never_reused(api):
    first = make_coffee(api, "first")["id"]
    last = make_coffee(api, "last")["id"]
    assert api.delete(f"/api/v1/coffees/{last}").status_code == 204
    assert make_coffee(api, "next")["id"] > last > first


def test_public_ids_are_unique_and_native_uuids(w):
    con = dbraw.raw(role="owner")
    try:
        assert con.execute("SELECT data_type FROM information_schema.columns WHERE table_name='coffee'"
                           " AND column_name='public_id'").fetchone()[0] == "uuid"
        con.execute("ALTER TABLE coffee DISABLE TRIGGER trg_coffee_workspace_update")  # rolled back on close
        with pytest.raises(dbraw.IntegrityError, match=dbraw.UNIQUE):
            con.execute("UPDATE coffee SET public_id=(SELECT public_id FROM coffee WHERE id=?) WHERE id=?", (w["a"], w["b"]))
    finally:
        con.close()

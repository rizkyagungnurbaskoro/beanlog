"""Raw-SQL invariant matrix: the database itself enforces the ledger rules.

Everything runs on a migrated temp DB through a plain sqlite3 connection (foreign
keys ON). Each rejected statement runs inside a SAVEPOINT; most are paired with an
accepted boundary case. When a BEFORE trigger and a CHECK could both fire, triggers
win (SQLite runs BEFORE triggers first), so token assertions are only made where
the order is unambiguous.
"""

import sqlite3

import pytest
from sqlalchemy.engine import make_url

from app.core.config import get_settings

pytestmark = pytest.mark.sqlite_only("raw sqlite3 trigger matrix with typeof()/affinity cases; PostgreSQL parity: tests/test_pg_parity.py")

MAX = 50_000_000
NOW = "2026-01-01 00:00:00"
BLANKS = {
    "tab": "char(9)",
    "zero_width_space": "char(8203)",
    "bom": "char(65279)",
    "spaces": "'   '",
    "empty": "''",
}


class Db:
    def __init__(self, con: sqlite3.Connection) -> None:
        self.con = con
        self._n = 0

    def run(self, sql, *args):
        return self.con.execute(sql, args)

    def scalar(self, sql, *args):
        return self.con.execute(sql, args).fetchone()[0]

    def ok(self, sql, *args):
        """Statement succeeds (in a savepoint that is kept)."""
        return self.con.execute(sql, args)

    def bad(self, sql, *args, token=None, tokens=None):
        """Statement is rejected with IntegrityError; state is unchanged."""
        self.con.execute("SAVEPOINT chk")
        try:
            with pytest.raises(sqlite3.IntegrityError) as ei:
                self.con.execute(sql, args)
        finally:
            self.con.execute("ROLLBACK TO chk")
            self.con.execute("RELEASE chk")
        msg = str(ei.value)
        if token:
            assert token in msg, msg
        if tokens:
            assert any(t in msg for t in tokens), msg
        return msg

    def probe(self, sql, *args):
        """Run in a SAVEPOINT and always undo; return None if accepted, else the error."""
        self.con.execute("SAVEPOINT probe")
        try:
            self.con.execute(sql, args)
            return None
        except sqlite3.IntegrityError as exc:
            return str(exc)
        finally:
            self.con.execute("ROLLBACK TO probe")
            self.con.execute("RELEASE probe")

    # factories
    def coffee(self) -> int:
        self._n += 1
        return self.run(
            "INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), ?,0,0,?,?)",
            f"C{self._n}", NOW, NOW,
        ).lastrowid  # fmt: skip

    def bag(self, weight=250_000, coffee_id=None, **over) -> int:
        row = {
            "coffee_id": coffee_id or self.coffee_id,
            "purchased_weight_mg": weight,
            "created_at": NOW,
            "updated_at": NOW,
            **over,
        }
        cols = ",".join(row)
        qs = ",".join("?" * len(row))
        return self.run(f"INSERT INTO coffee_bag (workspace_id, public_id, {cols}) VALUES (1, substr(lower(hex(randomblob(18))),1,36), {qs})", *row.values()).lastrowid

    def ev(self, bag, typ, delta, corr=None, reason=None) -> int:
        return self.run(
            "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,corrects_event_id,reason,"
            "occurred_at,created_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), ?,?,?,?,?,?,?)",
            bag, typ, delta, corr, reason, NOW, NOW,
        ).lastrowid  # fmt: skip

    def stocked(self, weight=250_000, **over) -> int:
        b = self.bag(weight, **over)
        self.ev(b, "purchase", weight)
        return b

    def balance(self, bag) -> int:
        return self.scalar("SELECT coalesce(sum(delta_mg),0) FROM inventory_event WHERE bag_id=?", bag)

    def ins_sql(self, typ, delta_sql, bag, corr="NULL", reason="NULL"):
        return (
            "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,corrects_event_id,reason,"
            f"occurred_at,created_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), {bag},'{typ}',{delta_sql},{corr},{reason},'{NOW}','{NOW}')"
        )


@pytest.fixture
def db(migrated_db):
    url = make_url(get_settings().resolved_database_url)
    con = sqlite3.connect(url.database, isolation_level=None)
    con.execute("PRAGMA foreign_keys=ON")
    d = Db(con)
    d.coffee_id = d.coffee()
    try:
        yield d
    finally:
        con.close()


# --- purchase rules -----------------------------------------------------------


def test_exactly_one_purchase_per_bag(db):
    b = db.bag()
    db.ok(db.ins_sql("purchase", 250_000, b))
    db.bad(db.ins_sql("purchase", 250_000, b), tokens=("inventory_purchase_invalid", "UNIQUE"))
    other = db.bag()
    db.ok(db.ins_sql("purchase", 250_000, other))  # another bag may have its own


def test_purchase_must_equal_bag_weight(db):
    b = db.bag(250_000)
    db.bad(db.ins_sql("purchase", 249_999, b), token="inventory_purchase_invalid")
    db.bad(db.ins_sql("purchase", 250_001, b), token="inventory_purchase_invalid")
    db.ok(db.ins_sql("purchase", 250_000, b))


def test_non_purchase_requires_purchase_first(db):
    b = db.bag()
    db.bad(db.ins_sql("consumption", -1000, b), token="inventory_purchase_missing")
    db.bad(db.ins_sql("adjustment", 1000, b, reason="'x'"), token="inventory_purchase_missing")
    db.ok(db.ins_sql("purchase", 250_000, b))
    db.ok(db.ins_sql("consumption", -1000, b))


def test_event_for_missing_bag(db):
    db.bad(db.ins_sql("purchase", 1000, 9999), token="inventory_bag_missing")
    b = db.bag(1000)
    db.ok(db.ins_sql("purchase", 1000, b))


# --- delta, sign, types -------------------------------------------------------


@pytest.mark.parametrize(
    "typ,delta,good",
    [
        ("consumption", -1000, True),
        ("consumption", 1000, False),
        ("discard", -1000, True),
        ("discard", 1000, False),
        ("adjustment", 1000, True),
        ("adjustment", -1000, True),
    ],
)
def test_sign_per_type(db, typ, delta, good):
    b = db.stocked()
    sql = db.ins_sql(typ, delta, b, reason="'r'")
    if good:
        db.ok(sql)
    else:
        assert "CHECK constraint failed" in db.bad(sql)


def test_sign_purchase_and_cancellation(db):
    b = db.bag()
    db.bad(db.ins_sql("purchase", -250_000, b))
    db.ok(db.ins_sql("purchase", 250_000, b))
    # cancellation with positive delta is rejected (trigger or sign CHECK)
    db.bad(db.ins_sql("cancellation", 250_000, b))
    db.ok(db.ins_sql("cancellation", -250_000, b))


def test_zero_delta_rejected(db):
    b = db.stocked()
    assert "CHECK constraint failed" in db.bad(db.ins_sql("adjustment", 0, b, reason="'r'"))
    db.ok(db.ins_sql("adjustment", 1, b, reason="'r'"))


def test_delta_storage_class(db):
    b = db.stocked()
    assert "CHECK constraint failed" in db.bad(db.ins_sql("consumption", "-1000.5", b))
    db.bad(db.ins_sql("consumption", "'abc'", b))
    db.bad(db.ins_sql("consumption", "NULL", b))
    # Integer affinity coerces these losslessly to integers: accepted and stored as such.
    db.ok(db.ins_sql("consumption", "'-1000'", b))
    db.ok(db.ins_sql("consumption", "-1000.0", b))
    assert db.scalar("SELECT group_concat(typeof(delta_mg)) FROM inventory_event WHERE event_type='consumption'") == "integer,integer"


def test_delta_magnitude_boundary(db):
    b = db.bag(MAX)
    db.ok(db.ins_sql("purchase", MAX, b))  # exactly 50M allowed
    # |delta| > 50M can never be valid
    b2 = db.stocked(1_000)
    db.bad(db.ins_sql("adjustment", MAX + 1, b2, reason="'r'"))
    db.bad(db.ins_sql("consumption", -(MAX + 1), b2))


def test_purchase_weight_cannot_exceed_max(db):
    db.bad(
        "INSERT INTO coffee_bag (workspace_id, public_id, coffee_id,purchased_weight_mg,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), ?,?,?,?)",
        db.coffee_id, MAX + 1, NOW, NOW,
    )  # fmt: skip
    db.bag(MAX)


@pytest.mark.parametrize("typ", ["adjustment", "correction"])
@pytest.mark.parametrize("blank", sorted(BLANKS))
def test_reason_required_and_not_blank(db, typ, blank):
    b = db.stocked()
    c = db.ev(b, "consumption", -10_000)
    corr = c if typ == "correction" else "NULL"
    delta = 1000
    sql = lambda r: db.ins_sql(typ, delta, b, corr=corr, reason=r)  # noqa: E731
    db.bad(sql("NULL"))
    db.bad(sql(BLANKS[blank]))
    db.ok(sql("'because'"))


def test_reason_optional_for_other_types(db):
    b = db.stocked()
    db.ok(db.ins_sql("consumption", -1000, b))
    db.ok(db.ins_sql("discard", -1000, b, reason="'spoiled'"))


def test_corrects_event_id_iff_correction(db):
    b = db.stocked()
    c = db.ev(b, "consumption", -10_000)
    db.bad(db.ins_sql("consumption", -1000, b, corr=c))  # link on non-correction
    db.bad(db.ins_sql("correction", 1000, b, corr="NULL", reason="'x'"))  # correction without link
    db.ok(db.ins_sql("correction", 1000, b, corr=c, reason="'x'"))


# --- balance ------------------------------------------------------------------


def test_negative_balance(db):
    b = db.stocked(10_000)
    db.bad(db.ins_sql("consumption", -10_001, b), token="inventory_negative_balance")
    db.ok(db.ins_sql("consumption", -10_000, b))  # exactly to zero
    assert db.balance(b) == 0


def test_balance_overflow(db):
    b = db.stocked(MAX - 1000)
    db.bad(db.ins_sql("adjustment", 1001, b, reason="'r'"), token="inventory_balance_overflow")
    db.ok(db.ins_sql("adjustment", 1000, b, reason="'r'"))  # exactly 50M
    assert db.balance(b) == MAX


def test_triggers_fire_per_row_under_insert_select(db):
    b = db.stocked(10_000)
    cols = "INSERT INTO inventory_event(workspace_id,public_id,bag_id,event_type,delta_mg,occurred_at,created_at) "
    sql = cols + f"SELECT 1,substr(lower(hex(randomblob(18))),1,36),{b},'consumption',-6000,'{NOW}','{NOW}' FROM (SELECT 1 UNION ALL SELECT 2)"
    db.bad(sql, token="inventory_negative_balance")
    assert db.balance(b) == 10_000  # statement aborted as a whole
    one = sql.replace("(SELECT 1 UNION ALL SELECT 2)", "(SELECT 1)")
    db.ok(one)
    assert db.balance(b) == 4_000
    # two purchases for one bag in one statement
    b2 = db.bag(1000)
    db.bad(
        cols + f"SELECT 1,substr(lower(hex(randomblob(18))),1,36),{b2},'purchase',1000,'{NOW}','{NOW}' FROM (SELECT 1 UNION ALL SELECT 2)"
    )
    assert db.scalar("SELECT count(*) FROM inventory_event WHERE bag_id=?", b2) == 0
    # INSERT..SELECT from another bag's events cannot smuggle a purchase mismatch either
    db.bad(
        cols + f"SELECT 1,substr(lower(hex(randomblob(18))),1,36),{b2},'purchase',delta_mg,'{NOW}','{NOW}' FROM inventory_event WHERE bag_id={b} AND event_type='purchase'",
        token="inventory_purchase_invalid",
    )


# --- corrections --------------------------------------------------------------


def _corr(db, b, target, delta, reason="'r'"):
    return db.ins_sql("correction", delta, b, corr=target, reason=reason)


def test_correction_target_rules(db):
    b = db.stocked()
    c = db.ev(b, "consumption", -18_000)
    other = db.stocked()
    oc = db.ev(other, "consumption", -5_000)
    db.bad(_corr(db, b, oc, 1000), token="inventory_correction_invalid")  # other bag's event
    db.bad(_corr(db, b, 1, 1000), token="inventory_correction_invalid")  # purchase
    db.bad(_corr(db, b, 99_999, 1000))  # nonexistent
    k = db.ev(b, "correction", 1000, corr=c, reason="r")
    db.bad(_corr(db, b, k, 1000), token="inventory_correction_invalid")  # correction of correction
    canc = db.bag(1000)
    db.ev(canc, "purchase", 1000)
    ce = db.ev(canc, "cancellation", -1000)
    db.bad(_corr(db, b, ce, 1000), token="inventory_correction_invalid")  # cancellation
    d = db.ev(b, "discard", -1000)  # discard and adjustment targets are fine
    db.ok(_corr(db, b, d, 500))
    a = db.ev(b, "adjustment", 2000, reason="r")
    db.ok(_corr(db, b, a, -500))


def test_correction_cannot_flip_sign_even_after_prior_corrections(db):
    b = db.stocked()
    c = db.ev(b, "consumption", -18_000)
    db.bad(_corr(db, b, c, 18_001), token="inventory_correction_bounds")  # +1 mg
    db.ev(b, "correction", 10_000, corr=c, reason="r")  # effective -8_000
    db.bad(_corr(db, b, c, 9_000), token="inventory_correction_bounds")  # effective +1_000
    db.ok(_corr(db, b, c, 8_000))  # full reversal to exactly zero allowed
    assert db.balance(b) == 250_000
    # sign-flip on a positive adjustment too
    a = db.ev(b, "adjustment", 2_000, reason="r")
    db.bad(_corr(db, b, a, -2_001), token="inventory_correction_bounds")
    db.ok(_corr(db, b, a, -2_000))


def test_correction_increase_decrease_and_multiple(db):
    b = db.stocked()
    c = db.ev(b, "consumption", -18_000)
    db.ok(_corr(db, b, c, -2_000))  # larger consumption (effective -20_000)
    db.ok(_corr(db, b, c, 5_000))  # smaller (effective -15_000)
    db.ok(_corr(db, b, c, 1_000))  # third correction
    assert db.balance(b) == 250_000 - 14_000


def test_correction_effective_magnitude_bounded(db):
    b = db.bag(20_000_000)
    db.ev(b, "purchase", 20_000_000)
    a = db.ev(b, "adjustment", 30_000_000, reason="r")  # balance 50M
    db.ev(b, "consumption", -40_000_000)  # balance 10M
    db.bad(_corr(db, b, a, 20_000_001), token="inventory_correction_bounds")
    db.ok(_corr(db, b, a, 20_000_000))  # effective exactly 50M
    db.bad(_corr(db, b, a, 1), token="inventory_correction_bounds")


# --- immutability -------------------------------------------------------------

EVENT_COLS = ["id", "bag_id", "event_type", "delta_mg", "corrects_event_id", "reason", "occurred_at", "created_at"]


@pytest.mark.parametrize("col", EVENT_COLS)
def test_events_are_immutable(db, col):
    b = db.stocked()
    e = db.ev(b, "consumption", -1000)
    db.bad(f"UPDATE inventory_event SET {col}={col} WHERE id={e}", token="inventory_event_immutable")
    if col != "id":
        db.bad(f"UPDATE inventory_event SET {col}=NULL WHERE id={e}", token="inventory_event_immutable")


def test_events_cannot_be_deleted_or_rewritten_via_insert_paths(db):
    b = db.stocked()
    e = db.ev(b, "consumption", -1000)
    db.bad("DELETE FROM inventory_event", token="inventory_event_immutable")
    db.bad(f"DELETE FROM inventory_event WHERE id={e}", token="inventory_event_immutable")
    # upsert path: ON CONFLICT DO UPDATE runs the UPDATE trigger
    db.bad(
        "INSERT INTO inventory_event(workspace_id,public_id,id,bag_id,event_type,delta_mg,occurred_at,created_at) "
        f"SELECT 1,substr(lower(hex(randomblob(18))),1,36),{e},{b},'consumption',-2000,'{NOW}','{NOW}' WHERE true "
        "ON CONFLICT(id) DO UPDATE SET delta_mg=excluded.delta_mg",
        token="inventory_event_immutable",
    )
    assert db.scalar("SELECT delta_mg FROM inventory_event WHERE id=?", e) == -1000


def test_insert_or_replace_cannot_rewrite_a_ledger_event(db):
    """REPLACE deletes the conflicting row without firing DELETE triggers unless
    recursive_triggers is on; the INSERT trigger must still keep the ledger sound."""
    b = db.stocked()
    e = db.ev(b, "consumption", -1000)
    err = db.probe(
        "INSERT OR REPLACE INTO inventory_event(id,bag_id,event_type,delta_mg,occurred_at,created_at) "
        f"VALUES ({e},{b},'consumption',-2000,'{NOW}','{NOW}')"
    )
    assert err is not None, "INSERT OR REPLACE silently rewrote a ledger event"


def test_bag_cannot_be_deleted(db):
    b = db.bag()
    db.bad(f"DELETE FROM coffee_bag WHERE id={b}", token="coffee_bag_undeletable")
    db.bad("DELETE FROM coffee_bag", token="coffee_bag_undeletable")


def test_bag_identity_columns_immutable_but_noop_set_allowed(db):
    b = db.stocked()
    c2 = db.coffee()
    db.bad(f"UPDATE coffee_bag SET purchased_weight_mg=1 WHERE id={b}", token="coffee_bag_immutable")
    db.bad(f"UPDATE coffee_bag SET coffee_id={c2} WHERE id={b}", token="coffee_bag_immutable")
    db.ok(f"UPDATE coffee_bag SET purchased_weight_mg=250000, coffee_id={db.coffee_id} WHERE id={b}")
    db.ok(f"UPDATE coffee_bag SET notes='ok' WHERE id={b}")


def test_coffee_delete_blocked_while_bag_exists(db):
    c2 = db.coffee()
    db.ok(f"DELETE FROM coffee WHERE id={c2}")  # no bag: deletable
    db.bag()
    assert "FOREIGN KEY" in db.bad(f"DELETE FROM coffee WHERE id={db.coffee_id}")


# --- finish / reopen ----------------------------------------------------------


def test_finish_requires_zero_stock(db):
    b = db.stocked(10_000)
    db.bad(f"UPDATE coffee_bag SET finished_at='{NOW}' WHERE id={b}", token="coffee_bag_close_requires_zero")
    db.ev(b, "discard", -10_000)
    db.ok(f"UPDATE coffee_bag SET finished_at='{NOW}' WHERE id={b}")


def test_reopen_allowed_and_events_blocked_while_finished(db):
    b = db.stocked(10_000)
    db.ev(b, "discard", -10_000)
    db.ok(f"UPDATE coffee_bag SET finished_at='{NOW}' WHERE id={b}")
    db.bad(db.ins_sql("adjustment", 1000, b, reason="'found'"), token="inventory_bag_closed")
    db.ok(f"UPDATE coffee_bag SET finished_at=NULL WHERE id={b}")
    db.ok(db.ins_sql("adjustment", 1000, b, reason="'found'"))


# --- cancellation -------------------------------------------------------------


def test_cancellation_must_be_second_event_exact_and_unopened(db):
    opened = db.stocked(opened_on="2026-01-01")
    db.bad(db.ins_sql("cancellation", -250_000, opened), token="inventory_cancellation_invalid")
    used = db.stocked()
    db.ev(used, "consumption", -1000)
    db.bad(db.ins_sql("cancellation", -249_000, used), token="inventory_cancellation_invalid")
    b = db.stocked()
    db.bad(db.ins_sql("cancellation", -249_999, b), token="inventory_cancellation_invalid")
    db.bad(db.ins_sql("cancellation", -250_001, b), token="inventory_cancellation_invalid")
    db.ok(db.ins_sql("cancellation", -250_000, b))
    assert db.balance(b) == 0


def test_cancelled_at_requires_cancellation_event(db):
    b = db.stocked(10_000)
    db.ev(b, "discard", -10_000)  # zero stock but not a cancellation
    db.bad(f"UPDATE coffee_bag SET cancelled_at='{NOW}' WHERE id={b}", token="coffee_bag_cancel_requires_event")
    empty = db.bag()
    db.bad(f"UPDATE coffee_bag SET cancelled_at='{NOW}' WHERE id={empty}", token="coffee_bag_cancel_requires_event")
    full = db.stocked()
    db.bad(f"UPDATE coffee_bag SET cancelled_at='{NOW}' WHERE id={full}", token="coffee_bag_close_requires_zero")
    ok = db.stocked()
    db.ev(ok, "cancellation", -250_000)
    db.ok(f"UPDATE coffee_bag SET cancelled_at='{NOW}' WHERE id={ok}")


def test_cancellation_event_alone_blocks_more_events_and_finishing(db):
    b = db.stocked()
    db.ev(b, "cancellation", -250_000)
    db.bad(db.ins_sql("adjustment", 1000, b, reason="'x'"), token="inventory_bag_cancelled")
    db.bad(f"UPDATE coffee_bag SET finished_at='{NOW}' WHERE id={b}", token="coffee_bag_finish_cancelled")


def _cancelled(db):
    b = db.stocked()
    db.ev(b, "cancellation", -250_000)
    db.ok(f"UPDATE coffee_bag SET cancelled_at='{NOW}' WHERE id={b}")
    return b


def test_cancelled_bag_is_frozen(db):
    b = _cancelled(db)
    db.bad(db.ins_sql("adjustment", 1000, b, reason="'x'"), token="inventory_bag_closed")
    db.bad(f"UPDATE coffee_bag SET cancelled_at=NULL WHERE id={b}")
    db.bad(f"UPDATE coffee_bag SET finished_at='{NOW}' WHERE id={b}")
    assert db.balance(b) == 0


@pytest.mark.parametrize(
    "assignment",
    [
        "updated_at='2027-01-01 00:00:00'",
        "notes='changed'",
        "opened_on='2026-01-02'",
        "rest_days=7",
        "price_minor=100, currency='USD'",
        "roast_date='2025-12-01'",
        "purchased_on='2025-12-30'",
    ],
)
def test_cancelled_bag_is_read_only(db, assignment):
    b = _cancelled(db)
    db.bad(f"UPDATE coffee_bag SET {assignment} WHERE id={b}", token="coffee_bag_cancelled_readonly")
    # same update on a live bag is fine
    live = db.stocked()
    db.ok(f"UPDATE coffee_bag SET {assignment} WHERE id={live}")


def test_finished_and_cancelled_check(db):
    assert "CHECK constraint failed" in db.bad(
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,finished_at,cancelled_at,created_at,updated_at) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},1000,'{NOW}','{NOW}','{NOW}','{NOW}')"
    )
    db.bag(1000, finished_at=NOW)
    db.bag(1000, cancelled_at=NOW)
    b = db.bag(1000)
    db.bad(f"UPDATE coffee_bag SET finished_at='{NOW}', cancelled_at='{NOW}' WHERE id={b}")


# --- bag column CHECKs --------------------------------------------------------

DATE_CASES = [
    ("2026-02-30", False),
    ("2026-13-01", False),
    ("2026-2-3", False),
    ("garbage", False),
    ("2026-02-03T00:00:00", False),
    ("2027-02-29", False),
    ("2028-02-29", True),
    ("2026-02-28", True),
]


@pytest.mark.parametrize("col", ["purchased_on", "roast_date", "opened_on"])
@pytest.mark.parametrize("value,good", DATE_CASES)
def test_bag_dates(db, col, value, good):
    sql = (
        "INSERT INTO coffee_bag (workspace_id, public_id, coffee_id,purchased_weight_mg,created_at,updated_at,"
        f"{col}) VALUES (1, substr(lower(hex(randomblob(18))),1,36), {db.coffee_id},1000,'{NOW}','{NOW}',?)"
    )
    if good:
        db.ok(sql, value)
    else:
        assert "CHECK constraint failed" in db.bad(sql, value)


def test_bag_date_storage_class_and_order(db):
    db.bad(
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,created_at,updated_at,roast_date) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},1000,'{NOW}','{NOW}',20260203)"
    )
    db.bag(1000, roast_date="2026-03-01", opened_on="2026-03-01")  # equal is fine
    db.bag(1000, roast_date="2026-03-01", opened_on="2026-03-02")
    assert "CHECK constraint failed" in db.bad(
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,created_at,updated_at,roast_date,opened_on) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},1000,'{NOW}','{NOW}','2026-03-01','2026-02-28')"
    )


@pytest.mark.parametrize(
    "price,currency,good",
    [
        (None, None, True),
        (100, "USD", True),
        (0, "JPY", True),
        (10**13, "USD", True),
        (10**13 + 1, "USD", False),
        (-1, "USD", False),
        (100, None, False),
        (None, "USD", False),
        (100, "usd", False),
        (100, "USDX", False),
        (100, "US", False),
        (100, "U1D", False),
        (1.5, "USD", False),
        ("abc", "USD", False),
    ],
)
def test_bag_price_currency(db, price, currency, good):
    sql = (
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,created_at,updated_at,price_minor,currency) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},1000,'{NOW}','{NOW}',?,?)"
    )
    if good:
        db.ok(sql, price, currency)
    else:
        assert "CHECK constraint failed" in db.bad(sql, price, currency)


@pytest.mark.parametrize(
    "weight,good",
    [(1, True), (MAX, True), (0, False), (-5, False), (MAX + 1, False), (1000.5, False), ("abc", False), ("1000", True)],
)
def test_bag_weight_range_and_type(db, weight, good):
    sql = (
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,created_at,updated_at) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},?,'{NOW}','{NOW}')"
    )
    if good:
        db.ok(sql, weight)
    else:
        assert "CHECK constraint failed" in db.bad(sql, weight)


@pytest.mark.parametrize("days,good", [(0, True), (365, True), (-1, False), (366, False), (1.5, False)])
def test_bag_rest_days(db, days, good):
    sql = (
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,created_at,updated_at,rest_days) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},1000,'{NOW}','{NOW}',?)"
    )
    if good:
        db.ok(sql, days)
    else:
        db.bad(sql, days)


@pytest.mark.parametrize("blank", sorted(BLANKS))
def test_bag_notes_not_blank(db, blank):
    sql = (
        "INSERT INTO coffee_bag(workspace_id,public_id,coffee_id,purchased_weight_mg,created_at,updated_at,notes) "
        f"VALUES (1,substr(lower(hex(randomblob(18))),1,36),{db.coffee_id},1000,'{NOW}','{NOW}',{{}})"
    )
    db.bad(sql.format(BLANKS[blank]))
    db.ok(sql.format("'fruity'"))


# --- idempotency_key ----------------------------------------------------------

HASH = "a" * 64


def _idem(key="key-12345678", op="op", h=HASH, status=201, body="'{}'"):
    return (
        "INSERT INTO idempotency_key(workspace_id,key,operation,request_hash,status_code,response_json,created_at) "
        f"VALUES (1,?,?,?,?,{body},'{NOW}')",
        (key, op, h, status),
    )


@pytest.mark.parametrize(
    "kwargs,good",
    [
        ({"key": "a" * 8}, True),
        ({"key": "a" * 64}, True),
        ({"key": "aB_-9" + "x" * 5}, True),
        ({"key": "a" * 7}, False),
        ({"key": "a" * 65}, False),
        ({"key": "bad key!!!"}, False),
        ({"key": "ключ-12345"}, False),
        ({"key": "abc\n12345"}, False),
        ({"status": 200}, True),
        ({"status": 299}, True),
        ({"status": 100}, False),
        ({"status": 199}, False),
        ({"status": 300}, False),
        ({"h": "b" * 64}, True),
        ({"h": "a" * 63}, False),
        ({"h": "a" * 65}, False),
    ],
)
def test_idempotency_checks(db, kwargs, good):
    sql, args = _idem(**kwargs)
    if good:
        db.ok(sql, *args)
    else:
        assert "CHECK constraint failed" in db.bad(sql, *args)


def test_idempotency_key_is_primary_key(db):
    sql, args = _idem()
    db.ok(sql, *args)
    assert "UNIQUE" in db.bad(sql, *args)


def test_insert_or_replace_cannot_rewrite_a_bag_even_without_foreign_keys(migrated_db):
    """With FK enforcement ON a bag REPLACE already fails (RESTRICT from its events). A raw
    connection with foreign keys OFF must not be able to rewrite the bag either: the
    BEFORE INSERT guard rejects an existing id."""
    path = migrated_db.url.database
    con = sqlite3.connect(path)
    try:
        assert con.execute("PRAGMA foreign_keys").fetchone()[0] == 0  # raw connection default
        con.execute(
            "INSERT INTO coffee (workspace_id, public_id, name,is_blend,is_favorite,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 'c',0,0,?,?)",
            (NOW, NOW),
        )
        con.execute(
            "INSERT INTO coffee_bag (workspace_id, public_id, coffee_id,purchased_weight_mg,created_at,updated_at) VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,250000,?,?)",
            (NOW, NOW),
        )
        con.execute(
            "INSERT INTO inventory_event (workspace_id, public_id, bag_id,event_type,delta_mg,occurred_at,created_at) "
            "VALUES (1, substr(lower(hex(randomblob(18))),1,36), 1,'purchase',250000,?,?)",
            (NOW, NOW),
        )
        con.commit()
        with pytest.raises(sqlite3.IntegrityError, match="coffee_bag_immutable"):
            con.execute(
                "INSERT OR REPLACE INTO coffee_bag(workspace_id,public_id,id,coffee_id,purchased_weight_mg,created_at,updated_at) "
                "VALUES (1,substr(lower(hex(randomblob(18))),1,36),1,1,1,?,?)",
                (NOW, NOW),
            )
        assert con.execute("SELECT purchased_weight_mg FROM coffee_bag WHERE id=1").fetchone()[0] == 250000
    finally:
        con.close()

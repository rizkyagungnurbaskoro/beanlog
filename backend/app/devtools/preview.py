"""Opt-in demonstration data for an ISOLATED preview environment.

    BEANLOG_DATA_DIR=/abs/preview-dir python -m app.devtools.preview init   # create marker in an empty dir
    BEANLOG_DATA_DIR=/abs/preview-dir python -m app.devtools.preview seed   # after `alembic upgrade head`
    BEANLOG_DATA_DIR=/abs/preview-dir python -m app.devtools.preview reset  # delete preview DB + photos only

Safety rules (all enforced before anything is written):
- BEANLOG_DATA_DIR must be set explicitly, must not be the default data directory,
  and must contain the marker file created by `init` (only in an empty directory).
- The database must live inside that directory (BEANLOG_DATABASE_URL, if set, too).
- `seed` writes only into a migrated, empty database; a database already holding the
  demo data is left untouched (no duplicates); any other content aborts.
- `reset` deletes only the database file(s) and the photos/ folder inside the marked directory.
Nothing here runs at application startup.

Records are created through the real HTTP API (in-process), so validation, triggers,
idempotency and photo storage behave exactly as in normal use. Calendar dates are relative
to "today" in BEANLOG_TIMEZONE, so the same structure (resting / ready / low) appears
whenever it is seeded. All roasters, farms and producers are fictional; photos are
synthetic artwork, captioned as such.
"""

import argparse
import itertools
import os
import secrets
import shutil
import sqlite3
import sys
from datetime import timedelta
from pathlib import Path
from typing import Any, Optional

from app.core.config import DEFAULT_DATA_DIR, get_settings

MARKER = ".beanlog-preview"
DEMO_TAG = "BeanLog demo data"
G = 1000  # mg per gram


class PreviewError(RuntimeError):
    pass


# --- target checks ----------------------------------------------------------------


def _target() -> tuple[Path, Any]:
    """(data dir, SQLite database path) or, on PostgreSQL, (data dir, database name): the
    name must be a disposable ``beanlog_preview_*`` database (app.devtools.pgdev)."""
    settings = get_settings()
    if settings.data_dir is None:
        raise PreviewError("Set BEANLOG_DATA_DIR to an absolute preview directory (never the default data dir).")
    data_dir = settings.resolved_data_dir.resolve()
    if data_dir == DEFAULT_DATA_DIR.resolve():
        raise PreviewError("Refusing to use the default data directory for demo data.")
    if settings.database_backend == "postgresql":
        from sqlalchemy.engine import make_url

        name = make_url(settings.resolved_database_url).database or ""
        if not name.startswith("beanlog_preview_"):
            raise PreviewError("A PostgreSQL preview database must be named beanlog_preview_* (scripts/preview.sh).")
        return data_dir, name
    db_path = Path(settings.resolved_database_url.removeprefix("sqlite:///")).resolve()
    if db_path.parent != data_dir:
        raise PreviewError("The preview database must live directly inside BEANLOG_DATA_DIR.")
    return data_dir, db_path


def _require_marker(data_dir: Path) -> None:
    if not (data_dir / MARKER).is_file():
        raise PreviewError(f"{data_dir} is not a BeanLog preview directory (missing {MARKER}); run `init` first.")


def init() -> str:
    data_dir, _ = _target()
    if (data_dir / MARKER).is_file():
        return f"Preview directory already initialised: {data_dir}"
    if any(data_dir.iterdir()):
        raise PreviewError(f"{data_dir} is not empty; use a new, empty directory for the preview.")
    (data_dir / MARKER).write_text("BeanLog isolated preview environment. Demo data only.\n")
    return f"Initialised preview directory {data_dir}"


def reset() -> str:
    data_dir, db_path = _target()
    _require_marker(data_dir)
    (data_dir / MARKER).write_text("BeanLog isolated preview environment. Demo data only.\n")
    removed = []
    for suffix in ("", "-journal", "-wal", "-shm") if isinstance(db_path, Path) else ():
        path = db_path.with_name(db_path.name + suffix)
        if path.exists():
            path.unlink()
            removed.append(path.name)  # PostgreSQL: scripts/preview.sh drops the database
    credentials = data_dir / CREDENTIALS
    if credentials.exists():
        credentials.unlink()
        removed.append(CREDENTIALS)
    photos = data_dir / "photos"
    if photos.is_dir():
        shutil.rmtree(photos)
        removed.append("photos/")
    return f"Removed {', '.join(removed) or 'nothing'} from {data_dir}"


def _pg_db_state() -> str:
    from sqlalchemy import create_engine, func, select
    from sqlalchemy.pool import NullPool

    from app.library.models import Coffee, Roaster

    from app.ops import pg_schema
    from app.ops.schema import expected_head

    url = get_settings().resolved_admin_database_url  # maintenance role: sees every workspace
    if url is None:
        raise PreviewError("Set BEANLOG_ADMIN_DATABASE_URL for a PostgreSQL preview (scripts/preview.sh).")
    engine = create_engine(url, poolclass=NullPool)
    try:
        with engine.connect() as conn:
            if pg_schema.read_revision(conn) != expected_head():
                raise PreviewError("The preview database is not migrated to head (python -m app.devtools.pgdev create).")
            # Core expressions on a maintenance-role engine (BYPASSRLS): every workspace counts.
            total, demo = conn.execute(select(func.count(), func.count().filter(Roaster.notes.like(f"%{DEMO_TAG}%")))
                                       .select_from(Roaster)).one()
            coffees = conn.execute(select(func.count()).select_from(Coffee)).scalar_one()
    finally:
        engine.dispose()
    return _classify(total, demo, coffees)


def _classify(total: int, demo: int, coffees: int) -> str:
    if total == 0 and coffees == 0:
        return "empty"
    if total > 0 and demo == total:
        return "seeded"  # complete only if the marker says so; see seed()
    raise PreviewError("The preview database contains non-demo records; refusing to add demo data.")


def _db_state(db_path: Any) -> str:
    if not isinstance(db_path, Path):
        return _pg_db_state()
    if not db_path.exists():
        raise PreviewError("The preview database does not exist; run `alembic upgrade head` first.")
    con = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        tables = {n for (n,) in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        if "coffee_photo" not in tables:
            raise PreviewError("The preview database is not migrated to head; run `alembic upgrade head`.")
        roasters = con.execute("SELECT count(*), sum(notes LIKE ?) FROM roaster", (f"%{DEMO_TAG}%",)).fetchone()
        coffees = con.execute("SELECT count(*) FROM coffee").fetchone()[0]
    finally:
        con.close()
    return _classify(roasters[0], roasters[1] or 0, coffees)


# --- data -----------------------------------------------------------------------------

ROASTERS = [
    dict(key="harbor", name="Harbor Lane Roasters", city="Penang", country="Malaysia", website="https://example.com/harbor-lane", is_favorite=True),
    dict(key="kettle", name="Kettle Theory", city="Singapore", country="Singapore", website="https://example.com/kettle-theory"),
    dict(key="north", name="Northfield Coffee Works", city="Copenhagen", country="Denmark", is_favorite=True),
    dict(key="lantern", name="Lantern Street", city="Bandung", country="Indonesia"),
    dict(key="morrow", name="Morrow Hill Roastery", city="Kyoto", country="Japan"),
    dict(key="sabana", name="Sabana Roasting House", city="Bogotá", country="Colombia"),
    dict(key="field", name="Fieldnote Coffee", city="Melbourne", country="Australia"),
]

ART = [  # pouch, label, ink
    ((47, 74, 64), (238, 232, 218), (30, 34, 30)),
    ((176, 92, 60), (246, 240, 228), (52, 30, 22)),
    ((32, 42, 58), (230, 226, 214), (20, 24, 34)),
    ((198, 178, 140), (250, 247, 240), (60, 50, 36)),
    ((120, 40, 44), (240, 232, 222), (40, 18, 20)),
    ((90, 108, 84), (244, 240, 230), (28, 34, 26)),
]

COFFEES: list[dict[str, Any]] = [
    dict(key="guji", roaster="harbor", name="Guji Hambela Washed", country="Ethiopia", region="Guji", farm="Hambela washing station (fictional lot)",
         variety="Heirloom", process="Washed", altitude_min_m=1950, altitude_max_m=2200, harvest_year=2025, roast_level="Light",
         tasting_notes=["jasmine", "bergamot", "white peach", "honey"], default_rest_days=10, is_favorite=True, enjoyment_rating=9, repurchase="yes",
         roaster_description="A bright, tea-like washed coffee from the southern highlands. We roast it light to keep the florals intact.",
         personal_notes="Best at 1:16 with a slow pour. Floral when it cools.", photo=0),
    dict(key="nyeri", roaster="north", name="Nyeri Karindundu AA", country="Kenya", region="Nyeri", cooperative="Karindundu Farmers (fictional)",
         variety="SL28, SL34", process="Washed", altitude_min_m=1700, altitude_max_m=1850, harvest_year=2025, roast_level="Light",
         tasting_notes=["blackcurrant", "grapefruit", "cane sugar"], default_rest_days=14, enjoyment_rating=8, repurchase="maybe",
         roaster_description="Juicy and structured, with the savoury-sweet acidity typical of central Kenya.", photo=1),
    dict(key="huila", roaster="sabana", name="Huila Pink Bourbon", country="Colombia", region="Huila", farm="Finca El Mirador (fictional)",
         producer="Familia Ortega (fictional)", variety="Pink Bourbon", process="Washed", altitude_min_m=1750, harvest_year=2025,
         roast_level="Light-medium", tasting_notes=["red apple", "panela", "rose"], default_rest_days=7, is_favorite=True, enjoyment_rating=9,
         repurchase="yes", photo=2),
    dict(key="gesha", roaster="kettle", name="Boquete Gesha Natural", country="Panama", region="Boquete", farm="Finca Alta Niebla (fictional)",
         variety="Gesha", process="Natural", process_detail="Slow-dried on raised beds", altitude_min_m=1600, altitude_max_m=1800, harvest_year=2025,
         roast_level="Light", tasting_notes=["mandarin", "lychee", "jasmine", "cacao nib"], default_rest_days=21, enjoyment_rating=10, repurchase="maybe",
         personal_notes="Saved for weekends. Needs the full three weeks.", photo=3),
    dict(key="aceh", roaster="lantern", name="Aceh Gayo Wet-hulled", country="Indonesia", region="Aceh, Gayo Highlands", variety="Ateng, Tim Tim",
         process="Wet-hulled", altitude_min_m=1400, altitude_max_m=1600, roast_level="Medium", tasting_notes=["cedar", "dark chocolate", "tamarind"],
         default_rest_days=7, enjoyment_rating=7, repurchase="maybe"),
    dict(key="rwanda", roaster="north", name="Nyamasheke Red Bourbon", country="Rwanda", region="Nyamasheke", farm="Lake Kivu station (fictional)",
         variety="Red Bourbon", process="Washed", altitude_min_m=1800, harvest_year=2025, roast_level="Light",
         tasting_notes=["red grape", "black tea", "orange zest"], default_rest_days=12, photo=4),
    dict(key="tarrazu", roaster="field", name="Tarrazú Yellow Honey", country="Costa Rica", region="Tarrazú", producer="Micro-mill La Cumbre (fictional)",
         variety="Catuaí, Caturra", process="Honey", process_detail="Yellow honey", altitude_min_m=1650, roast_level="Medium-light",
         tasting_notes=["apricot", "brown sugar", "almond"], default_rest_days=10, enjoyment_rating=7),
    dict(key="cerrado", roaster="harbor", name="Cerrado Mineiro Natural", country="Brazil", region="Cerrado Mineiro", variety="Yellow Catuaí",
         process="Natural", altitude_min_m=1100, altitude_max_m=1200, roast_level="Medium", tasting_notes=["milk chocolate", "hazelnut", "dried cherry"],
         default_rest_days=5, enjoyment_rating=6, repurchase="no", personal_notes="Fine as an everyday espresso, a little flat as filter."),
    dict(key="huehue", roaster="morrow", name="Huehuetenango Washed", country="Guatemala", region="Huehuetenango", variety="Bourbon, Caturra",
         process="Washed", altitude_min_m=1700, altitude_max_m=1900, harvest_year=2024, roast_level="Light-medium",
         tasting_notes=["toffee", "green apple", "cocoa"], default_rest_days=10, enjoyment_rating=8, photo=5),
    dict(key="kayanza", roaster="morrow", name="Kayanza Natural", country="Burundi", region="Kayanza", variety="Red Bourbon", process="Natural",
         tasting_notes=["strawberry", "hibiscus"], default_rest_days=14),
    dict(key="house", roaster="kettle", name="House Espresso Blend", is_blend=True, blend_description="Brazil natural and Colombia washed, ratio not published.",
         roast_level="Medium", tasting_notes=["chocolate", "caramel", "orange"], default_rest_days=7, enjoyment_rating=7, repurchase="yes"),
    # incomplete provenance: the bag only gave a name
    dict(key="mystery", roaster="lantern", name="Single Origin Of The Month", personal_notes="The bag had no origin details. Ask the café next time."),
    # wishlist only, never bought
    dict(key="yemen", roaster="field", name="Haraz Natural", country="Yemen", region="Haraz", process="Natural",
         tasting_notes=["dried fig", "cardamom", "dark honey"], is_wishlisted=True,
         wishlist_note="Seen at the Melbourne café. Limited release in spring."),
    dict(key="sidama", roaster=None, name="Sidama Bensa Anaerobic", country="Ethiopia", region="Sidama", process="Anaerobic natural",
         is_wishlisted=True, wishlist_note="A friend recommended it; roaster unknown."),
]


CREDENTIALS = "preview-account.txt"
PREVIEW_EMAIL = "preview@beanlog.test"


def _preview_account(data_dir: Path) -> tuple[str, str]:
    """The synthetic preview account (Phase 7A). Created once with a random password,
    written only to a 0600 file inside the marked preview directory. Data from a preview
    seeded before accounts existed sits in the migration's unclaimed legacy workspace;
    the preview account claims it, exactly like an owner would with the admin CLI."""
    from sqlalchemy import select

    from app.db.session import get_admin_session_factory
    from app.identity import service
    from app.identity.models import Workspace

    path = data_dir / CREDENTIALS
    if path.is_file():
        fields = dict(line.split(": ", 1) for line in path.read_text().splitlines() if ": " in line)
        return fields["email"], fields["password"]
    password = os.environ.get("BEANLOG_PREVIEW_PASSWORD") or secrets.token_urlsafe(18)
    db = get_admin_session_factory()()
    try:
        legacy = db.scalar(select(Workspace.id).where(Workspace.legacy_unclaimed.is_(True)))
        db.rollback()
        if legacy is not None:
            service.claim_legacy(db, PREVIEW_EMAIL, password, "Preview")
        else:
            service.create_account(db, PREVIEW_EMAIL, password, "Preview")
    finally:
        db.close()
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as fh:
        fh.write(f"Synthetic preview account (demo data only).\nemail: {PREVIEW_EMAIL}\npassword: {password}\n")
    return PREVIEW_EMAIL, password


class _Api:
    def __init__(self, data_dir: Path) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        self.client = TestClient(app, headers={"X-BeanLog-CSRF": "1"})
        email, password = _preview_account(data_dir)
        self._check(self.client.post("/api/v1/auth/login", json={"email": email, "password": password}), "sign-in")
        self._keys = itertools.count(1)
        self.key_prefix = "preview-seed"

    def _check(self, r: Any, what: str) -> Any:
        if r.status_code >= 300:
            raise PreviewError(f"{what} failed: HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    def post(self, path: str, body: Optional[dict] = None, keyed: bool = False) -> Any:
        headers = {"Idempotency-Key": f"{self.key_prefix}-{next(self._keys):06d}"} if keyed else {}
        return self._check(self.client.post(f"/api/v1{path}", json=body or {}, headers=headers), path)

    def get(self, path: str, **params: Any) -> Any:
        return self._check(self.client.get(f"/api/v1{path}", params=params), path)

    def put(self, path: str, body: dict) -> Any:
        return self._check(self.client.put(f"/api/v1{path}", json=body), path)

    def upload(self, coffee_id: int, data: bytes, filename: str, caption: str) -> Any:
        r = self.client.post(
            f"/api/v1/coffees/{coffee_id}/photos",
            content=data,
            headers={"Content-Type": "image/png"},
            params={"kind": "package", "filename": filename, "caption": caption},
        )
        return self._check(r, "photo upload")


def seed() -> str:
    from app.core.clock import local_today

    data_dir, db_path = _target()
    _require_marker(data_dir)
    if _db_state(db_path) == "seeded":
        marker = (data_dir / MARKER).read_text()
        if "seed-complete" not in marker:
            raise PreviewError("A previous seed did not finish; run `reset` and seed again.")
        added = []
        api = _Api(data_dir)
        if "brewing-seed-complete" not in marker:
            # A preview seeded before the Brewing Lab existed: add only the brewing demo.
            added.append(_seed_brewing(api, data_dir))
        if "sensory-seed-complete" not in marker:
            # A preview seeded before the Sensory Journal existed: add only the sensory demo.
            added.append(_seed_sensory(api, data_dir))
        if not added:
            return "Preview data already present; nothing was added (use `reset` to start over)."
        return " ".join(added)
    api = _Api(data_dir)
    today = local_today()

    def ago(days: int) -> str:
        return (today - timedelta(days=days)).isoformat()

    roasters: dict[str, int] = {}
    for spec in ROASTERS:
        body = {k: v for k, v in spec.items() if k != "key"}
        body["notes"] = f"Fictional roaster. {DEMO_TAG}."
        roasters[spec["key"]] = api.post("/roasters", body)["id"]

    coffees: dict[str, int] = {}
    for spec in COFFEES:
        body = {k: v for k, v in spec.items() if k not in ("key", "roaster", "photo")}
        body["roaster_id"] = roasters[spec["roaster"]] if spec["roaster"] else None
        note = body.get("personal_notes")
        body["personal_notes"] = f"{note}\n\n({DEMO_TAG}.)" if note else f"({DEMO_TAG}.)"
        cid = api.post("/coffees", body)["id"]
        coffees[spec["key"]] = cid
        if "photo" in spec:
            bag, label, ink = ART[spec["photo"]]
            api.upload(cid, _art(spec["photo"], bag, label, ink), f"demo-artwork-{spec['key']}.png",
                       "Synthetic demo artwork, not a photograph")  # fmt: skip

    def bag(key: str, grams: int, roast: Optional[int], bought: Optional[int], currency: str, price: str, **extra: Any) -> int:
        body: dict[str, Any] = {"purchased_weight_mg": grams * G, "currency": currency, "price": price, **extra}
        if roast is not None:
            body["roast_date"] = ago(roast)
        if bought is not None:
            body["purchased_on"] = ago(bought)
        return api.post(f"/coffees/{coffees[key]}/bags", body, keyed=True)["bag"]["id"]

    def use(bag_id: int, *grams: float, reason: Optional[str] = None) -> list[int]:
        return [api.post(f"/bags/{bag_id}/consumption", {"weight_mg": int(g * G), "reason": reason}, keyed=True)["events"][0]["id"] for g in grams]

    def open_(bag_id: int, days: int) -> None:
        api.post(f"/bags/{bag_id}/open", {"opened_on": ago(days)})

    # ready and in daily use; one correction of a mistyped dose
    b = bag("guji", 250, 20, 17, "MYR", "68.00")
    open_(b, 9)
    ids = use(b, 15, 15, 16, 15, 18, 15, reason="V60")
    api.post(f"/bags/{b}/events/{ids[4]}/correction", {"delta_mg": 3 * G, "reason": "Logged 18 g, actually 15 g"}, keyed=True)
    # low stock (about 12 %)
    b = bag("huila", 200, 26, 22, "USD", "21.50")
    open_(b, 15)
    use(b, 16, 16, 16, 16, 16, 16, 16, 16, 16, 16, 15.5)
    # still resting, sealed
    bag("gesha", 100, 4, 2, "SGD", "48.00")
    bag("nyeri", 250, 6, 4, "EUR", "19.90")
    # resting with a bag-specific preference
    bag("rwanda", 250, 3, 1, "EUR", "17.50", rest_days=10)
    # opened before resting finished: allowed, never blocked
    b = bag("tarrazu", 340, 7, 6, "AUD", "26.00")
    open_(b, 1)
    use(b, 18, reason="Couldn't wait")
    # ready, opened, a discard and a recount adjustment
    b = bag("aceh", 500, 30, 25, "IDR", "185000.00")
    open_(b, 20)
    use(b, 18, 18, 18, 18, 18, 18, 18, 18)
    api.post(f"/bags/{b}/discard", {"weight_mg": 12 * G, "reason": "Spilled while grinding"}, keyed=True)
    api.post(f"/bags/{b}/adjustment", {"delta_mg": -6 * G, "reason": "Weighed bag: 6 g less than recorded"}, keyed=True)
    # espresso blend: 1 kg, consumption with no recorded opening date
    b = bag("house", 1000, 12, 10, "SGD", "52.00")
    use(b, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 36, 36, reason="Espresso")
    # finished bags (history)
    b = bag("cerrado", 250, 60, 55, "MYR", "45.00")
    open_(b, 50)
    use(b, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 18, 16)  # exactly 250 g: finish without disposition
    api.post(f"/bags/{b}/finish", {}, keyed=True)
    b = bag("huehue", 200, 45, 40, "JPY", "2400")
    open_(b, 38)
    use(b, 15, 15, 15, 15, 15, 15, 15, 15, 15, 15)
    api.post(f"/bags/{b}/finish", {"disposition": "consumed", "reason": "Last two cups"}, keyed=True)
    b = bag("guji", 250, 70, 66, "MYR", "66.00")
    open_(b, 60)
    api.post(f"/bags/{b}/finish", {"disposition": "consumed"}, keyed=True)
    # cancelled purchase (registered twice by mistake)
    b = bag("kayanza", 250, 8, 5, "USD", "18.00")
    api.post(f"/bags/{b}/cancel", {"reason": "Registered twice by mistake"}, keyed=True)
    bag("kayanza", 250, 8, 5, "USD", "18.00", notes="Gift from a friend")
    # no roast date: freshness unknown
    bag("mystery", 200, None, 3, "IDR", "120000.00")

    # one archived coffee with history
    api.post(f"/coffees/{coffees['cerrado']}/archive")
    with (data_dir / MARKER).open("a") as marker:
        marker.write("seed-complete\n")
    _seed_brewing(api, data_dir)
    _seed_sensory(api, data_dir)
    return f"Seeded {len(ROASTERS)} roasters, {len(COFFEES)} coffees, the brewing demo and the sensory demo into {db_path}. Sign in with the synthetic account in {data_dir / CREDENTIALS}."


def _seed_brewing(api: "_Api", data_dir: Path) -> str:
    """Brewing Lab demo, entirely through the API: equipment, a recipe with two versions,
    a general recipe, an experiment with one variation, completed and reviewed brews
    (each deducting from a real bag through the ledger), a draft, and a preferred recipe.
    Deterministic apart from timestamps relative to today."""
    from app.core.clock import utcnow

    api.key_prefix = "preview-seed-brewing"  # never collides with keys the base seed used
    if api.get("/equipment", status="all"):
        raise PreviewError("Brewing data already exists in this preview; run `reset` to start over.")
    by_name = {c["name"]: c["id"] for c in api.get("/coffees", limit=200, status="all")["items"]}
    guji, aceh = by_name["Guji Hambela Washed"], by_name["Aceh Gayo Wet-hulled"]

    def active_bag(coffee_id: int) -> int:
        bags = api.get("/bags", coffee_id=coffee_id, status="active")["items"]
        return max(bags, key=lambda b: b["remaining_weight_mg"])["id"]

    def at(days: int, hour: int) -> str:
        t = (utcnow() - timedelta(days=days)).replace(hour=hour, minute=10, second=0, microsecond=0)
        return t.isoformat().replace("+00:00", "Z")

    eq = {}
    for key, body in {
        "v60": {"category": "brewer", "name": "Glass V60 02", "brand": "Hario", "model": "VDG-02"},
        "aeropress": {"category": "brewer", "name": "AeroPress", "brand": "AeroPress"},
        "c40": {"category": "grinder", "name": "Hand grinder", "brand": "Comandante", "model": "C40",
                "setting_convention": "Clicks from fully closed", "calibration_notes": "Zeroed when new."},
        "paper": {"category": "filter", "name": "V60 02 paper", "brand": "Hario"},
        "kettle": {"category": "kettle", "name": "Gooseneck kettle"},
    }.items():
        body["notes"] = f"{DEMO_TAG}."
        eq[key] = api.post("/equipment", body)["id"]

    steps = [
        {"kind": "bloom", "start_s": 0, "water_target_mg": 45 * G, "instruction": "Wet all the grounds, swirl"},
        {"kind": "pour", "start_s": 45, "water_target_mg": 150 * G, "instruction": "Slow spiral"},
        {"kind": "pour", "start_s": 75, "water_target_mg": 250 * G, "instruction": "Centre pour"},
        {"kind": "drawdown", "start_s": 120, "water_target_mg": None, "instruction": "Gentle swirl, let it drain"},
    ]
    daily = api.post("/recipes", {
        "name": "Daily V60", "method": "pour_over", "coffee_id": guji, "description": f"Everyday pour-over. {DEMO_TAG}.",
        "dose_mg": 15 * G, "water_mg": 250 * G, "water_temp_c": 93, "grind_setting": "24 clicks", "target_time_s": 180,
        "brewer_id": eq["v60"], "grinder_id": eq["c40"], "filter_id": eq["paper"], "steps": steps,
    })
    v1 = daily["current_version"]["id"]
    daily = api.post(f"/recipes/{daily['id']}/versions", {
        "dose_mg": 15 * G, "water_mg": 250 * G, "water_temp_c": 94, "grind_setting": "23 clicks", "target_time_s": 180,
        "brewer_id": eq["v60"], "grinder_id": eq["c40"], "filter_id": eq["paper"], "steps": steps,
        "change_note": "One click finer, one degree hotter",
    })
    v2 = daily["current_version"]["id"]
    general = api.post("/recipes", {
        "name": "AeroPress everyday", "method": "immersion", "coffee_id": None, "description": f"Works for most coffees. {DEMO_TAG}.",
        "dose_mg": 14 * G, "water_mg": 220 * G, "water_temp_c": 90, "grind_setting": "18 clicks", "target_time_s": 120,
        "brewer_id": eq["aeropress"], "grinder_id": eq["c40"],
    })
    api.put(f"/coffees/{guji}/preferred-recipe", {"recipe_id": daily["id"], "recipe_version_id": None})

    exp = api.post("/experiments", {
        "coffee_id": guji, "title": "Sweeter Guji", "objective": "sweetness",
        "hypothesis": "A finer grind extracts more sugars without turning bitter.", "baseline_version_id": v2,
    })
    variant = api.post(f"/experiments/{exp['id']}/variants", {
        "label": "Finer by 2", "hypothesis": "Two clicks finer than the baseline.", "changes": {"grind_setting": "21 clicks"},
    })["experiment"]["arms"][-1]["version"]["id"]

    def brew(bag_id: int, version: int, dose_g: float, when: str, review: Optional[dict] = None, experiment: Optional[int] = None,
             objective: Optional[str] = None, **actual: Any) -> int:
        draft = api.post("/brews", {"bag_id": bag_id, "recipe_version_id": version, "experiment_id": experiment,
                                    "objective": objective}, keyed=True)
        api.post(f"/brews/{draft['id']}/complete", {"dose_mg": int(dose_g * G), "brewed_at": when, **actual}, keyed=True)
        if review:
            api.put(f"/brews/{draft['id']}/review", review)
        return draft["id"]

    gb = active_bag(guji)
    first = brew(gb, v1, 15, at(8, 1), water_mg=250 * G, water_temp_c=93, grind_setting="24 clicks", brew_time_s=175,
                 observations="Even bed.", review={"sweetness": 2, "acidity": 4, "body": 2, "clarity": 3, "bitterness": 1,
                                                    "enjoyment": 6, "observed_notes": ["lemon", "black tea"], "would_repeat": True,
                                                    "next_time": "Try a click finer"})
    brew(gb, v2, 15, at(6, 1), water_mg=250 * G, water_temp_c=94, grind_setting="23 clicks", brew_time_s=190,
         review={"sweetness": 3, "acidity": 3, "body": 3, "clarity": 4, "bitterness": 1, "enjoyment": 8,
                 "observed_notes": ["peach", "jasmine"], "would_repeat": True, "compared_to_session_id": first})
    brew(gb, v2, 15, at(4, 1), experiment=exp["id"], objective="sweetness", water_mg=250 * G, water_temp_c=94,
         grind_setting="23 clicks", brew_time_s=185,
         review={"sweetness": 3, "acidity": 3, "enjoyment": 7, "objective_met": "partly", "observed_notes": ["peach"]})
    brew(gb, variant, 15.2, at(2, 1), experiment=exp["id"], objective="sweetness", water_mg=250 * G, water_temp_c=94,
         grind_setting="21 clicks", brew_time_s=215, observations="Slower drawdown.",
         review={"sweetness": 4, "acidity": 3, "bitterness": 2, "enjoyment": 8, "objective_met": "yes",
                 "observed_notes": ["peach", "honey"], "next_time": "Keep 21; watch bitterness"})
    brew(active_bag(aceh), general["current_version"]["id"], 14, at(3, 23), water_mg=220 * G, water_temp_c=90, brew_time_s=125,
         review={"body": 4, "bitterness": 2, "sweetness": 2, "enjoyment": 7, "observed_notes": ["cedar", "dark chocolate"]})
    api.post("/brews", {"bag_id": gb, "recipe_version_id": v2}, keyed=True)  # an unfinished draft: nothing deducted
    with (data_dir / MARKER).open("a") as marker:
        marker.write("brewing-seed-complete\n")
    return "Added the Brewing Lab demo: 5 equipment items, 2 recipes, 1 experiment, 5 brews and 1 draft."


def _seed_sensory(api: "_Api", data_dir: Path) -> str:
    """Sensory Journal demo through the API: independent tastings (one unidentified), two
    visits with synthetic scene artwork, a completed open cupping and a blind cupping still
    in preparation. Brew reviews from the brewing demo appear in the journal by themselves,
    so nothing is duplicated here. Tastings never touch inventory."""
    from app.core.clock import utcnow
    from app.devtools.synthetic_art import scene_artwork

    api.key_prefix = "preview-seed-sensory"  # a namespace of its own
    if api.get("/journal", origin="tasting", include_archived=True)["total"] or api.get("/visits", status="all")["total"]:
        raise PreviewError("Sensory data already exists in this preview; run `reset` to start over.")
    by_name = {c["name"]: c["id"] for c in api.get("/coffees", limit=200, status="all")["items"]}
    roaster = {r["name"]: r["id"] for r in api.get("/roasters", limit=200, status="all")["items"]}

    def day(days: int) -> str:
        return (utcnow() - timedelta(days=days)).date().isoformat()

    def at(days: int, hour: int) -> str:
        t = (utcnow() - timedelta(days=days)).replace(hour=hour, minute=0, second=0, microsecond=0)
        return t.isoformat().replace("+00:00", "Z")

    harbor = api.post("/visits", {
        "venue_name": "Harbor Lane tasting bar", "kind": "roastery", "roaster_id": roaster["Harbor Lane Roasters"],
        "visited_on": day(12), "city": "Penang", "country": "Malaysia", "website": "https://example.com/harbor-lane",
        "notes": f"Fictional roastery bar. Three filters on the menu; bought a bag of the Guji. {DEMO_TAG}.",
        "enjoyment": 9, "would_return": True, "is_favorite": True,
    })
    market = api.post("/visits", {
        "venue_name": "Night Market Coffee Stall", "kind": "festival", "visited_on": day(20), "city": "Kuala Lumpur",
        "country": "Malaysia", "notes": f"Fictional pop-up at a weekend market. {DEMO_TAG}.", "enjoyment": 6, "would_return": None,
    })
    for visit, seed, wall, counter, ink, caption in (
        (harbor, 1, (214, 205, 190), (120, 92, 70), (52, 44, 38), "Synthetic demo artwork — the bar"),
        (harbor, 2, (196, 208, 200), (90, 104, 96), (40, 48, 44), "Synthetic demo artwork — retail shelf"),
        (market, 3, (60, 58, 72), (150, 110, 80), (230, 200, 120), "Synthetic demo artwork — the stall"),
    ):
        r = api.client.post(f"/api/v1/visits/{visit['id']}/photos", content=scene_artwork(seed, wall, counter, ink),
                            headers={"Content-Type": "image/png"}, params={"caption": caption, "filename": f"visit-{seed}.png"})
        api._check(r, "visit photo upload")

    tasting = lambda body: api.post("/tastings", {**body, "notes": (body.get("notes", "") + f" {DEMO_TAG}.").strip()})  # noqa: E731
    tasting({"tasted_on": day(12), "context": "roastery", "visit_id": harbor["id"], "coffee_id": by_name["Guji Hambela Washed"],
             "method": "V60", "aroma": 4, "sweetness": 4, "acidity": 4, "body": 2, "clarity": 5, "aftertaste": 4, "balance": 5,
             "enjoyment": 9, "observed_notes": ["jasmine", "peach", "bergamot"], "would_buy": True, "purchased": True,
             "stages": [{"label": "hot", "observed_notes": ["black tea"]}, {"label": "cool", "temperature_c": 40, "observed_notes": ["peach", "honey"]}],
             "notes": "Brighter than at home."})
    tasting({"tasted_on": day(12), "context": "roastery", "visit_id": harbor["id"], "coffee_id": by_name["Cerrado Mineiro Natural"],
             "method": "Espresso", "sweetness": 3, "acidity": 1, "body": 4, "bitterness": 2, "enjoyment": 6,
             "observed_notes": ["cocoa", "hazelnut"], "would_buy": False})
    tasting({"tasted_on": day(20), "context": "event", "visit_id": market["id"], "coffee_label": "Washed Kenyan on the stall menu",
             "roaster_label": "unknown", "method": "Batch brew", "acidity": 5, "sweetness": 3, "enjoyment": 8,
             "observed_notes": ["blackcurrant", "tomato"], "notes": "Could not find out which farm."})
    tasting({"tasted_on": day(9), "context": "cafe", "coffee_id": by_name["Boquete Gesha Natural"], "method": "Pour-over",
             "aroma": 5, "sweetness": 4, "acidity": 3, "body": 2, "clarity": 4, "astringency": 0, "enjoyment": 10,
             "observed_notes": ["jasmine", "mango", "bergamot"], "would_repeat": True})
    tasting({"tasted_on": day(5), "context": "home", "coffee_id": by_name["Aceh Gayo Wet-hulled"], "method": "Moka pot",
             "body": 5, "bitterness": 3, "enjoyment": 5, "observed_notes": ["cedar", "tobacco"], "notes": "A friend's bag."})
    tasting({"tasted_on": day(1), "context": "other", "coffee_label": "Hotel breakfast filter", "enjoyment": 3,
             "notes": "Recorded quickly; no details."})

    open_cup = api.post("/cupping", {
        "title": "Three East Africans", "held_at": at(7, 3), "location": "Home table", "purpose": "Which washed coffee is sweetest?",
        "dose_mg": 11 * G, "water_mg": 200 * G, "water_temp_c": 93, "grind_setting": "Medium-coarse", "notes": DEMO_TAG,
    })
    samples = {}
    for name in ("Nyeri Karindundu AA", "Nyamasheke Red Bourbon", "Guji Hambela Washed"):
        samples[name] = api.post(f"/cupping/{open_cup['id']}/samples", {"coffee_id": by_name[name]})["samples"][-1]["id"]
    for name, body in {
        "Nyeri Karindundu AA": {"acidity": 5, "sweetness": 3, "body": 3, "aftertaste": 4, "balance": 3, "enjoyment": 7,
                                "observed_notes": ["blackcurrant", "grapefruit"],
                                "stages": [{"label": "hot", "observed_notes": ["tomato"]}, {"label": "warm", "observed_notes": ["blackcurrant"]}]},
        "Nyamasheke Red Bourbon": {"acidity": 3, "sweetness": 4, "body": 3, "aftertaste": 3, "balance": 4, "enjoyment": 8,
                                   "observed_notes": ["red apple", "caramel"], "would_buy": True},
        "Guji Hambela Washed": {"acidity": 4, "sweetness": 4, "clarity": 5, "aftertaste": 4, "balance": 5, "enjoyment": 9,
                                "observed_notes": ["jasmine", "peach"]},
    }.items():
        api.client.patch(f"/api/v1/tastings/{samples[name]}", json=body)
    api.post(f"/cupping/{open_cup['id']}/complete", {"preferred_sample_id": samples["Guji Hambela Washed"],
                                                       "conclusion": "The Guji was the sweetest and cleanest; the Rwanda is worth buying."})

    blind = api.post("/cupping", {"title": "Blind naturals", "held_at": at(0, 2), "blind": True, "location": "Harbor Lane tasting bar",
                                  "visit_id": harbor["id"], "purpose": "Can I tell the naturals apart?", "notes": DEMO_TAG})
    first = api.post(f"/cupping/{blind['id']}/samples", {"coffee_id": by_name["Kayanza Natural"]})["samples"][-1]["id"]
    api.post(f"/cupping/{blind['id']}/samples", {"coffee_id": by_name["Haraz Natural"]})
    api.client.patch(f"/api/v1/tastings/{first}", json={"sweetness": 4, "body": 4, "enjoyment": 7, "observed_notes": ["strawberry", "winey"]})

    with (data_dir / MARKER).open("a") as marker:
        marker.write("sensory-seed-complete\n")
    return "Added the Sensory demo: 6 tastings, 2 visits with 3 synthetic photos, 2 cupping sessions (5 samples)."


def _art(index: int, bag: tuple[int, int, int], label: tuple[int, int, int], ink: tuple[int, int, int]) -> bytes:
    from app.devtools.synthetic_art import package_artwork

    return package_artwork(index, bag, label, ink)


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description="BeanLog isolated preview data")
    parser.add_argument("command", choices=("init", "seed", "reset"))
    args = parser.parse_args(argv)
    try:
        print({"init": init, "seed": seed, "reset": reset}[args.command]())
    except PreviewError as exc:
        print(f"preview: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())

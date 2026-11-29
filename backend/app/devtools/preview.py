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


def _target() -> tuple[Path, Path]:
    settings = get_settings()
    if settings.data_dir is None:
        raise PreviewError("Set BEANLOG_DATA_DIR to an absolute preview directory (never the default data dir).")
    data_dir = settings.resolved_data_dir.resolve()
    if data_dir == DEFAULT_DATA_DIR.resolve():
        raise PreviewError("Refusing to use the default data directory for demo data.")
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
    for suffix in ("", "-journal", "-wal", "-shm"):
        path = db_path.with_name(db_path.name + suffix)
        if path.exists():
            path.unlink()
            removed.append(path.name)
    photos = data_dir / "photos"
    if photos.is_dir():
        shutil.rmtree(photos)
        removed.append("photos/")
    return f"Removed {', '.join(removed) or 'nothing'} from {data_dir}"


def _db_state(db_path: Path) -> str:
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
    total, demo = roasters[0], roasters[1] or 0
    if total == 0 and coffees == 0:
        return "empty"
    if total > 0 and demo == total:
        return "seeded"  # complete only if the marker says so; see seed()
    raise PreviewError("The preview database contains non-demo records; refusing to add demo data.")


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


class _Api:
    def __init__(self) -> None:
        from fastapi.testclient import TestClient

        from app.main import app

        self.client = TestClient(app)
        self._keys = itertools.count(1)

    def _check(self, r: Any, what: str) -> Any:
        if r.status_code >= 300:
            raise PreviewError(f"{what} failed: HTTP {r.status_code} {r.text[:300]}")
        return r.json() if r.content else None

    def post(self, path: str, body: Optional[dict] = None, keyed: bool = False) -> Any:
        headers = {"Idempotency-Key": f"preview-seed-{next(self._keys):06d}"} if keyed else {}
        return self._check(self.client.post(f"/api/v1{path}", json=body or {}, headers=headers), path)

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
        if "seed-complete" not in (data_dir / MARKER).read_text():
            raise PreviewError("A previous seed did not finish; run `reset` and seed again.")
        return "Preview data already present; nothing was added (use `reset` to start over)."
    api = _Api()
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
    return f"Seeded {len(ROASTERS)} roasters and {len(COFFEES)} coffees into {db_path}"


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

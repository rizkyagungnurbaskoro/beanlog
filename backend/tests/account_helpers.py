"""A fully populated synthetic account for account-deletion, export and isolation tests."""

from dataclasses import dataclass, field

from tests.helpers import make_coffee, make_roaster
from tests.inv_helpers import mk_bag, post
from tests.sync_helpers import brew_payload, one, register_coffee, submit, op, uid
from tests.test_brewing import complete, mk_draft, mk_equipment, mk_recipe
from tests.test_photos import png, upload

S = "/api/v1/brews"


@dataclass
class Populated:
    tag: str
    roaster: dict
    coffee: dict
    bag: dict
    brew_id: int
    photo: dict | None
    equipment: dict
    recipe: dict
    sync_coffee: str
    sync_op_id: str
    ids: dict = field(default_factory=dict)

    @property
    def marker(self) -> str:
        return f"Marker-{self.tag}"


def populate(api, tag: str, seed: int = 1, photo: bool = True) -> Populated:
    """Roaster, coffee, 250 g bag, equipment, recipe, a completed and reviewed brew (rating), a
    photo, a tasting, a sync coffee with its own brew and a favourite operation. ``tag`` makes every
    name unique so leaks are searchable in raw JSON. ``photo=False`` leaves the photo out, for a
    database at an older revision whose photo table lacks today's columns."""
    roaster = make_roaster(api, f"Marker-{tag} Roasters")
    coffee = make_coffee(api, f"Marker-{tag} Coffee", roaster_id=roaster["id"])
    bag = mk_bag(api, coffee["id"], 250_000)["bag"]
    equipment = mk_equipment(api, "brewer", f"Marker-{tag} Brewer")
    recipe = mk_recipe(api, coffee["id"], name=f"Marker-{tag} Recipe")
    draft = post(api, S, {"bag_id": bag["id"], "method": "pour_over"}).json()
    assert complete(api, draft["id"], dose=20_000).status_code == 200
    assert api.put(f"{S}/{draft['id']}/review", json={"enjoyment": 8, "next_time": f"Marker-{tag} note"}).status_code == 200
    shot = upload(api, coffee["id"], png(3, 2, seed=seed), kind="label", filename=f"{tag}.png").json() if photo else None
    assert api.post("/api/v1/tastings", json={"context": "home", "coffee_id": coffee["id"], "enjoyment": 7,
                                              "notes": f"Marker-{tag} tasting"}).status_code == 201
    sync_coffee, sync_bag = register_coffee(api, name=f"Marker-{tag} Sync Coffee")
    one(api, "complete_brew", brew_payload(sync_coffee, sync_bag))
    shared = op("set_recipe_favorite", {"template_id": "hoffmann", "favorite": True})
    submit(api, shared)
    return Populated(tag, roaster, coffee, bag, draft["id"], shot, equipment, recipe, sync_coffee, shared["op_id"])

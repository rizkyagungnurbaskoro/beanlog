"""review_brew with ``base``: notes are never silently overwritten (Phase 7D owner decision).

Synthetic data only. Two devices of one account edit the same brew's quick review.
"""

from tests.auth_helpers import authed_client
from tests.sync_helpers import S, brew_payload, drain, latest, one, register_coffee


def _review(api, etype: str, brew: str) -> dict:
    changes, _, _ = drain(api)
    data = latest(changes)[(etype, brew)]["data"]
    if etype == "brew":
        return data["review"]
    return {"enjoyment": data["enjoyment"], "observed_notes": data["tags"], "notes": data["note"]}


def test_concurrent_note_edit_is_a_conflict_with_the_current_value_and_nothing_changes(migrated_db):
    with authed_client() as api:
        coffee, bag = register_coffee(api)
        brew = one(api, "complete_brew", brew_payload(coffee, bag, review={"notes": "phone: sweet"}))["entity"]["id"]
        # Another device (or the desktop through the same contract) rewrites the note first.
        assert one(api, "review_brew", {"brew_id": brew, "review": {"notes": "desk: sour"},
                                         "base": {"notes": "phone: sweet"}})["outcome"] == "applied"
        # The phone's queued edit still names the value it last had.
        r = one(api, "review_brew", {"brew_id": brew, "review": {"notes": "phone: sweet, long finish"},
                                      "base": {"notes": "phone: sweet"}})
        assert r["outcome"] == "conflict"
        c = r["conflict"]
        assert c["type"] == "stale_revision" and c["fields"] == ["notes"]
        assert c["current"] == {"notes": "desk: sour"} and c["base"] == {"notes": "phone: sweet"}
        assert _review(api, "brew", brew)["notes"] == "desk: sour"  # nothing applied
        # The user decides: re-apply with the current value as base.
        r = one(api, "review_brew", {"brew_id": brew, "review": {"notes": "phone: sweet, long finish"},
                                      "base": {"notes": "desk: sour"}})
        assert r["outcome"] == "applied"
        assert _review(api, "brew", brew)["notes"] == "phone: sweet, long finish"


def test_other_fields_and_own_queued_edits_merge(migrated_db):
    with authed_client() as api:
        coffee, bag = register_coffee(api)
        brew = one(api, "complete_brew", brew_payload(coffee, bag, review={"notes": "a", "observed_notes": ["peach"]}))["entity"]["id"]
        # A concurrent tag change does not block a note edit (different field).
        assert one(api, "review_brew", {"brew_id": brew, "review": {"observed_notes": ["plum"]},
                                         "base": {"observed_notes": ["peach"]}})["outcome"] == "applied"
        assert one(api, "review_brew", {"brew_id": brew, "review": {"notes": "b"}, "base": {"notes": "a"}})["outcome"] == "applied"
        # Own queued edits chain: the next edit's base is the previous edit's value.
        assert one(api, "review_brew", {"brew_id": brew, "review": {"notes": "c"}, "base": {"notes": "b"}})["outcome"] == "applied"
        # Same value already there (a replayed edit from a lost response): not a conflict.
        assert one(api, "review_brew", {"brew_id": brew, "review": {"notes": "c"}, "base": {"notes": "b"}})["outcome"] == "applied"
        review = _review(api, "brew", brew)
        assert review["notes"] == "c" and review["observed_notes"] == ["plum"]


def test_observation_reviews_use_the_same_compare_and_set(migrated_db):
    with authed_client() as api:
        coffee, bag = register_coffee(api, weight=10_000)
        r = one(api, "complete_brew", brew_payload(coffee, bag, dose=18_000, review={"notes": "offline"}))
        assert r["outcome"] == "recorded_with_conflict"
        obs = r["entity"]["id"]
        assert one(api, "review_brew", {"brew_id": obs, "review": {"notes": "edited elsewhere"},
                                         "base": {"notes": "offline"}})["outcome"] == "applied"
        r = one(api, "review_brew", {"brew_id": obs, "review": {"notes": "mine"}, "base": {"notes": "offline"}})
        assert r["outcome"] == "conflict" and r["conflict"]["current"] == {"notes": "edited elsewhere"}
        assert _review(api, "brew_observation", obs)["notes"] == "edited elsewhere"


def test_base_must_cover_every_sent_field_and_baseless_edits_still_work(migrated_db):
    with authed_client() as api:
        coffee, bag = register_coffee(api)
        brew = one(api, "complete_brew", brew_payload(coffee, bag))["entity"]["id"]
        r = one(api, "review_brew", {"brew_id": brew, "review": {"notes": "x", "enjoyment": 7}, "base": {"notes": None}})
        assert r["outcome"] == "rejected" and r["error"]["code"] == "validation_failed"
        # 7C clients without base keep their documented behaviour (fields written as sent).
        assert one(api, "review_brew", {"brew_id": brew, "review": {"notes": "x"}})["outcome"] == "applied"
        assert api.get(f"{S}/meta").json()["contract_version"] == 1

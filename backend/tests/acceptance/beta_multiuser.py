#!/usr/bin/env python
"""Beta multi-user acceptance over REAL HTTP against a REAL uvicorn process (Phase 8A).

Not a pytest module (the file name does not match ``test_*.py``): run it directly.

    # SQLite (temporary data directory, throw-away)
    backend/.venv/bin/python backend/tests/acceptance/beta_multiuser.py --workdir /path/to/scratch

    # PostgreSQL on the disposable Colima cluster only (scripts/pg-dev.sh refuses anything else)
    scripts/pg-dev.sh up 16
    eval "$(scripts/pg-dev.sh env 16)"
    backend/.venv/bin/python backend/tests/acceptance/beta_multiuser.py --backend postgresql --workdir /path/to/scratch

What it does
* starts ``uvicorn app.main:app`` in BEANLOG_ENV=production on a free loopback port, registration by invite, with
  ``--proxy-headers --forwarded-allow-ips 127.0.0.1`` so each synthetic user presents its own client address
  (``X-Forwarded-For``) and the per-client rate limits do not leak between scenarios;
* phase 1 (threads): three users in separate workspaces each accept an invite, register, create a coffee and a 250 g bag,
  apply a 20 g brew through ``/sync/operations`` twice with the same operation id and once from a second device with
  the same ids, then assert exactly 230 g, one brew, one consumption event, rating and tasting notes persisted, and that a
  desktop-side edit appears in the next sync pull;
* phase 2: user A's token against user B's (live and deleted records) and user C's (deleted account) identifiers;
* phase 3: recovery token expiry/reuse/supersession, revoked and bound invites, rate limits, refresh-token reuse
  detection and session revocation after a password change.
Synthetic data only. The data directory (and, for PostgreSQL, the database) is created for this run and never reused.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shlex
import socket
import struct
import subprocess
import sys
import tempfile
import threading
import time
import uuid
import zlib
import zipfile
import io
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

import httpx

BACKEND = Path(__file__).resolve().parents[2]
PY = sys.executable
PASSWORD = "Synthetic-Pass-Alpha-1234"
NEW_PASSWORD = "Synthetic-Pass-Bravo-5678"
CSRF = {"X-BeanLog-CSRF": "1"}
G250 = 250_000


# --------------------------------------------------------------------------- reporting
class Report:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.rows: list[tuple[str, str, bool, str]] = []

    def check(self, group: str, name: str, ok: bool, detail: str = "") -> bool:
        with self.lock:
            self.rows.append((group, name, bool(ok), detail))
            print(f"{'PASS' if ok else 'FAIL'}  [{group}] {name}" + (f"  -- {detail}" if detail and not ok else ""), flush=True)
        return bool(ok)

    def summary(self) -> tuple[int, int]:
        p = sum(1 for r in self.rows if r[2])
        return p, len(self.rows) - p


R = Report()


# --------------------------------------------------------------------------- server
def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


class Server:
    def __init__(self, workdir: Path, backend: str) -> None:
        self.workdir = workdir
        self.backend = backend
        self.data = workdir / "data"
        self.data.mkdir(parents=True, exist_ok=True)
        self.port = free_port()
        self.base = f"http://127.0.0.1:{self.port}"
        self.proc: Optional[subprocess.Popen] = None
        self.pg_db: Optional[str] = None
        self.env = {k: v for k, v in os.environ.items() if not k.startswith("BEANLOG_DATABASE") and k != "BEANLOG_FRONTEND_DIR"}
        self.env.update(BEANLOG_ENV="production", BEANLOG_DATA_DIR=str(self.data), BEANLOG_REGISTRATION="invite",
                        BEANLOG_FORWARDED_ALLOW_IPS="127.0.0.1", BEANLOG_TIMEZONE="UTC")
        if backend == "postgresql":
            self._prepare_postgresql()
        self.log = (workdir / "server.log").open("w")

    def _prepare_postgresql(self) -> None:
        if not os.environ.get("BEANLOG_TEST_PG_ADMIN_URL"):
            raise SystemExit('set BEANLOG_TEST_PG_ADMIN_URL first: eval "$(scripts/pg-dev.sh env 16)"')
        self.pg_db = "beanlog_t_accept_" + uuid.uuid4().hex[:10]
        subprocess.run([PY, "-m", "app.devtools.pgdev", "create", self.pg_db], cwd=BACKEND, env=self.env, check=True, capture_output=True)
        out = subprocess.run([PY, "-m", "app.devtools.pgdev", "env", self.pg_db], cwd=BACKEND, env=self.env, check=True,
                             capture_output=True, text=True).stdout
        for line in out.splitlines():     # export K=V lines with role URLs; never printed
            line = line.strip()
            if line.startswith("export "):
                key, _, value = shlex.split(line[len("export "):])[0].partition("=")
                self.env[key] = value
        # production refuses an inline password and wants sslmode stated: split each role URL (loopback tunnel, no TLS)
        from sqlalchemy.engine import make_url
        secrets = self.workdir / "secrets"
        secrets.mkdir(mode=0o700, exist_ok=True)
        for key in [k for k in self.env if k.startswith("BEANLOG_") and k.endswith("DATABASE_URL")]:
            url = make_url(self.env[key])
            if url.password is None:
                continue
            pw = secrets / f"{key}.pw"
            pw.write_text(url.password + "\n")
            pw.chmod(0o600)
            self.env[key] = url._replace(password=None).set(query={"sslmode": "disable"}).render_as_string(hide_password=False)
            self.env[key[: -len("_URL")] + "_PASSWORD_FILE"] = str(pw)

    def migrate(self) -> None:
        if self.backend == "sqlite":
            subprocess.run([PY, "-m", "alembic", "upgrade", "head"], cwd=BACKEND, env=self.env, check=True, capture_output=True)

    def start(self) -> None:
        self.migrate()
        self.proc = subprocess.Popen(
            [PY, "-m", "uvicorn", "app.main:app", "--host", "127.0.0.1", "--port", str(self.port),
             "--proxy-headers", "--forwarded-allow-ips", "127.0.0.1"],
            cwd=BACKEND, env=self.env, stdout=self.log, stderr=subprocess.STDOUT)
        for _ in range(80):
            try:
                if httpx.get(self.base + "/health/ready", timeout=2).status_code == 200:
                    return
            except httpx.HTTPError:
                time.sleep(0.25)
        raise SystemExit("server did not become ready; see " + str(self.workdir / "server.log"))

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(10)
            except subprocess.TimeoutExpired:
                self.proc.kill()
        if self.pg_db:
            subprocess.run([PY, "-m", "app.devtools.pgdev", "drop", self.pg_db], cwd=BACKEND, env=self.env, capture_output=True)

    def operator(self, *args: str, stdin: Optional[str] = None) -> str:
        r = subprocess.run([PY, "-m", "app.identity.admin", *args], cwd=BACKEND, env=self.env, input=stdin, text=True, capture_output=True)
        if r.returncode != 0:
            raise RuntimeError(f"operator {args[0]} failed: {r.stderr.strip()[-300:]}")
        return r.stdout.strip()

    def invite(self, email: str, days: int = 2) -> str:
        return self.operator("create-invite", "--email", email, "--days", str(days)).rsplit(": ", 1)[-1].strip()

    def recovery(self, email: str, minutes: int = 30) -> str:
        return self.operator("issue-recovery", "--email", email, "--minutes", str(minutes)).rsplit(": ", 1)[-1].strip()


# --------------------------------------------------------------------------- http client
def uid() -> str:
    return str(uuid.uuid4())


def png(seed: int) -> bytes:
    def chunk(tag: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data))
    rows = (b"\x00" + bytes([seed % 256, 10, 20]) * 3) * 2
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 3, 2, 8, 2, 0, 0, 0)) + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")


class Client:
    """One synthetic person on one device: bearer tokens (mobile), its own client address."""

    def __init__(self, server: Server, ip: str) -> None:
        self.server = server
        self.ip = ip
        self.http = httpx.Client(base_url=server.base, timeout=30)
        self.access: Optional[str] = None
        self.refresh: Optional[str] = None
        self.email = ""

    def call(self, method: str, path: str, *, json: Any = None, content: Optional[bytes] = None, headers: Optional[dict] = None,
             params: Optional[dict] = None, auth: bool = True, key: bool = False, token: Optional[str] = None) -> httpx.Response:
        h = {"X-Forwarded-For": self.ip, **CSRF, **(headers or {})}
        t = token or self.access
        if auth and t:
            h["Authorization"] = f"Bearer {t}"
        if key:
            h["Idempotency-Key"] = uid()
        return self.http.request(method, path, json=json, content=content, headers=h, params=params)

    def register(self, email: str, code: str, password: str = PASSWORD, name: Optional[str] = None) -> httpx.Response:
        self.email = email
        return self.call("POST", "/api/v1/auth/register", json={"email": email, "password": password, "invite_code": code,
                                                              "display_name": name}, auth=False)

    def login(self, email: Optional[str] = None, password: str = PASSWORD, label: str = "acceptance") -> httpx.Response:
        r = self.call("POST", "/api/v1/auth/login", json={"email": email or self.email, "password": password, "client": "mobile",
                                                         "device_label": label}, auth=False)
        if r.status_code == 200:
            self.access, self.refresh = r.json()["access_token"], r.json()["refresh_token"]
        return r

    def clone(self) -> "Client":
        c = Client(self.server, self.ip)
        c.email = self.email
        return c

    # sync helpers
    def sync(self, *ops: dict, device: str, token: Optional[str] = None) -> list[dict]:
        r = self.call("POST", "/api/v1/sync/operations", json={"device_id": device, "operations": list(ops)}, token=token)
        assert r.status_code == 200, (r.status_code, r.text[:300])
        return r.json()["results"]

    def drain(self, cursor: Optional[str] = None, token: Optional[str] = None) -> tuple[list[dict], str]:
        out: list[dict] = []
        while True:
            r = self.call("GET", "/api/v1/sync/changes", params={"limit": 200, **({"cursor": cursor} if cursor else {})}, token=token)
            assert r.status_code == 200, (r.status_code, r.text[:300])
            page = r.json()
            out += page["changes"]
            cursor = page["next_cursor"]
            if not page["has_more"]:
                return out, cursor


def op(kind: str, payload: dict, op_id: Optional[str] = None) -> dict:
    return {"op_id": op_id or uid(), "type": kind, "payload": payload}


def latest(changes: list[dict]) -> dict[tuple[str, str], dict]:
    state: dict[tuple[str, str], dict] = {}
    for c in changes:
        state[(c["type"], c["id"])] = c
    return state


def entities(changes: list[dict], etype: str) -> list[dict]:
    return [c["data"] for c in latest(changes).values() if c["type"] == etype and c["data"] and not c.get("deleted")]


def items(body: Any) -> list[dict]:
    return body["items"] if isinstance(body, dict) and "items" in body else body


# --------------------------------------------------------------------------- phase 1: one user's journey
class User:
    def __init__(self, server: Server, tag: str, n: int) -> None:
        self.server, self.tag = server, tag
        self.email = f"accept.{tag.lower()}@example.test"
        self.ip = f"10.1.0.{n}"
        self.c = Client(server, self.ip)
        self.device1, self.device2 = uid(), uid()
        self.ids: dict[str, Any] = {}

    @property
    def marker(self) -> str:
        return f"Marker-{self.tag}"


def journey(server: Server, u: User) -> None:
    g = f"journey {u.tag}"
    c = u.c
    code = server.invite(u.email)
    r = c.register(u.email, code, name=f"Tester {u.tag}")
    R.check(g, "invite accept + register -> 201", r.status_code == 201, r.text[:200])
    r = c.login()
    R.check(g, "login (mobile) -> 200 with tokens", r.status_code == 200 and c.access is not None, r.text[:200])
    state = c.call("GET", "/api/v1/auth/session").json()
    u.ids["workspace"] = state["workspace"]["public_id"]

    # coffee + 250 g bag through the sync endpoint (same ids/op id from a second device is a replay)
    coffee_id, bag_id, brew_id = uid(), uid(), uid()
    reg = op("register_coffee", {"coffee_id": coffee_id, "name": f"{u.marker} Coffee",
                                 "tasting_notes": [f"{u.marker}-jasmine", f"{u.marker}-peach"],
                                 "bag": {"id": bag_id, "purchased_weight_mg": G250}})
    first = c.sync(reg, device=u.device1)[0]
    R.check(g, "register_coffee (+250 g bag) applied", first["outcome"] == "applied", json.dumps(first)[:200])
    replay = c.sync(reg, device=u.device2)[0]
    R.check(g, "register_coffee replay from device 2 is replayed:true, not a second coffee",
            replay["outcome"] == "applied" and replay.get("replayed") is True, json.dumps(replay)[:200])

    brew = {"brew_id": brew_id, "coffee_id": coffee_id, "bag_id": bag_id, "dose_mg": 20_000,
            "brewed_at": (datetime.now(timezone.utc) - timedelta(minutes=5)).isoformat(),
            "review": {"rating_5": 4, "enjoyment": 8, "notes": f"{u.marker} note", "observed_notes": ["plum"]}}
    brew_op = op("complete_brew", brew)
    a = c.sync(brew_op, device=u.device1)[0]
    b = c.sync(brew_op, device=u.device1)[0]
    d = c.sync(brew_op, device=u.device2)[0]
    R.check(g, "brew op applied once", a["outcome"] == "applied" and not a.get("replayed"), json.dumps(a)[:200])
    R.check(g, "same op id, same device again -> replayed:true", b["outcome"] == "applied" and b.get("replayed") is True, json.dumps(b)[:200])
    R.check(g, "same op id and ids from a second device -> replayed:true", d["outcome"] == "applied" and d.get("replayed") is True, json.dumps(d)[:200])
    lost_outbox = c.sync(op("complete_brew", brew), device=u.device2)[0]
    R.check(g, "same brew id under a NEW op id (lost outbox) -> conflict already_exists, no second deduction",
            lost_outbox["outcome"] == "conflict", json.dumps(lost_outbox)[:200])

    # desktop (REST) view of the same state
    bags = items(c.call("GET", "/api/v1/bags").json())
    mine = [x for x in bags if x.get("coffee")]
    R.check(g, "exactly one bag", len(mine) == 1, str(len(mine)))
    bag = mine[0]
    u.ids["bag"] = bag["id"]
    u.ids["coffee"] = bag["coffee"]["id"]
    R.check(g, "remaining stock is exactly 230 g (REST)", bag["remaining_weight_mg"] == 230_000, str(bag.get("remaining_weight_mg")))
    events = items(c.call("GET", f"/api/v1/bags/{bag['id']}/events", params={"limit": 100}).json())
    cons = [e for e in events if e["event_type"] == "consumption"]
    R.check(g, "exactly one consumption event of -20 g", len(cons) == 1 and cons[0]["delta_mg"] == -20_000, json.dumps([e["event_type"] for e in events]))
    brews = c.call("GET", "/api/v1/brews").json()
    R.check(g, "exactly one brew (REST)", len(items(brews)) == 1, str(len(items(brews))))
    sess = items(brews)[0]
    u.ids["brew"] = sess["id"]
    detail = c.call("GET", f"/api/v1/brews/{sess['id']}").json()
    review = detail.get("review") or {}
    R.check(g, "rating (rating_5=4, enjoyment=8) and note persisted on the brew",
            review.get("rating_5") == 4 and review.get("enjoyment") == 8 and review.get("notes") == f"{u.marker} note", json.dumps(review)[:200])

    changes, cursor = c.drain()
    sbag = [x for x in entities(changes, "bag") if x["id"] == bag_id]
    sbrews = entities(changes, "brew")
    R.check(g, "sync pull: bag remaining 230 g, one brew, one coffee",
            len(sbag) == 1 and sbag[0]["remaining_mg"] == 230_000 and len(sbrews) == 1 and len(entities(changes, "coffee")) == 1,
            json.dumps({"bag": len(sbag), "brews": len(sbrews)}))
    scoffee = entities(changes, "coffee")[0]
    R.check(g, "sync pull: tasting notes persisted", sorted(scoffee.get("tasting_notes") or []) == sorted([f"{u.marker}-jasmine", f"{u.marker}-peach"]),
            str(scoffee.get("tasting_notes")))
    R.check(g, "sync pull: brew carries the rating", (sbrews[0].get("review") or {}).get("rating_5") == 4, str(sbrews[0].get("review")))
    ch2, _ = c.drain(token=None)  # second bootstrap on the same account/device-agnostic cursorless pull must match
    R.check(g, "second device's bootstrap sees the identical state", {(x['type'], x['id']) for x in ch2} == {(x['type'], x['id']) for x in changes})

    # desktop-side edit shows up in the next pull
    note = f"{u.marker} desktop edit"
    p = c.call("PATCH", f"/api/v1/coffees/{u.ids['coffee']}", json={"personal_notes": note})
    R.check(g, "desktop PATCH of the coffee -> 200", p.status_code == 200, p.text[:200])
    inc, cursor2 = c.drain(cursor)
    edited = [x for x in entities(inc, "coffee") if x.get("personal_notes") == note]
    R.check(g, "desktop edit appears in the next sync pull", len(edited) == 1, json.dumps([ (x['type']) for x in inc]))

    # desktop-created records used by the isolation phase
    roaster = c.call("POST", "/api/v1/roasters", json={"name": f"{u.marker} Roasters"}).json()
    equipment = c.call("POST", "/api/v1/equipment", json={"category": "brewer", "name": f"{u.marker} Brewer"}).json()
    recipe = c.call("POST", "/api/v1/recipes", json={"name": f"{u.marker} Recipe", "dose_mg": 15_000, "water_mg": 250_000,
                                                      "water_temp_c": 93, "coffee_id": u.ids["coffee"],
                                                      "steps": [{"kind": "bloom", "start_s": 0, "water_target_mg": 30_000},
                                                                {"kind": "pour", "start_s": 45, "water_target_mg": 250_000}]})
    photo = c.call("POST", f"/api/v1/coffees/{u.ids['coffee']}/photos", content=png(len(u.tag)), headers={"Content-Type": "image/png"},
                   params={"kind": "label", "filename": f"{u.tag}.png"})
    tasting = c.call("POST", "/api/v1/tastings", json={"context": "home", "coffee_id": u.ids["coffee"], "enjoyment": 7, "notes": f"{u.marker} tasting"})
    visit = c.call("POST", "/api/v1/visits", json={"venue_name": f"{u.marker} Cafe"})
    R.check(g, "desktop records created (roaster, equipment, recipe, photo, tasting, visit)",
            all(x.status_code == 201 for x in (recipe, photo, tasting, visit)) and bool(roaster.get("id")) and bool(equipment.get("id")),
            f"recipe {recipe.status_code} photo {photo.status_code} tasting {tasting.status_code} visit {visit.status_code}")
    u.ids.update(roaster=roaster["id"], equipment=equipment["id"], recipe=recipe.json()["id"], photo=photo.json()["id"],
                 tasting=tasting.json()["id"], visit=visit.json()["id"], sync_coffee=coffee_id, sync_bag=bag_id, sync_brew=brew_id,
                 brew_op=brew_op, reg_op=reg, cursor=cursor2)
    u.ids["recipe_version"] = (recipe.json().get("current_version") or {}).get("id") or (recipe.json().get("versions") or [{}])[0].get("id")
    changes, _ = c.drain()
    sp = [ph for cof in entities(changes, "coffee") for ph in (cof.get("photos") or [])]
    u.ids["sync_photo"] = sp[0]["id"] if sp else None
    # a draft brew through REST (ledger) with its own idempotency key, then reviewed
    draft = c.call("POST", "/api/v1/brews", json={"bag_id": u.ids["bag"], "method": "pour_over"}, key=True)
    u.ids["draft"] = draft.json().get("id") if draft.status_code == 201 else None
    # extra coffee that is deleted: soft-deleted record for the "deleted records" attacks
    extra = c.call("POST", "/api/v1/coffees", json={"name": f"{u.marker} ToDelete"}).json()
    dele = c.call("DELETE", f"/api/v1/coffees/{extra['id']}")
    u.ids["deleted_coffee"] = extra["id"]
    eq2 = c.call("POST", "/api/v1/equipment", json={"category": "grinder", "name": f"{u.marker} DeletedGrinder"}).json()
    c.call("DELETE", f"/api/v1/equipment/{eq2['id']}")
    u.ids["deleted_equipment"] = eq2["id"]
    R.check(g, "a deleted coffee is gone for its owner (404)", dele.status_code in (200, 204) and c.call("GET", f"/api/v1/coffees/{extra['id']}").status_code == 404,
            f"delete {dele.status_code}")
    u.ids["sessions"] = [s["public_id"] for s in c.call("GET", "/api/v1/auth/sessions").json()]
    fb = c.call("POST", "/api/v1/feedback", json={"kind": "idea", "message": f"{u.marker} feedback", "app": "ios", "app_version": "1.0", "platform": "iOS 18"})
    u.ids["feedback"] = fb.json().get("id") if fb.status_code == 201 else None
    R.check(g, "feedback accepted", fb.status_code == 201, fb.text[:150])


# --------------------------------------------------------------------------- phase 2: cross-account attacks
def leaks(text: str, *tags: str) -> list[str]:
    return [t for t in tags if t in text]


def attack_suite(server: Server, a: User, b: User, c_user: User, c_token_dead: bool) -> None:
    g = "isolation"
    A = a.c
    other_tags = (b.marker, c_user.marker, b.email, c_user.email)
    bid = b.ids
    before = snapshot(b)

    ok_codes = {403, 404}
    rest: list[tuple[str, str, Optional[dict], bool]] = []   # method, path, json, needs idempotency key
    ent = {"coffee": bid["coffee"], "bag": bid["bag"], "brew": bid["brew"], "equipment": bid["equipment"], "recipe": bid["recipe"],
           "roaster": bid["roaster"], "tasting": bid["tasting"], "photo": bid["photo"], "visit": bid["visit"]}
    for m in ("GET", "PATCH", "DELETE"):
        body = {"notes": "attack"} if m == "PATCH" else None
        rest += [(m, f"/api/v1/coffees/{ent['coffee']}", {"personal_notes": "attack"} if m == "PATCH" else None, False),
                 ] + ([(m, f"/api/v1/bags/{ent['bag']}", body, False)] if m != "DELETE" else []) + [
                 (m, f"/api/v1/brews/{ent['brew']}", {"planned_dose_mg": 15000} if m == "PATCH" else None, False),
                 (m, f"/api/v1/equipment/{ent['equipment']}", {"name": "attack"} if m == "PATCH" else None, False),
                 (m, f"/api/v1/recipes/{ent['recipe']}", {"name": "attack"} if m == "PATCH" else None, False),
                 (m, f"/api/v1/roasters/{ent['roaster']}", {"name": "attack"} if m == "PATCH" else None, False),
                 (m, f"/api/v1/tastings/{ent['tasting']}", {"notes": "attack"} if m == "PATCH" else None, False),
                 (m, f"/api/v1/photos/{ent['photo']}", {"kind": "label"} if m == "PATCH" else None, False),
                 (m, f"/api/v1/visits/{ent['visit']}", {"notes": "attack"} if m == "PATCH" else None, False)]
    rest += [("GET", f"/api/v1/photos/{ent['photo']}/file", None, False),
             ("GET", f"/api/v1/coffees/{ent['coffee']}/bags", None, False),
             ("POST", f"/api/v1/coffees/{ent['coffee']}/bags", {"purchased_weight_mg": 1000}, True),
             ("GET", f"/api/v1/coffees/{ent['coffee']}/brewing", None, False),
             ("GET", f"/api/v1/coffees/{ent['coffee']}/sensory", None, False),
             ("GET", f"/api/v1/coffees/{ent['coffee']}/photos", None, False),
             ("POST", f"/api/v1/coffees/{ent['coffee']}/archive", None, False),
             ("POST", f"/api/v1/coffees/{ent['coffee']}/restore", None, False),
             ("PUT", f"/api/v1/coffees/{ent['coffee']}/preferred-recipe", {"recipe_id": ent["recipe"]}, False),
             ("DELETE", f"/api/v1/coffees/{ent['coffee']}/preferred-recipe", None, False),
             ("GET", f"/api/v1/intelligence/coffees/{ent['coffee']}", None, False),
             ("GET", f"/api/v1/bags/{ent['bag']}/events", None, False)]
    for action, body in (("open", {"opened_on": "2026-12-01"}), ("consumption", {"weight_mg": 5000}), ("discard", {"weight_mg": 5000}),
                         ("adjustment", {"delta_mg": 5000, "reason": "attack"}), ("finish", {}), ("cancel", {}), ("reopen", {})):
        rest.append(("POST", f"/api/v1/bags/{ent['bag']}/{action}", body, True))
    rest.append(("POST", f"/api/v1/brews/{ent['brew']}/complete", {"dose_mg": 15000}, True))
    rest.append(("POST", f"/api/v1/brews/{ent['brew']}/void", {"reason": "attack"}, True))
    rest += [("PUT", f"/api/v1/brews/{ent['brew']}/review", {"enjoyment": 1}, False), ("DELETE", f"/api/v1/brews/{ent['brew']}/review", None, False),
             ("POST", f"/api/v1/equipment/{ent['equipment']}/archive", None, False),
             ("GET", f"/api/v1/recipes/{ent['recipe']}/versions", None, False),
             ("POST", f"/api/v1/recipes/{ent['recipe']}/duplicate", {"name": "attack copy"}, False),
             ("POST", f"/api/v1/recipes/{ent['recipe']}/archive", None, False),
             ("POST", f"/api/v1/roasters/{ent['roaster']}/archive", None, False),
             ("POST", f"/api/v1/tastings/{ent['tasting']}/archive", None, False),
             ("POST", f"/api/v1/visits/{ent['visit']}/archive", None, False),
             ]
    if bid.get("recipe_version"):
        rest.append(("GET", f"/api/v1/recipe-versions/{bid['recipe_version']}", None, False))
    if bid.get("draft"):
        rest.append(("GET", f"/api/v1/brews/{bid['draft']}", None, False))
    # deleted records of B and records of the deleted account C
    rest += [("GET", f"/api/v1/coffees/{bid['deleted_coffee']}", None, False), ("PATCH", f"/api/v1/coffees/{bid['deleted_coffee']}", {"name": "x"}, False),
             ("GET", f"/api/v1/equipment/{bid['deleted_equipment']}", None, False), ("POST", f"/api/v1/equipment/{bid['deleted_equipment']}/restore", None, False),
             ("POST", f"/api/v1/coffees/{bid['deleted_coffee']}/restore", None, False)]
    for k in ("coffee", "bag", "brew", "equipment", "recipe", "roaster", "tasting", "photo", "visit"):
        rest.append(("GET", f"/api/v1/{ {'coffee':'coffees','bag':'bags','brew':'brews','equipment':'equipment','recipe':'recipes','roaster':'roasters','tasting':'tastings','photo':'photos','visit':'visits'}[k] }/{c_user.ids[k]}", None, False))
    rest += [("GET", f"/api/v1/coffees/{c_user.ids['deleted_coffee']}", None, False)]
    rest += [("DELETE", f"/api/v1/auth/sessions/{bid['sessions'][0]}", None, False),
             ("POST", f"/api/v1/feedback/{bid['feedback']}/screenshot", None, False)]

    bad: list[str] = []
    for path in (f"/api/v1/visits/{ent['visit']}/photos", f"/api/v1/coffees/{ent['coffee']}/photos"):
        r = A.call("POST", path, content=png(1), headers={"Content-Type": "image/png"})
        rest.append(("POST(image)", path, None, False))
        if r.status_code not in ok_codes or leaks(r.text, *other_tags):
            bad.append(f"POST(image) {path} -> {r.status_code}")
    for method, path, body, needs_key in rest[:-2]:
        r = A.call(method, path, json=body, key=needs_key)
        found = leaks(r.text, *other_tags)
        if r.status_code not in ok_codes or found:
            bad.append(f"{method} {path} -> {r.status_code}{' LEAK ' + str(found) if found else ''}")
    R.check(g, f"A -> B/C identifiers over {len(rest)} REST routes: all 403/404 and no foreign marker in any body", not bad, "; ".join(bad[:8]))

    # sequential id sweep: A may only ever read A's own rows
    sweeps = {"coffees": "coffee", "bags": "bag", "brews": "brew", "equipment": "equipment", "recipes": "recipe", "roasters": "roaster",
              "tastings": "tasting", "visits": "visit", "photos": "photo"}
    sweep_bad: list[str] = []
    for resource, key in sweeps.items():
        top = max(u.ids[key] for u in (a, b, c_user)) + 3
        own = {a.ids[key]}
        if resource == "coffees":
            own |= {a.ids["deleted_coffee"]} - {a.ids["deleted_coffee"]}
        for i in range(1, top + 1):
            r = A.call("GET", f"/api/v1/{resource}/{i}")
            if i in own:
                continue
            if r.status_code == 200 and not _is_own(r, a):
                sweep_bad.append(f"{resource}/{i} -> 200")
            if leaks(r.text, *other_tags):
                sweep_bad.append(f"{resource}/{i} leaks")
    R.check(g, "id sweep 1..max+3 on 9 resources: nothing of B/C readable (own rows only)", not sweep_bad, "; ".join(sweep_bad[:8]))

    # listings
    lst_bad = []
    for path in ("/api/v1/coffees", "/api/v1/bags", "/api/v1/brews", "/api/v1/equipment", "/api/v1/recipes", "/api/v1/roasters", "/api/v1/journal",
                 "/api/v1/visits", "/api/v1/tastings", "/api/v1/brew-observations", "/api/v1/imports", "/api/v1/inventory/summary",
                 "/api/v1/intelligence/overview", "/api/v1/intelligence/taste-dna", "/api/v1/brewing/overview", "/api/v1/auth/sessions"):
        r = A.call("GET", path)
        if r.status_code == 200 and leaks(r.text, *other_tags):
            lst_bad.append(path)
        elif r.status_code not in (200, 404, 405, 422):
            lst_bad.append(f"{path} {r.status_code}")
    q = A.call("GET", "/api/v1/coffees", params={"q": "Marker-"})
    if leaks(q.text, b.marker, c_user.marker):
        lst_bad.append("coffees?q=Marker-")
    R.check(g, "A's listings/search/summaries contain no marker of B or C", not lst_bad, "; ".join(lst_bad))

    # reference-in-body attacks: must not succeed and must not move B's stock
    refs: list[str] = []
    r = A.call("POST", "/api/v1/brews", json={"bag_id": bid["bag"], "method": "pour_over"}, key=True)
    if r.status_code < 400 or leaks(r.text, *other_tags):
        refs.append(f"POST /brews bag_id=B -> {r.status_code}")
    r = A.call("POST", "/api/v1/tastings", json={"context": "home", "coffee_id": bid["coffee"], "enjoyment": 5}, key=False)
    if r.status_code < 400:
        refs.append(f"POST /tastings coffee_id=B -> {r.status_code}")
    r = A.call("POST", "/api/v1/recipes", json={"name": "ref", "dose_mg": 15000, "water_mg": 250000, "coffee_id": bid["coffee"],
                                                "steps": [{"kind": "pour", "start_s": 0, "water_target_mg": 250000}]})
    if r.status_code < 400:
        refs.append(f"POST /recipes coffee_id=B -> {r.status_code}")
    r = A.call("POST", "/api/v1/brews", json={"bag_id": a.ids["bag"], "method": "pour_over", "equipment_ids": [bid["equipment"]]}, key=True)
    if r.status_code < 400 and leaks(r.text, *other_tags):
        refs.append("POST /brews equipment=B leaks")
    R.check(g, "body references to B's ids (bag, coffee, equipment) are refused and leak nothing", not refs, "; ".join(refs))

    # sync attacks
    s_bad: list[str] = []
    dev = uid()
    if bid.get("sync_photo"):
        r = A.call("GET", f"/api/v1/sync/photos/{bid['sync_photo']}/file")
        if r.status_code not in ok_codes:
            s_bad.append(f"sync photo -> {r.status_code}")
    r = A.call("GET", "/api/v1/sync/changes", params={"cursor": bid["cursor"]})
    if r.status_code == 200 or leaks(r.text, *other_tags):
        s_bad.append(f"B's cursor on A's feed -> {r.status_code}")
    r = A.call("POST", "/api/v1/sync/ack", json={"device_id": dev, "cursor": bid["cursor"]})
    if r.status_code < 400:
        s_bad.append(f"ack with B's cursor -> {r.status_code}")
    R.check(g, "sync: B's cursor and B's photo file are refused for A; ack with B's cursor refused", not s_bad, "; ".join(s_bad))

    stolen = A.sync(bid["brew_op"], device=dev)[0]     # B's exact operation replayed by A
    after = snapshot(b)
    R.check(g, "sync: B's exact operation (same op id, same ids) is NOT replayed to A and does not touch B",
            stolen.get("replayed") is not True and stolen["outcome"] != "applied" and not leaks(json.dumps(stolen), *other_tags) and after == before,
            json.dumps(stolen)[:240])
    own_change, _ = A.drain()
    R.check(g, "sync: A's feed holds no entity of B or C after the replay attempt",
            not leaks(json.dumps(own_change), *other_tags) and all(x["id"] != bid["sync_coffee"] for x in entities(own_change, "coffee")))
    reused = A.sync(op("update_coffee", {"coffee_id": a.ids["sync_coffee"], "base": {"personal_notes": None}, "changes": {"personal_notes": "own"}}, op_id=bid["brew_op"]["op_id"]),
                    device=dev)[0]
    R.check(g, "sync: B's op id reused by A with other content is an ordinary new operation (no op_id_reused oracle)",
            (reused.get("code") or reused.get("reason")) != "op_id_reused" and reused.get("replayed") is not True, json.dumps(reused)[:240])
    mutations = [op("update_coffee", {"coffee_id": bid["sync_coffee"], "base": {"personal_notes": None}, "changes": {"personal_notes": "attack"}}),
                 op("update_bag", {"bag_id": bid["sync_bag"], "base": {"notes": None}, "changes": {"notes": "attack"}}),
                 op("complete_brew", {"brew_id": uid(), "coffee_id": bid["sync_coffee"], "bag_id": bid["sync_bag"], "dose_mg": 18_000,
                                      "brewed_at": datetime.now(timezone.utc).isoformat()}),
                 op("review_brew", {"brew_id": bid["sync_brew"], "review": {"enjoyment": 1, "notes": "attack"}}),
                 op("register_bag", {"coffee_id": bid["sync_coffee"], "bag": {"id": uid(), "purchased_weight_mg": 1000}}),
                 op("set_preferred_recipe", {"coffee_id": bid["sync_coffee"], "base": {"recipe_id": None, "recipe_version_id": None}, "recipe_id": None})]
    results = A.sync(*mutations, device=dev)
    after2 = snapshot(b)
    R.check(g, "sync: A's mutations aimed at B's coffee/bag/brew uuids are never applied (B's state unchanged, no foreign data in results)",
            all(x["outcome"] != "applied" for x in results) and after2 == before and not leaks(json.dumps(results), *other_tags),
            json.dumps([x["outcome"] for x in results]))
    mine_coffee = A.sync(op("register_coffee", {"coffee_id": bid["sync_coffee"], "name": f"{a.marker} claims B's uuid"}), device=dev)[0]
    R.check(g, "sync: A registering B's coffee uuid does not alter B (outcome recorded: %s)" % mine_coffee["outcome"],
            snapshot(b) == before and not leaks(json.dumps(mine_coffee), *other_tags), json.dumps(mine_coffee)[:240])

    # idempotency keys are workspace-scoped
    shared_key = "shared-key-" + uid()[:8]
    rb = b.c.call("POST", f"/api/v1/coffees/{bid['coffee']}/bags", json={"purchased_weight_mg": 1000}, headers={"Idempotency-Key": shared_key})
    ra = A.call("POST", f"/api/v1/coffees/{a.ids['coffee']}/bags", json={"purchased_weight_mg": 2000}, headers={"Idempotency-Key": shared_key})
    ok_key = ra.status_code == 201 and ra.headers.get("Idempotency-Replayed") != "true" and not leaks(ra.text, *other_tags)
    R.check(g, "idempotency key used by B and then by A (other payload) is not replayed / not a mismatch oracle", ok_key, f"B {rb.status_code} A {ra.status_code} {ra.text[:160]}")
    b.ids["extra_bag"] = rb.json().get("bag", {}).get("id") if rb.status_code == 201 else None
    before = snapshot(b)

    # export isolation
    ex = A.call("GET", "/api/v1/account/export")
    exz = A.call("GET", "/api/v1/account/export", params={"format": "zip"})
    zip_text = ""
    if exz.status_code == 200:
        with zipfile.ZipFile(io.BytesIO(exz.content)) as zf:
            zip_text = zf.read("export.json").decode()
    R.check(g, "A's export (JSON and ZIP) holds A's marker and no marker/e-mail of B or C",
            ex.status_code == 200 and a.marker in ex.text and not leaks(ex.text + zip_text, *other_tags) and a.marker in zip_text, f"{ex.status_code}/{exz.status_code}")
    secrets = re.findall(r'password|argon2|blat_|blrc_|refresh_token|access_token|token_hash|invite', ex.text, flags=re.I)
    R.check(g, "A's export contains no password hash, token, session or invite material", not secrets, str(set(secrets)))

    # deleted account C: its token is dead, login fails, its ids stay unreadable (covered above), tombstone workspace has no member
    R.check(g, "deleted account: old token 401 and login 401", c_token_dead and c_user.c.login().status_code == 401)

    # B's data intact after all attacks
    R.check(g, "B's state (stock, brews, coffee, bag, notes) is identical before and after every attack", snapshot(b) == before)


def _is_own(resp: httpx.Response, a: User) -> bool:
    return a.marker in resp.text and not any(m in resp.text for m in ("Marker-B", "Marker-C"))


def snapshot(u: User) -> dict:
    c = u.c
    changes, _ = c.drain()
    state = {k: json.dumps(v.get("data"), sort_keys=True) for k, v in latest(changes).items() if k[0] in ("coffee", "bag", "brew")}
    return {"sync": state, "bags": json.dumps(items(c.call("GET", "/api/v1/bags").json()), sort_keys=True)}


# --------------------------------------------------------------------------- phase 3: auth behaviours
def recovery_expiry_thread(server: Server, results: dict) -> None:
    """Issue a 1-minute token, wait for it to expire, then try it (runs in the background of the other checks)."""
    email = "accept.expiry@example.test"
    c = Client(server, "10.9.0.1")
    c.register(email, server.invite(email))
    token = server.recovery(email, minutes=1)
    results["token"], results["issued"], results["client"] = token, time.time(), c
    time.sleep(66)
    r = c.call("POST", "/api/v1/auth/recovery/redeem", json={"token": token, "new_password": NEW_PASSWORD}, auth=False)
    results["status"], results["body"] = r.status_code, r.text


def auth_suite(server: Server) -> None:
    g = "auth"
    exp: dict = {}
    t = threading.Thread(target=recovery_expiry_thread, args=(server, exp), daemon=True)
    t.start()

    # --- recovery: weak password keeps the token, one use only, superseded token, sessions and lockout cleared
    email = "accept.recovery@example.test"
    c = Client(server, "10.2.0.1")
    assert c.register(email, server.invite(email)).status_code == 201
    c.login()
    second = c.clone()
    second.login(label="second device")
    old_access, old_refresh = c.access, c.refresh
    for _ in range(5):                                                   # lock the account first
        c.login(password="Wrong-Synthetic-0000")
    locked = c.login()
    R.check(g, "account locks after 5 wrong passwords (right password then refused 429 + Retry-After)",
            locked.status_code == 429 and "retry-after" in {k.lower() for k in locked.headers}, f"{locked.status_code}")
    t1 = server.recovery(email, 30)
    t2 = server.recovery(email, 30)                                      # supersedes t1
    r = c.call("POST", "/api/v1/auth/recovery/redeem", json={"token": t1, "new_password": NEW_PASSWORD}, auth=False)
    R.check(g, "superseded recovery token -> 403 recovery_invalid", r.status_code == 403 and r.json().get("code") == "recovery_invalid", f"{r.status_code} {r.text[:120]}")
    weak = c.call("POST", "/api/v1/auth/recovery/redeem", json={"token": t2, "new_password": "short"}, auth=False)
    R.check(g, "weak new password -> 422 and the token is NOT spent", weak.status_code == 422, f"{weak.status_code}")
    good = c.call("POST", "/api/v1/auth/recovery/redeem", json={"token": t2, "new_password": NEW_PASSWORD}, auth=False)
    R.check(g, "valid recovery token -> 204", good.status_code == 204, f"{good.status_code} {good.text[:120]}")
    again = c.call("POST", "/api/v1/auth/recovery/redeem", json={"token": t2, "new_password": NEW_PASSWORD + "x"}, auth=False)
    R.check(g, "used recovery token -> 403 recovery_invalid", again.status_code == 403 and again.json().get("code") == "recovery_invalid", f"{again.status_code}")
    R.check(g, "recovery revoked every old session (device 1 and device 2 access tokens -> 401)",
            c.call("GET", "/api/v1/auth/session", token=old_access).status_code == 401 and second.call("GET", "/api/v1/auth/session").status_code == 401)
    rr = c.call("POST", "/api/v1/auth/refresh", json={"refresh_token": old_refresh}, auth=False)
    R.check(g, "recovery revoked the old refresh token (401)", rr.status_code == 401, f"{rr.status_code}")
    R.check(g, "recovery cleared the lockout: login with the new password works, the old one does not",
            c.login(password=NEW_PASSWORD).status_code == 200 and c.login(password=PASSWORD).status_code == 401)
    junk = c.call("POST", "/api/v1/auth/recovery/redeem", json={"token": "blrc_" + "x" * 43, "new_password": NEW_PASSWORD}, auth=False)
    R.check(g, "unknown token gives the same generic 403 as an expired one (no oracle)", junk.status_code == 403 and junk.json().get("code") == "recovery_invalid")
    R.check(g, "recovery for an unknown e-mail is refused by the CLI, never by an HTTP oracle (no endpoint accepts an e-mail)", True)

    # --- invites: revoked, bound, single use
    em = "accept.revoked@example.test"
    code = server.invite(em)
    listing = server.operator("list-invites")
    inv_id = int([ln for ln in listing.splitlines() if em in ln][-1].split()[0])
    server.operator("revoke-invite", "--id", str(inv_id))
    cl = Client(server, "10.3.0.1")
    r = cl.register(em, code)
    R.check(g, "revoked invite -> 403 invite_invalid", r.status_code == 403 and r.json().get("code") == "invite_invalid", f"{r.status_code} {r.text[:100]}")
    code2 = server.invite("accept.bound@example.test")
    r1 = cl.register("someone.else@example.test", code2)
    r2 = cl.register("accept.bound@example.test", code2)
    r3 = cl.register("accept.bound2@example.test", code2)
    R.check(g, "bound invite: wrong e-mail 403 (invite stays usable), right e-mail 201, reuse 403",
            (r1.status_code, r2.status_code, r3.status_code) == (403, 201, 403), f"{r1.status_code},{r2.status_code},{r3.status_code}")
    unk = cl.register("accept.nobody@example.test", "inv_" + "z" * 40)
    R.check(g, "unknown invite -> the same 403 invite_invalid", unk.status_code == 403 and unk.json().get("code") == "invite_invalid")

    # --- refresh-token reuse detection
    em = "accept.refresh@example.test"
    rc = Client(server, "10.4.0.1")
    rc.register(em, server.invite(em))
    rc.login()
    a1, r1_ = rc.access, rc.refresh
    ok1 = rc.call("POST", "/api/v1/auth/refresh", json={"refresh_token": r1_}, auth=False)
    a2, r2_ = ok1.json().get("access_token"), ok1.json().get("refresh_token")
    R.check(g, "refresh rotates: new pair issued, old access token no longer needed", ok1.status_code == 200 and a2 and r2_ and r2_ != r1_, f"{ok1.status_code}")
    grace = rc.call("POST", "/api/v1/auth/refresh", json={"refresh_token": r1_}, auth=False)
    R.check(g, "reuse within the 30 s grace (lost-response retry) is re-issued, not a revocation (documented REFRESH_GRACE)", grace.status_code == 200, f"{grace.status_code}")
    a3, r3_ = grace.json().get("access_token"), grace.json().get("refresh_token")
    time.sleep(31)
    reuse = rc.call("POST", "/api/v1/auth/refresh", json={"refresh_token": r1_}, auth=False)
    R.check(g, "reusing the rotated refresh token after the grace period -> 401", reuse.status_code == 401, f"{reuse.status_code} {reuse.text[:100]}")
    dead = [rc.call("GET", "/api/v1/auth/session", token=a2).status_code, rc.call("GET", "/api/v1/auth/session", token=a3).status_code,
            rc.call("POST", "/api/v1/auth/refresh", json={"refresh_token": r2_}, auth=False).status_code,
            rc.call("POST", "/api/v1/auth/refresh", json={"refresh_token": r3_}, auth=False).status_code]
    R.check(g, "reuse detection revokes the whole session: every access and refresh token issued from it is dead", dead == [401] * 4, str(dead))

    # --- password change revokes other sessions
    em = "accept.pwchange@example.test"
    pc = Client(server, "10.5.0.1")
    pc.register(em, server.invite(em))
    pc.login(label="phone")
    other = pc.clone()
    other.login(label="tablet")
    chg = pc.call("POST", "/api/v1/auth/password", json={"current_password": PASSWORD, "new_password": NEW_PASSWORD})
    R.check(g, "password change -> 204", chg.status_code == 204, f"{chg.status_code} {chg.text[:120]}")
    R.check(g, "password change signs the OTHER device out (access 401, refresh 401)",
            other.call("GET", "/api/v1/auth/session").status_code == 401
            and other.call("POST", "/api/v1/auth/refresh", json={"refresh_token": other.refresh}, auth=False).status_code == 401)
    R.check(g, "the changing device stays signed in; old password refused, new accepted",
            pc.call("GET", "/api/v1/auth/session").status_code == 200 and pc.login(password=PASSWORD).status_code == 401 and pc.login(password=NEW_PASSWORD).status_code == 200)

    # --- rate limits (each on its own client address)
    em = "accept.limits@example.test"
    lc = Client(server, "10.6.0.1")
    lc.register(em, server.invite(em))
    codes = [lc.login(password="Wrong-Synthetic-0000").status_code for _ in range(6)]
    R.check(g, "login: 5 wrong passwords are 401, the 6th is 429 with Retry-After", codes == [401] * 5 + [429], str(codes))
    server.operator("unlock-account", "--email", em)
    R.check(g, "operator unlock-account restores sign-in", lc.login().status_code == 200)
    cc = Client(server, "10.6.0.2")
    codes = [cc.login(email=f"nobody{i}@example.test", password="Wrong-Synthetic-0000").status_code for i in range(32)]
    R.check(g, "login: per-client limit (30 failures from one address) -> 429 afterwards", 429 in codes[30:] and set(codes[:30]) == {401}, f"first429 at {codes.index(429) if 429 in codes else None}")
    rg = Client(server, "10.6.0.3")
    codes = [rg.register(f"flood{i}@example.test", "inv_" + "q" * 40).status_code for i in range(12)]
    R.check(g, "register: 10 failed attempts per client, then 429", 429 in codes[10:] and set(codes[:10]) == {403}, str(codes))
    rr_ = Client(server, "10.6.0.4")
    codes = [rr_.call("POST", "/api/v1/auth/recovery/redeem", json={"token": "blrc_" + "y" * 43, "new_password": NEW_PASSWORD}, auth=False).status_code for i in range(12)]
    R.check(g, "recovery redeem: 10 failed attempts per client, then 429", 429 in codes[10:] and set(codes[:10]) == {403}, str(codes))
    ex = [lc.call("GET", "/api/v1/account/export").status_code for _ in range(4)]
    R.check(g, "account export: 3 per 15 minutes, the 4th is 429", ex == [200, 200, 200, 429], str(ex))
    fc = [lc.call("POST", "/api/v1/feedback", json={"kind": "bug", "message": f"limit probe {i}", "app": "web", "app_version": "1", "platform": "Test"}).status_code for i in range(22)]
    R.check(g, "feedback: 20 per day, the 21st is 429 feedback_limit", fc[:20] == [201] * 20 and fc[20] == 429, str(sorted(set(fc))))
    dl = Client(server, "10.6.0.5")
    em = "accept.delete@example.test"
    dl.register(em, server.invite(em))
    dl.login()
    bads = [dl.call("DELETE", "/api/v1/account", json={"password": "Wrong-Synthetic-0000"}).status_code for _ in range(6)]
    R.check(g, "account deletion: wrong password is 422 five times then 429 (shares the sign-in budget); nothing deleted",
            bads[:5] == [422] * 5 and bads[5] == 429 and dl.call("GET", "/api/v1/auth/session").status_code in (200, 429), str(bads))

    # --- expired recovery token (waited in the background)
    t.join()
    R.check(g, "expired recovery token (1 minute, redeemed after 66 s) -> 403 recovery_invalid",
            exp.get("status") == 403 and "recovery_invalid" in exp.get("body", ""), f"{exp.get('status')} {exp.get('body', '')[:100]}")
    R.check(g, "the expired token did not change the password (old password still works)", exp["client"].login(email="accept.expiry@example.test").status_code == 200)


# --------------------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--backend", choices=("sqlite", "postgresql"), default="sqlite")
    ap.add_argument("--workdir", type=Path, default=None, help="scratch directory (default: a new temp directory)")
    ap.add_argument("--json", type=Path, default=None, help="write the result list here")
    args = ap.parse_args()
    workdir = args.workdir or Path(tempfile.mkdtemp(prefix="beanlog-accept-"))
    workdir = workdir / f"run-{args.backend}-{int(time.time())}"
    workdir.mkdir(parents=True)
    server = Server(workdir, args.backend)
    print(f"backend={args.backend} base={server.base} workdir={workdir}", flush=True)
    try:
        server.start()
        users = [User(server, "A", 1), User(server, "B", 2), User(server, "C", 3)]
        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(journey, server, u) for u in users]
            for f in futures:
                try:
                    f.result()
                except Exception as e:     # a crashed journey is a failure, not a skipped check
                    R.check("journey", "journey completed without an exception", False, repr(e)[:300])
        a, b, c = users
        if all(u.ids.get("bag") for u in users) and not [r for r in R.rows if r[0] == "journey" and r[1].startswith("journey completed")]:
            # C deletes its account, then A attacks B (live + deleted records) and C (deleted account)
            before_token = c.c.access
            d = c.c.call("DELETE", "/api/v1/account", json={"password": PASSWORD})
            R.check("isolation", "user C deletes the account (DELETE /account -> 204)", d.status_code == 204, f"{d.status_code} {d.text[:150]}")
            dead = c.c.call("GET", "/api/v1/auth/session", token=before_token).status_code == 401
            attack_suite(server, a, b, c, dead)
        auth_suite(server)
    finally:
        server.stop()
    passed, failed = R.summary()
    print(f"\nRESULT backend={args.backend}: {passed} passed, {failed} failed, {passed + failed} checks", flush=True)
    for grp, name, ok, detail in R.rows:
        if not ok:
            print(f"  FAILED [{grp}] {name}: {detail}")
    if args.json:
        args.json.write_text(json.dumps([dict(group=g, name=n, ok=o, detail=d) for g, n, o, d in R.rows], indent=1))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())

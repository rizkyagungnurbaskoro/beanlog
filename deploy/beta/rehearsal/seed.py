#!/usr/bin/env python3
"""Synthetic-data client for the beta rehearsal (stdlib only; fictional data, never a real person).

  seed.py register HOST CAFILE EMAIL PASSWORD INVITE        create an account through the public sign-up route
  seed.py populate HOST CAFILE EMAIL PASSWORD STATE.json    sign in, create a roaster/coffee/bag/photo/brew, record what exists
  seed.py verify   HOST CAFILE STATE.json                   sign in again and compare every recorded fact (after restore/redeploy)

HOST is the public name; the TCP connection always goes to 127.0.0.1:443 so no DNS is needed, while SNI, the Host
header and certificate verification use HOST and CAFILE (the Caddy internal root).
"""
import hashlib, http.client, json, socket, ssl, struct, sys, uuid, zlib

CSRF = {"X-BeanLog-CSRF": "1"}


class Conn(http.client.HTTPSConnection):
    def connect(self):
        sock = socket.create_connection(("127.0.0.1", 443), timeout=30)
        self.sock = self._context.wrap_socket(sock, server_hostname=self.host)


def call(host, cafile, method, path, body=None, headers=None, raw=None, token=None):
    ctx = ssl.create_default_context(cafile=cafile)
    c = Conn(host, 443, context=ctx, timeout=30)
    h = dict(CSRF); h.update(headers or {})
    if token:
        h["Authorization"] = "Bearer " + token
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    if body is not None:
        h["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=h)
    r = c.getresponse()
    out = r.read()
    c.close()
    return r.status, out


def js(resp):
    return json.loads(resp[1])


def png():
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    raw = b"".join(b"\x00" + b"\xc8\x96\x4b\xff" * 2 for _ in range(2))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))


def login(host, ca, email, password):
    s, b = call(host, ca, "POST", "/api/v1/auth/login", {"email": email, "password": password, "client": "mobile", "device_label": "rehearsal"})
    assert s == 200, f"login {s}"
    return json.loads(b)["access_token"]


def snapshot(host, ca, token, state):
    coffee = state["coffee_id"]
    s, b = call(host, ca, "GET", f"/api/v1/bags/{state['bag_id']}", token=token)
    bag = json.loads(b); bag = bag.get("bag", bag)
    s2, photo = call(host, ca, "GET", f"/api/v1/photos/{state['photo_id']}/file", token=token)
    return {"bag_remaining_mg": bag["remaining_weight_mg"], "photo_sha256": hashlib.sha256(photo).hexdigest(), "photo_status": s2, "bag_status": s}


def main():
    cmd = sys.argv[1]
    if cmd == "register":
        host, ca, email, pw, invite = sys.argv[2:7]
        s, b = call(host, ca, "POST", "/api/v1/auth/register", {"email": email, "password": pw, "invite_code": invite, "display_name": "Rehearsal"})
        print(s, b[:120].decode()); sys.exit(0 if s == 201 else 1)
    if cmd == "populate":
        host, ca, email, pw, path = sys.argv[2:7]
        t = login(host, ca, email, pw)
        r = js(call(host, ca, "POST", "/api/v1/roasters", {"name": "Fictional Rehearsal Roasters", "country": "SG"}, token=t))
        c = js(call(host, ca, "POST", "/api/v1/coffees", {"name": "Rehearsal Lot " + email.split("@")[0], "roaster_id": r["id"], "country": "ID", "process": "Washed"}, token=t))
        k = {"Idempotency-Key": str(uuid.uuid4())}
        bag = js(call(host, ca, "POST", f"/api/v1/coffees/{c['id']}/bags", {"purchased_weight_mg": 250000, "purchased_on": "2026-12-01", "roast_date": "2026-11-25"}, headers=k, token=t))
        bag = bag.get("bag", bag)
        call(host, ca, "POST", f"/api/v1/bags/{bag['id']}/open", {}, headers={"Idempotency-Key": str(uuid.uuid4())}, token=t)
        s, pb = call(host, ca, "POST", f"/api/v1/coffees/{c['id']}/photos?filename=r.png", raw=png(), headers={"Content-Type": "image/png"}, token=t)
        assert s == 201, f"photo {s} {pb[:100]}"
        photo = json.loads(pb)
        brew = js(call(host, ca, "POST", "/api/v1/brews", {"bag_id": bag["id"], "method": "pour_over", "planned_dose_mg": 18000, "planned_water_mg": 288000}, headers={"Idempotency-Key": str(uuid.uuid4())}, token=t))
        brew = brew.get("brew", brew)
        s, bb = call(host, ca, "POST", f"/api/v1/brews/{brew['id']}/complete", {"dose_mg": 18000}, headers={"Idempotency-Key": str(uuid.uuid4())}, token=t)
        assert s in (200, 201), f"brew {s} {bb[:100]}"
        state = {"email": email, "password": pw, "coffee_id": c["id"], "bag_id": bag["id"], "photo_id": photo["id"], "brew_id": brew["id"]}
        state.update(snapshot(host, ca, t, state))
        assert state["bag_remaining_mg"] == 250000 - 18000, state
        json.dump(state, open(path, "w")); print("populated", json.dumps({k: v for k, v in state.items() if k != "password"}))
    if cmd == "verify":
        host, ca, path = sys.argv[2:5]
        st = json.load(open(path))
        t = login(host, ca, st["email"], st["password"])
        now = snapshot(host, ca, t, st)
        for k in ("bag_remaining_mg", "photo_sha256"):
            assert now[k] == st[k], f"{k} differs: {now[k]} != {st[k]}"
        print("verified", st["email"], "bag", now["bag_remaining_mg"], "mg, photo sha256", now["photo_sha256"][:12])
    if cmd == "feedback":
        host, ca, email, pw = sys.argv[2:6]
        t = login(host, ca, email, pw)
        s, b = call(host, ca, "POST", "/api/v1/feedback", {"kind": "idea", "message": "rehearsal feedback", "app": "web", "app_version": "1.0", "platform": "Linux"}, token=t)
        assert s == 201, f"feedback {s} {b[:100]}"
        fid = json.loads(b)["id"]
        s, b = call(host, ca, "POST", f"/api/v1/feedback/{fid}/screenshot", raw=png(), headers={"Content-Type": "image/png"}, token=t)
        assert s == 204, f"screenshot {s} {b[:100]}"
    if cmd == "isolation":   # isolation STATE_A STATE_B : B must not see A's coffee
        host, ca, pa, pb_ = sys.argv[2:6]
        a, b = json.load(open(pa)), json.load(open(pb_))
        tb = login(host, ca, b["email"], b["password"])
        s, _ = call(host, ca, "GET", f"/api/v1/bags/{a['bag_id']}", token=tb)
        s2, _ = call(host, ca, "GET", f"/api/v1/photos/{a['photo_id']}/file", token=tb)
        assert s in (403, 404) and s2 in (403, 404), (s, s2)
        print("isolation ok: other account gets", s, s2)


main()

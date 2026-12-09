#!/usr/bin/env python3
"""Acceptance checks for a running BeanLog (fictional data only).

    alpha_acceptance.py seed   BASE STATE.json   # create fictional records through the API
    alpha_acceptance.py verify BASE STATE.json   # records, exact inventory and photo bytes still match
    alpha_acceptance.py limits BASE              # app limit (10 MB) vs proxy limit (12 MiB)

Standard library only. ``BASE`` is e.g. http://beanlog.localhost:8080 (through
the Atlas proxy) or a direct loopback URL. Exit status is non-zero on any failure.
"""

import hashlib
import http.client
import json
import struct
import sys
import urllib.parse
import uuid
import zlib

DOSE_MG = 18_000
PURCHASED_MG = 250_000
FAILURES: list[str] = []


def call(base, method, path, body=None, headers=None, raw=None, key=False):
    data = raw if raw is not None else (json.dumps(body).encode() if body is not None else None)
    hdrs = dict(headers or {})
    if body is not None:
        hdrs["Content-Type"] = "application/json"
    if key:
        hdrs["Idempotency-Key"] = str(uuid.uuid4())
    parts = urllib.parse.urlsplit(base)
    port = parts.port or 80
    # Python's resolver does not map *.localhost to loopback (browsers and curl do):
    # connect to 127.0.0.1 and keep the real hostname in the Host header so Atlas routes it.
    target = "127.0.0.1" if parts.hostname.endswith(".localhost") else parts.hostname
    conn = http.client.HTTPConnection(target, port, timeout=60)
    try:
        conn.putrequest(method, path, skip_host=True)
        conn.putheader("Host", f"{parts.hostname}:{port}")
        for k, v in hdrs.items():
            conn.putheader(k, v)
        conn.putheader("Content-Length", str(len(data or b"")))
        conn.endheaders()
        try:
            if data:
                conn.send(data)
        except (BrokenPipeError, ConnectionResetError):
            pass  # an early 413 closes the socket while the body is still being sent; read the answer
        r = conn.getresponse()
        return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()
    finally:
        conn.close()


def js(resp):
    return json.loads(resp[2])


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + (f"  [{detail}]" if detail and not ok else ""))
    if not ok:
        FAILURES.append(name)


def png(total_bytes: int) -> bytes:
    """A valid 2x2 PNG header + data, padded after IEND (header-only validation, ADR-5)."""
    def chunk(tag, data):
        c = struct.pack(">I", len(data)) + tag + data
        return c + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)

    raw = b"".join(b"\x00" + b"\xc8\x96\x4b\xff" * 2 for _ in range(2))
    img = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 2, 2, 8, 6, 0, 0, 0))
    img += chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b"")
    return img + b"\x00" * max(0, total_bytes - len(img))


def seed(base, state_path):
    s, _, _ = call(base, "GET", "/")
    check("overview shell served", s == 200)
    s, h, b = call(base, "GET", "/coffees")
    check("deep link returns shell", s == 200 and b"<div id=\"root\"" in b or b"root" in b, str(s))
    s, h, b = call(base, "GET", "/api/v1/does-not-exist")
    check("unknown API path is JSON 404", s == 404 and h.get("content-type", "").startswith("application/json"))
    s, h, b = call(base, "GET", "/assets/missing.js")
    check("missing asset is 404, not the shell", s == 404 and b"<html" not in b.lower())
    check("readiness ok", call(base, "GET", "/health/ready")[0] == 200)

    roaster = js(call(base, "POST", "/api/v1/roasters", {"name": "Fictional Test Roasters", "country": "ID"}))
    coffee = js(call(base, "POST", "/api/v1/coffees", {"name": "Fictional Alpha Lot", "roaster_id": roaster["id"], "country": "ID", "process": "Washed"}))
    bag = js(call(base, "POST", f"/api/v1/coffees/{coffee['id']}/bags", {"purchased_weight_mg": PURCHASED_MG, "purchased_on": "2026-12-01", "roast_date": "2026-11-25"}, key=True))["bag"]
    check("bag registered", bag["remaining_weight_mg"] == PURCHASED_MG)
    call(base, "POST", f"/api/v1/bags/{bag['id']}/open", {}, key=True)

    photo_bytes = png(2 * 1024 * 1024 + 4096)
    s, _, b = call(base, "POST", f"/api/v1/coffees/{coffee['id']}/photos?filename=fictional.png", raw=photo_bytes, headers={"Content-Type": "image/png"})
    check("2 MiB photo upload accepted", s == 201, f"status {s}")
    photo = json.loads(b)
    s, _, got = call(base, "GET", f"/api/v1/photos/{photo['id']}/file")
    check("photo retrieved byte-identical", s == 200 and hashlib.sha256(got).hexdigest() == hashlib.sha256(photo_bytes).hexdigest())

    brew = js(call(base, "POST", "/api/v1/brews", {"bag_id": bag["id"], "method": "pour_over", "planned_dose_mg": DOSE_MG, "planned_water_mg": 288_000}, key=True))
    done_key = str(uuid.uuid4())
    hdr = {"Idempotency-Key": done_key}
    s1, _, b1 = call(base, "POST", f"/api/v1/brews/{brew['id']}/complete", {"dose_mg": DOSE_MG}, headers=hdr)
    check("brew completed", s1 in (200, 201), f"{s1} {b1[:200]!r}")
    bag_after = js(call(base, "GET", f"/api/v1/bags/{bag['id']}"))
    check("exact inventory deduction", bag_after["remaining_weight_mg"] == PURCHASED_MG - DOSE_MG, str(bag_after["remaining_weight_mg"]))
    s2, h2, _ = call(base, "POST", f"/api/v1/brews/{brew['id']}/complete", {"dose_mg": DOSE_MG}, headers=hdr)
    check("same-key replay is idempotent", s2 == s1 and h2.get("idempotency-replayed") == "true", f"{s2} {h2}")
    s3, _, _ = call(base, "POST", f"/api/v1/brews/{brew['id']}/complete", {"dose_mg": DOSE_MG}, key=True)
    check("duplicate completion with a new key is refused", s3 == 409, str(s3))
    bag_final = js(call(base, "GET", f"/api/v1/bags/{bag['id']}"))
    check("duplicate completion deducted nothing", bag_final["remaining_weight_mg"] == PURCHASED_MG - DOSE_MG)
    s, _, b = call(base, "PUT", f"/api/v1/brews/{brew['id']}/review", {"aroma": 4, "acidity": 4, "enjoyment": 4, "notes": "Fictional alpha review"})
    check("sensory review recorded", s == 200, f"{s} {b[:200]!r}")
    s, _, b = call(base, "GET", "/api/v1/intelligence/overview")
    check("Coffee Intelligence responds", s == 200, str(s))
    json.dump({"coffee_id": coffee["id"], "bag_id": bag["id"], "brew_id": brew["id"], "photo_id": photo["id"],
               "photo_sha256": hashlib.sha256(photo_bytes).hexdigest(), "remaining_mg": PURCHASED_MG - DOSE_MG}, open(state_path, "w"))


def verify(base, state_path):
    st = json.load(open(state_path))
    check("readiness ok", call(base, "GET", "/health/ready")[0] == 200)
    bag = js(call(base, "GET", f"/api/v1/bags/{st['bag_id']}"))
    check("remaining inventory unchanged", bag["remaining_weight_mg"] == st["remaining_mg"], str(bag["remaining_weight_mg"]))
    s, _, got = call(base, "GET", f"/api/v1/photos/{st['photo_id']}/file")
    check("photo bytes unchanged", s == 200 and hashlib.sha256(got).hexdigest() == st["photo_sha256"])
    s, _, _ = call(base, "GET", f"/api/v1/brews/{st['brew_id']}")
    check("brew record present", s == 200)
    s, _, _ = call(base, "GET", f"/api/v1/coffees/{st['coffee_id']}")
    check("coffee record present", s == 200)


def limits(base):
    s, _, b = call(base, "POST", "/api/v1/coffees/1/photos?filename=big.png", raw=png(10 * 1024 * 1024 + 1024), headers={"Content-Type": "image/png"})
    print(f"INFO 10 MB+1KiB upload -> {s} {b[:120]!r}")
    check("above app limit, below proxy limit: rejected by BeanLog (413 JSON)", s == 413 and b.lstrip().startswith(b"{"), f"{s}")
    s, h, b = call(base, "POST", "/api/v1/coffees/1/photos?filename=huge.png", raw=png(13 * 1024 * 1024), headers={"Content-Type": "image/png"})
    print(f"INFO 13 MiB upload -> {s} server={h.get('server')} {b[:80]!r}")
    check("above proxy limit: rejected with proxy 413 (nginx HTML)", s == 413 and b"nginx" in b.lower(), f"{s}")


if __name__ == "__main__":
    cmd = sys.argv[1]
    if cmd == "seed":
        seed(sys.argv[2], sys.argv[3])
    elif cmd == "verify":
        verify(sys.argv[2], sys.argv[3])
    elif cmd == "limits":
        limits(sys.argv[2])
    else:
        sys.exit("usage: alpha_acceptance.py seed|verify|limits BASE [STATE.json]")
    print("RESULT:", "FAILED " + ", ".join(FAILURES) if FAILURES else "all checks passed")
    sys.exit(1 if FAILURES else 0)

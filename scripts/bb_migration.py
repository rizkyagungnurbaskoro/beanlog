#!/usr/bin/env python3
"""Brew Bench history -> BeanLog Core: inspect, dry run, guarded commit, verify (Phase 7E).

Standard library only. It never reads a phone: you export the backup JSON yourself
(Brew Bench: Akun -> Cadangan) and hand the *file* to this tool. It never writes to the
server except in `commit`, which refuses without the manifest produced by `inspect`, a
matching dry run, and the typed confirmation phrase.

    bb_migration.py inspect  EXPORT.json                      # counts, checksums, duplicates; writes EXPORT.manifest.json
    bb_migration.py dry-run  EXPORT.json --server URL --email E [--matches M.json]
    bb_migration.py commit   EXPORT.json --server URL --email E [--matches M.json] --confirm SHA12
    bb_migration.py verify   EXPORT.json --server URL --email E

Password: environment BEANLOG_PASSWORD, or a prompt (never an argument).
Matches file: {"coffee_matches": {"<bean id>": "<existing coffee id>"},
               "roaster_matches": {"<roaster text>": "<existing roaster id>" | "new"}}
Nothing is matched automatically: BeanLog only *suggests* roaster matches in the dry run.
Historical brews never deduct stock; no bag, quantity or price is invented.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import json
import os
import sys
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path


def canonical(obj) -> bytes:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False).encode("utf-8", "surrogatepass")


def load(path: Path) -> dict:
    raw = path.read_bytes()
    data = json.loads(raw)
    if not isinstance(data, dict) or not all(isinstance(data.get(k, []), list) for k in ("beans", "brews", "favorites")):
        sys.exit("not a Brew Bench export: expected {beans, brews, favorites}")
    data["__file_sha256"] = hashlib.sha256(raw).hexdigest()
    return data


def summarize(data: dict) -> dict:
    beans, brews, favs = data.get("beans", []), data.get("brews", []), data.get("favorites", [])
    ids = lambda rows: [str(r.get("id", "")).lower() for r in rows]  # noqa: E731
    dupes = {k: sorted(i for i, n in Counter(ids(rows)).items() if n > 1 or not i)
             for k, rows in (("beans", beans), ("brews", brews))}
    live_brews = [b for b in brews if not b.get("deletedAt")]
    return {
        "file_sha256": data["__file_sha256"],
        "content_sha256": hashlib.sha256(canonical({k: data.get(k, []) for k in ("beans", "brews", "favorites")})).hexdigest(),
        "counts": {"beans": len(beans), "brews": len(brews), "brews_not_deleted": len(live_brews),
                   "brews_deleted": len(brews) - len(live_brews), "favorites": len(favs)},
        "ratings": dict(sorted(Counter(int(b.get("rating") or 0) for b in live_brews).items())),
        "first_brew": min((b.get("brewedAt") for b in live_brews if b.get("brewedAt") is not None), default=None),
        "last_brew": max((b.get("brewedAt") for b in live_brews if b.get("brewedAt") is not None), default=None),
        "duplicate_or_missing_ids": dupes,
        "roaster_texts": sorted({(b.get("roaster") or "").strip() for b in beans if (b.get("roaster") or "").strip()}),
    }


class Core:
    def __init__(self, server: str, email: str) -> None:
        self.base = server.rstrip("/")
        if not self.base.startswith("https://") and not self.base.startswith("http://127.0.0.1") and not self.base.startswith("http://localhost"):
            sys.exit("refusing a non-HTTPS server (loopback HTTP is allowed for local rehearsal only)")
        self.opener = urllib.request.build_opener()
        self.token = None
        password = os.environ.get("BEANLOG_PASSWORD") or getpass.getpass(f"BeanLog password for {email}: ")
        # A mobile (bearer) session: works over loopback HTTP too (production cookies are Secure),
        # and is ended again by close().
        login = self.call("POST", "/api/v1/auth/login", {"email": email, "password": password,
                                                          "client": "mobile", "device_label": "bb_migration.py"})
        self.token = login["access_token"]

    def close(self) -> None:
        if self.token:
            try:
                self.call("POST", "/api/v1/auth/logout")
            except SystemExit:
                pass
            self.token = None

    def call(self, method: str, path: str, body=None):
        req = urllib.request.Request(self.base + path, method=method, headers={"X-BeanLog-CSRF": "1", "Accept": "application/json"})
        if self.token:
            req.add_header("Authorization", f"Bearer {self.token}")
        if body is not None:
            req.data = json.dumps(body).encode()
            req.add_header("Content-Type", "application/json")
        try:
            with self.opener.open(req, timeout=60) as r:
                raw = r.read()
        except urllib.error.HTTPError as e:
            sys.exit(f"{method} {path}: HTTP {e.code} {e.read()[:300].decode('utf-8', 'replace')}")
        return json.loads(raw) if raw else None


def request_body(data: dict, matches: dict, skip_invalid: bool = False) -> dict:
    export = {k: v for k, v in data.items() if not k.startswith("__")}
    return {"export": export, "options": {**matches, "skip_invalid": skip_invalid}}


def report_lines(rep: dict) -> None:
    print(json.dumps({k: rep.get(k) for k in ("status", "dry_run", "counts")}, indent=2))
    for kind in ("errors", "warnings"):
        for item in rep.get(kind, []):
            print(f"  {kind[:-1]}: {item.get('code')}: {item.get('detail')}")


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=["inspect", "dry-run", "commit", "verify"])
    ap.add_argument("export", type=Path)
    ap.add_argument("--server")
    ap.add_argument("--email")
    ap.add_argument("--matches", type=Path)
    ap.add_argument("--skip-invalid", action="store_true")
    ap.add_argument("--confirm", help="first 12 characters of the manifest's content_sha256")
    ap.add_argument("--allow-skipped", action="store_true",
                    help="verify: brews missing because commit used --skip-invalid are reported, not failures")
    a = ap.parse_args()

    data = load(a.export)
    summary = summarize(data)
    manifest_path = a.export.with_suffix(".manifest.json")
    if a.command == "inspect":
        manifest_path.write_text(json.dumps(summary, indent=2, sort_keys=True))
        print(json.dumps(summary, indent=2, sort_keys=True))
        print(f"\nmanifest written: {manifest_path}\nkeep the export file and this manifest together; they are your backup evidence.")
        return
    if not (a.server and a.email):
        sys.exit("--server and --email are required")
    if not manifest_path.exists() or json.loads(manifest_path.read_text()) != summary:
        sys.exit("run `inspect` first, and re-run it if the export file changed")
    matches = json.loads(a.matches.read_text()) if a.matches else {}
    core = Core(a.server, a.email)
    try:
        run(a, data, summary, matches, core)
    finally:
        core.close()


def run(a, data: dict, summary: dict, matches: dict, core: "Core") -> None:
    body = request_body(data, matches, a.skip_invalid)
    if a.command == "dry-run":
        report_lines(core.call("POST", "/api/v1/imports/brewbench/validate", body))
        print("\nnothing was written")
    elif a.command == "commit":
        rep = core.call("POST", "/api/v1/imports/brewbench/validate", body)
        report_lines(rep)
        if rep.get("errors") and not a.skip_invalid:
            sys.exit("dry run has errors; fix the export or choose --skip-invalid explicitly")
        if a.confirm != summary["content_sha256"][:12]:
            sys.exit(f"to import, repeat with --confirm {summary['content_sha256'][:12]}")
        done = core.call("POST", "/api/v1/imports/brewbench", body)
        report_lines(done)
        print("\nimported atomically; run `verify` next")
    else:  # verify
        obs = []
        offset = 0
        while True:
            page = core.call("GET", f"/api/v1/brew-observations?origin=import&limit=200&offset={offset}")
            obs += page["items"]
            offset += 200
            if offset >= page["total"]:
                break
        source_ids = [str((o.get("source") or {}).get("source_id") or "").lower() for o in obs]
        sources = set(source_ids)
        live = [b for b in data.get("brews", []) if not b.get("deletedAt") and b.get("id")]
        by_id = {str(b["id"]).lower(): b for b in live}
        expected = set(by_id)
        missing, extra = sorted(expected - sources), sorted(s for s in sources - expected if s)
        duplicated = sorted(s for s, n in Counter(source_ids).items() if n > 1)
        # Same normalisation as `inspect` (null or 0 = unrated). A brew whose source values changed
        # since it was first imported keeps its first values by design: reported, not a failure.
        mismatch = [s for s, o in zip(source_ids, obs)
                    if s in by_id and int(by_id[s].get("rating") or 0) != int(o.get("rating_5") or 0)]
        non_historical = [o for o in obs if o.get("stock_status") != "historical"]
        print(json.dumps({"expected_brews": len(expected), "imported_observations": len(obs), "missing": missing,
                          "not_in_export": extra, "present_more_than_once": duplicated,
                          "rating_differs_from_export": mismatch, "non_historical": len(non_historical)}, indent=2))
        if (missing and not a.allow_skipped) or duplicated or non_historical or mismatch:
            sys.exit("VERIFY FAILED (a rating that differs may mean the export changed after the first import)")
        print("verify ok: every non-deleted brew is present exactly once, ratings and history status match")


if __name__ == "__main__":
    main()

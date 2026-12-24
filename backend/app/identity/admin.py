"""Operator commands (host access to the database file required). Never an HTTP surface.

    python -m app.identity.admin status
    python -m app.identity.admin claim-legacy   --email you@example.com [--name "You"]
    python -m app.identity.admin create-account --email you@example.com [--name "You"]
    python -m app.identity.admin create-invite  (--email E | --any-email) [--days 7] [--note "for Sam"]
    python -m app.identity.admin issue-recovery --email E [--minutes 60]
    python -m app.identity.admin list-invites | revoke-invite --id N | unlock-account --email E
    python -m app.identity.admin export-account --email E --out DIR | delete-account --email E --confirm-email E [--dry-run]
    python -m app.identity.admin reset-password --email you@example.com
    python -m app.identity.admin disable-account --email someone@example.com
    python -m app.identity.admin revoke-all-sessions

Passwords are read interactively (twice, not echoed) or, for automation, from standard
input with ``--password-stdin``; never from the command line, so they stay out of shell
history and process listings. Invite codes are printed once and stored only as digests.
"""

import argparse
import getpass
import sys
from datetime import timedelta
from typing import Optional

from sqlalchemy import func, select

from app.core import clock
from app.core.errors import AppError
from app.db.session import get_admin_session_factory, write_transaction
from app.identity import service
from app.identity.models import AuthSession, UserAccount, Workspace


def _password(from_stdin: bool) -> str:
    if from_stdin:
        return sys.stdin.readline().rstrip("\n")
    first = getpass.getpass("New password: ")
    if getpass.getpass("Repeat password: ") != first:
        raise SystemExit("Passwords do not match.")
    return first


def revoke_all_sessions() -> int:
    """End every session (e.g. after restoring a backup, which brings back sessions and
    refresh tokens that had been revoked or rotated since)."""
    db = get_admin_session_factory()()
    try:
        now = clock.utcnow()
        with write_transaction(db):
            sessions = db.scalars(select(AuthSession).where(AuthSession.revoked_at.is_(None))).all()
            for s in sessions:
                s.revoked_at, s.revoke_reason, s.access_token_hash = now, "operator", None
        return len(sessions)
    finally:
        db.close()


def status() -> str:
    db = get_admin_session_factory()()
    try:
        users = db.scalar(select(func.count()).select_from(UserAccount)) or 0
        legacy = db.scalar(select(func.count()).select_from(Workspace).where(Workspace.legacy_unclaimed.is_(True))) or 0
        live = db.scalar(select(func.count()).select_from(AuthSession).where(AuthSession.revoked_at.is_(None))) or 0
        return f"accounts: {users}; unclaimed legacy workspace: {'yes' if legacy else 'no'}; live sessions: {live}"
    finally:
        db.close()


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app.identity.admin", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("status")
    for name in ("claim-legacy", "create-account", "reset-password"):
        p = sub.add_parser(name)
        p.add_argument("--email", required=True)
        p.add_argument("--password-stdin", action="store_true")
        if name != "reset-password":
            p.add_argument("--name")
    inv = sub.add_parser("create-invite")
    inv.add_argument("--days", type=int, default=7)
    inv.add_argument("--note")
    who = inv.add_mutually_exclusive_group(required=True)
    who.add_argument("--email", help="the only e-mail address that may use the invite")
    who.add_argument("--any-email", action="store_true", help="unbound invite (any address)")
    rec = sub.add_parser("issue-recovery")
    rec.add_argument("--email", required=True)
    rec.add_argument("--minutes", type=int, default=60)
    sub.add_parser("list-invites")
    sub.add_parser("list-feedback")
    rev = sub.add_parser("revoke-invite")
    rev.add_argument("--id", type=int, required=True)
    unl = sub.add_parser("unlock-account")
    unl.add_argument("--email", required=True)
    exp = sub.add_parser("export-account")
    exp.add_argument("--email", required=True)
    exp.add_argument("--out", required=True, help="a new directory (created with mode 700)")
    dele = sub.add_parser("delete-account")
    dele.add_argument("--email", required=True)
    dele.add_argument("--confirm-email", required=True, help="type the e-mail again to confirm")
    dele.add_argument("--dry-run", action="store_true")
    sub.add_parser("revoke-all-sessions")
    dis = sub.add_parser("disable-account")
    dis.add_argument("--email", required=True)
    args = parser.parse_args(argv)

    db = get_admin_session_factory()()
    try:
        if args.command == "status":
            print(status())
        elif args.command == "claim-legacy":
            service.claim_legacy(db, args.email, _password(args.password_stdin), args.name)
            print("The legacy workspace now belongs to the new account. Sign in with it.")
        elif args.command == "create-account":
            service.create_account(db, args.email, _password(args.password_stdin), args.name)
            print("Account created with an empty personal workspace.")
        elif args.command == "reset-password":
            service.reset_password(db, args.email, _password(args.password_stdin))
            print("Password replaced; every session of the account was ended.")
        elif args.command == "create-invite":
            if not 1 <= args.days <= 30:
                raise SystemExit("--days must be between 1 and 30.")
            code = service.create_invite(db, args.note, timedelta(days=args.days), email=args.email)
            print(f"Invite code (shown once, valid {args.days} days, single use{', bound to ' + args.email if args.email else ''}): {code}")
        elif args.command == "issue-recovery":
            if not 1 <= args.minutes <= 240:
                raise SystemExit("--minutes must be between 1 and 240.")
            token = service.issue_recovery(db, args.email, timedelta(minutes=args.minutes))
            print(f"Recovery token (shown once, valid {args.minutes} minutes, single use): {token}")
        elif args.command == "disable-account":
            service.disable_account(db, args.email)
            print("Account disabled; its sessions were ended. Its workspace data is kept.")
        elif args.command == "list-invites":
            for inv in service.list_invites(db):
                print(f"{inv['id']:>4}  {inv['state']:<8} expires {inv['expires_at']:%Y-%m-%d %H:%M}Z  {inv['email'] or '(any e-mail)'}  {inv['note'] or ''}")
        elif args.command == "list-feedback":
            from app.feedback.service import feedback_dir, printable, read_entries
            for e in read_entries():
                shot = "  [screenshot]" if any(feedback_dir().glob(f"{e['id']}.*")) else ""
                head = f"{e['id']}  {e['at'][:16]}Z  {e['kind']:<5} {e['app']} {e['app_version']} ({e['platform']})  user {e['user']}{shot}"
                print(printable(head) + "\n    " + printable(str(e['message'])[:400]))   # old entries may hold control characters
        elif args.command == "revoke-invite":
            service.revoke_invite(db, args.id)
            print("Invite revoked.")
        elif args.command == "unlock-account":
            service.unlock_account(db, args.email)
            print("Sign-in lockout cleared.")
        elif args.command == "export-account":
            from pathlib import Path
            from app.ops import account_portability as portability
            r = portability.export_account(db, args.email, Path(args.out))
            print(f"Exported {sum(r.rows.values())} rows from {len(r.rows)} tables and {r.photos} photo file(s) to {r.directory}")
        elif args.command == "delete-account":
            from app.ops import account_portability as portability
            r = portability.delete_account(db, args.email, confirm_email=args.confirm_email, dry_run=args.dry_run)
            verb = "Would delete" if r.dry_run else "Deleted"
            print(f"{verb} {sum(r.rows.values())} rows in {len(r.rows)} tables and {r.photos} photo file(s), plus the account and its sessions.")
        elif args.command == "revoke-all-sessions":
            print(f"Ended {revoke_all_sessions()} session(s).")
    except AppError as exc:
        details = "; ".join(e.get("message", "") for e in (exc.errors or []))
        print(f"error: {exc.code}: {exc.detail} {details}".strip(), file=sys.stderr)
        return 1
    finally:
        db.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

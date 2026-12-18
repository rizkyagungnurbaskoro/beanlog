"""Typed adapters for the PostgreSQL identity functions. No SQL from callers."""

from datetime import datetime
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.db.ownership import new_public_id
from app.identity import passwords, tokens
from app.identity.models import AuthSession, UserAccount


if TYPE_CHECKING:
    from app.identity.service import IssuedTokens, Principal


def candidate(db: Session, email: str | None, password: str) -> str | None:
    challenge = db.scalar(select(func.public.bl_challenge(email)))
    db.rollback()  # no connection or lock held during Argon2
    return passwords.derive_candidate(challenge, password)


def issue(db: Session, *, refresh: str | None = None, email: str | None = None, proof: str | None = None,
          rehash: str | None = None, client_key: str | None = None, client: str | None = None,
          label: str | None = None) -> "IssuedTokens | None":
    from app.identity.service import IssuedTokens, logger

    cfg = get_settings()
    access = tokens.new_token(tokens.ACCESS_PREFIX)
    child = tokens.new_token(tokens.REFRESH_PREFIX)
    args = (access, child, cfg.access_token_ttl_s, cfg.refresh_idle_ttl_s)
    if refresh is None:
        call = func.public.bl_login(email, proof, rehash, client_key, client, label or None,
                                    UUID(new_public_id()), *args, cfg.session_absolute_ttl_s)
    else:
        call = func.public.bl_refresh(refresh, *args)
    row = db.scalar(select(call))
    if not row:
        return None
    if row.get("reuse"):
        logger.warning("refresh token reuse detected; session revoked")
        return None  # caller commits the revocation before raising
    session = AuthSession(client=row["client"], last_seen_at=datetime.fromisoformat(row["last_seen_at"]))
    return IssuedTokens(session, access, child, datetime.fromisoformat(row["access_expires_at"]),
                        datetime.fromisoformat(row["refresh_expires_at"]))


def authenticate(db: Session, token: str) -> "Principal":
    from app.identity.service import Principal, access_expired, session_invalid

    row = db.scalar(select(func.public.bl_principal(token)))
    if not row:
        raise session_invalid()
    if row.get("expired"):
        raise access_expired()
    for key in ("account_created", "created_at", "expires_at", "last_seen_at"):
        row[key] = datetime.fromisoformat(row[key])
    return Principal(**row, access_token=token)


def sessions(db: Session, token: str) -> list[AuthSession]:
    rows = db.scalar(select(func.public.bl_sessions(token))) or []
    for row in rows:
        for key in ("created_at", "expires_at", "last_seen_at"):
            row[key] = datetime.fromisoformat(row[key])
    return [AuthSession(**row) for row in rows]


def revoke(db: Session, token: str, action: str, target: str | None = None) -> bool:
    return bool(db.scalar(select(func.public.bl_revoke(token, action, UUID(target) if target else None))))


def register(db: Session, code: str, email: str, password: str, label: str | None) -> UserAccount | None:
    from app.core.errors import ConflictError, DomainValidationError
    from app.identity.service import _field_error, normalise_email

    try:
        key = normalise_email(email)[1]
    except DomainValidationError:
        key = None
    if db.scalar(select(func.public.bl_register(code, None, key, None, None, None, None))) != "valid":
        return None
    display, key = normalise_email(email)
    problem = passwords.policy_problem(password, key)
    if problem:
        raise _field_error("password", problem, "Choose a longer, less common password (at least 12 characters).")
    pid = new_public_id()
    result = db.scalar(select(func.public.bl_register(
        code, display, key, label or None, passwords.hash_password(password), UUID(pid), UUID(new_public_id()))))
    if result == "taken":
        raise ConflictError("account_unavailable", "An account cannot be created with this email.")
    if result != "created":
        return None
    return UserAccount(public_id=pid, email=display, display_name=label or None)

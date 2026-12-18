"""Accounts, sessions, refresh rotation, throttling and invites (ADR-10).

Every function takes an *identity* session: a plain session that is never bound to a
workspace (identity tables are not workspace-owned). Use cases that change counters,
rotate tokens or create accounts run inside ``write_transaction`` so concurrent
requests serialise on SQLite's write lock.

Nothing here logs an email address, password, token or token digest.
"""

from __future__ import annotations

import logging
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Optional

from sqlalchemy import func, select, update
from sqlalchemy.orm import Session

from app.core import clock
from app.core.config import get_settings
from app.core.errors import AppError, ConflictError, DomainValidationError
from app.db.session import is_postgresql, write_transaction
from app.identity import passwords, postgresql as pg, tokens
from app.identity.models import (
    AuthEvent,
    AuthRefreshToken,
    AuthSession,
    AuthThrottle,
    RecoveryToken,
    RegistrationInvite,
    UserAccount,
    Workspace,
    WorkspaceMembership,
)

logger = logging.getLogger(__name__)

THROTTLE_WINDOW = timedelta(minutes=15)
LOGIN_ACCOUNT_LIMIT = 5
LOGIN_CLIENT_LIMIT = 30
REGISTER_CLIENT_LIMIT = 10
RECOVERY_CLIENT_LIMIT = 10
RECOVERY_TTL = timedelta(hours=1)
MAX_RECOVERY_TTL = timedelta(hours=4)
REFRESH_GRACE = timedelta(seconds=30)
INVITE_TTL = timedelta(days=7)
MAX_EMAIL = 254
_EMAIL = re.compile(r"[^@\s]{1,64}@[^@\s.]+(\.[^@\s.]+)+")


# --- errors -------------------------------------------------------------------


class AuthError(AppError):
    status_code = 401

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail, code=code, headers={"WWW-Authenticate": "Bearer"})


def invalid_credentials() -> AuthError:
    return AuthError("invalid_credentials", "The email or password is incorrect.")


def session_invalid() -> AuthError:
    return AuthError("session_invalid", "Your session has ended. Sign in again.")


def access_expired() -> AuthError:
    return AuthError("access_expired", "Your access token has expired; refresh the session.")


def not_authenticated() -> AuthError:
    return AuthError("not_authenticated", "Sign in to continue.")


class TooManyAttempts(AppError):
    status_code = 429
    code = "too_many_attempts"

    def __init__(self, retry_after_s: int) -> None:
        super().__init__(
            "Too many attempts. Try again later.",
            headers={"Retry-After": str(max(1, retry_after_s))},
        )


class Forbidden(AppError):
    status_code = 403

    def __init__(self, code: str, detail: str) -> None:
        super().__init__(detail, code=code)


def _field_error(field: str, code: str, message: str) -> DomainValidationError:
    return DomainValidationError([{"in": "body", "field": field, "code": code, "message": message}])


# --- emails -------------------------------------------------------------------


def normalise_email(raw: str) -> tuple[str, str]:
    """(display form, normalised identifier). Raises 422 ``email_invalid``."""
    display = unicodedata.normalize("NFKC", raw).strip()
    normalised = display.lower()
    if len(normalised) > MAX_EMAIL or _EMAIL.fullmatch(normalised) is None:
        raise _field_error("email", "email_invalid", "Enter a valid email address.")
    return display, normalised


# --- audit and throttling -----------------------------------------------------


def _audit(db: Session, event_type: str, user_id: Optional[int] = None, session_id: Optional[int] = None) -> None:
    db.add(AuthEvent(event_type=event_type, user_id=user_id, session_id=session_id, created_at=clock.utcnow()))


def _throttle_key(value: str) -> str:
    return tokens.digest(value)


def _retry_after(db: Session, scope: str, key: str, now: datetime) -> Optional[int]:
    if is_postgresql(db):
        return db.scalar(select(func.public.bl_budget(scope, _throttle_key(key), False)))
    row = db.get(AuthThrottle, (scope, _throttle_key(key)))
    if row is not None and row.locked_until is not None and row.locked_until > now:
        return int((row.locked_until - now).total_seconds()) + 1
    return None


def _fail(db: Session, scope: str, key: str, limit: int, now: datetime) -> None:
    if is_postgresql(db):
        db.scalar(select(func.public.bl_budget(scope, _throttle_key(key), True)))
        return
    pk = (scope, _throttle_key(key))
    row = db.get(AuthThrottle, pk)
    if row is None:
        row = AuthThrottle(scope=scope, key_hash=pk[1], window_started_at=now, failures=0)
        db.add(row)
    elif row.window_started_at + THROTTLE_WINDOW <= now and (row.locked_until is None or row.locked_until <= now):
        row.window_started_at, row.failures, row.locked_until = now, 0, None
    row.failures += 1
    if row.failures >= limit:
        row.locked_until = now + THROTTLE_WINDOW


def _refund(db: Session, scope: str, key: str) -> None:
    """Undo one pre-counted attempt that turned out to succeed (never below zero,
    never lifts an existing lock)."""
    row = db.get(AuthThrottle, (scope, _throttle_key(key)))
    if row is not None and row.failures > 0 and row.locked_until is None:
        row.failures -= 1


def _clear(db: Session, scope: str, key: str) -> None:
    row = db.get(AuthThrottle, (scope, _throttle_key(key)))
    if row is not None:
        db.delete(row)


# --- accounts -----------------------------------------------------------------


def _new_account(db: Session, email: str, password: str, display_name: Optional[str]) -> UserAccount:
    display, normalised = normalise_email(email)
    problem = passwords.policy_problem(password, normalised)
    if problem is not None:
        raise _field_error("password", problem, "Choose a longer, less common password (at least 12 characters).")
    if db.scalar(select(UserAccount.id).where(UserAccount.email_normalized == normalised)) is not None:
        raise ConflictError("account_unavailable", "An account cannot be created with this email.")
    now = clock.utcnow()
    user = UserAccount(
        email=display, email_normalized=normalised, display_name=(display_name or None),
        password_hash=passwords.hash_password(password), password_changed_at=now,
        created_at=now, updated_at=now,
    )  # fmt: skip
    db.add(user)
    db.flush()
    return user


def _own(db: Session, user: UserAccount, workspace: Workspace) -> None:
    db.add(WorkspaceMembership(workspace_id=workspace.id, user_id=user.id, role="owner", created_at=clock.utcnow()))


def create_account(db: Session, email: str, password: str, display_name: Optional[str] = None) -> UserAccount:
    """New account with a new, empty personal workspace (operator CLI and invites)."""
    with write_transaction(db):
        user = _new_account(db, email, password, display_name)
        workspace = Workspace(name="Personal workspace", kind="personal", legacy_unclaimed=False, created_at=clock.utcnow())
        db.add(workspace)
        db.flush()
        _own(db, user, workspace)
        _audit(db, "account_created", user.id)
    return user


def claim_legacy(db: Session, email: str, password: str, display_name: Optional[str] = None) -> UserAccount:
    """Attach the migration's unclaimed legacy workspace to a NEW account. Operator only."""
    with write_transaction(db):
        workspace = db.scalar(select(Workspace).where(Workspace.legacy_unclaimed.is_(True)))
        if workspace is None:
            raise ConflictError("no_legacy_workspace", "There is no unclaimed legacy workspace.")
        user = _new_account(db, email, password, display_name)
        workspace.legacy_unclaimed = False
        _own(db, user, workspace)
        _audit(db, "legacy_claimed", user.id)
    return user


def reset_password(db: Session, email: str, password: str) -> None:
    """Operator recovery: set a new password and end every session of the account."""
    with write_transaction(db):
        _, normalised = normalise_email(email)
        user = db.scalar(select(UserAccount).where(UserAccount.email_normalized == normalised))
        if user is None:
            raise ConflictError("account_not_found", "No such account.")
        problem = passwords.policy_problem(password, normalised)
        if problem is not None:
            raise _field_error("password", problem, "Choose a longer, less common password.")
        now = clock.utcnow()
        user.password_hash, user.password_changed_at = passwords.hash_password(password), now
        _revoke_all(db, user.id, "operator", now)
        _audit(db, "password_reset_by_operator", user.id)


def issue_recovery(db: Session, email: str, ttl: timedelta = RECOVERY_TTL) -> str:
    """Operator: issue a single-use recovery token for one account (shown once by the CLI).

    Older unused tokens of the account stop working. No e-mail is sent: the operator verifies
    the person out of band and hands the token over."""
    if not timedelta(minutes=1) <= ttl <= MAX_RECOVERY_TTL:
        raise _field_error("ttl", "ttl_invalid", "A recovery token lives between 1 minute and 4 hours.")
    with write_transaction(db):
        _, normalised = normalise_email(email)
        user = db.scalar(select(UserAccount).where(UserAccount.email_normalized == normalised))
        if user is None:
            raise ConflictError("account_not_found", "No such account.")
        if user.disabled_at is not None:
            raise ConflictError("account_disabled", "The account is disabled.")
        now = clock.utcnow()
        for old in db.scalars(select(RecoveryToken).where(RecoveryToken.user_id == user.id, RecoveryToken.used_at.is_(None))):
            old.expires_at = min(old.expires_at, now)
        token = tokens.new_token(tokens.RECOVERY_PREFIX)
        db.add(RecoveryToken(user_id=user.id, token_hash=tokens.digest(token), created_at=now, expires_at=now + ttl))
        _audit(db, "recovery_issued_by_operator", user.id)
    return token


def redeem_recovery(db: Session, *, token: str, new_password: str, client_addr: str) -> None:
    """Public: spend a recovery token and set the password. Generic ``403 recovery_invalid`` for
    every unusable token; throttled per client address. The token survives a weak password."""
    now = clock.utcnow()
    failed: Optional[AppError] = None
    with write_transaction(db):
        retry = _retry_after(db, "recovery_client", client_addr, now)
        if retry is not None:
            raise TooManyAttempts(retry)
        if is_postgresql(db):
            key = None
            if tokens.well_formed(token, tokens.RECOVERY_PREFIX):
                key = db.scalar(select(func.public.bl_recover(token, None)))
            if key:
                problem = passwords.policy_problem(new_password, key)
                if problem:
                    raise _field_error("new_password", problem, "Choose a longer, less common password (at least 12 characters).")
                if db.scalar(select(func.public.bl_recover(token, passwords.hash_password(new_password)))):
                    return
            _fail(db, "recovery_client", client_addr, RECOVERY_CLIENT_LIMIT, now)
            failed = Forbidden("recovery_invalid", "This recovery token is not valid.")
        else:
            row = None
            if tokens.well_formed(token, tokens.RECOVERY_PREFIX):
                row = db.scalar(select(RecoveryToken).where(RecoveryToken.token_hash == tokens.digest(token)))
            user = db.get(UserAccount, row.user_id) if row is not None else None
            if row is None or user is None or row.used_at is not None or row.expires_at <= now or user.disabled_at is not None:
                _fail(db, "recovery_client", client_addr, RECOVERY_CLIENT_LIMIT, now)
                failed = Forbidden("recovery_invalid", "This recovery token is not valid.")
            else:
                problem = passwords.policy_problem(new_password, user.email_normalized)
                if problem is not None:
                    failed = _field_error("new_password", problem, "Choose a longer, less common password (at least 12 characters).")
                else:
                    row.used_at = now
                    user.password_hash, user.password_changed_at = passwords.hash_password(new_password), now
                    _revoke_all(db, user.id, "password_changed", now)
                    _clear(db, "login_account", user.email_normalized)
                    _audit(db, "password_recovered", user.id)
    if failed is not None:
        raise failed


def disable_account(db: Session, email: str) -> None:
    """Operator: block sign-in and end every session; the workspace data is kept."""
    with write_transaction(db):
        _, normalised = normalise_email(email)
        user = db.scalar(select(UserAccount).where(UserAccount.email_normalized == normalised))
        if user is None:
            raise ConflictError("account_not_found", "No such account.")
        now = clock.utcnow()
        user.disabled_at = user.disabled_at or now
        _revoke_all(db, user.id, "operator", now)
        _audit(db, "account_disabled_by_operator", user.id)


# --- invites ------------------------------------------------------------------


def create_invite(
    db: Session, note: Optional[str] = None, ttl: timedelta = INVITE_TTL, email: Optional[str] = None
) -> str:
    """Return a single-use invite code; only its digest is stored. With ``email`` the invite can
    only be accepted by that address (``None``: any address, the pre-Phase-8A behaviour)."""
    code = tokens.new_token(tokens.INVITE_PREFIX)
    now = clock.utcnow()
    bound = normalise_email(email)[1] if email is not None else None
    with write_transaction(db):
        db.add(RegistrationInvite(
            code_hash=tokens.digest(code), note=note, created_at=now, expires_at=now + ttl, email_normalized=bound,
        ))
        _audit(db, "invite_created")
    return code


def list_invites(db: Session) -> list[dict]:
    """Operator: every invite with its state (never the code, which is stored only as a digest)."""
    now = clock.utcnow()
    out = []
    for inv in db.scalars(select(RegistrationInvite).order_by(RegistrationInvite.id)).all():
        state = "used" if inv.used_at else ("revoked" if (inv.note or "").startswith(REVOKED) else ("expired" if inv.expires_at <= now else "open"))
        out.append({
            "id": inv.id, "state": state, "note": inv.note, "created_at": inv.created_at,
            "expires_at": inv.expires_at, "email": inv.email_normalized,
        })
    return out


REVOKED = "[revoked] "


def revoke_invite(db: Session, invite_id: int) -> None:
    """Operator: make an unused invite worthless now. A used invite cannot be revoked."""
    with write_transaction(db):
        inv = db.get(RegistrationInvite, invite_id)
        if inv is None:
            raise ConflictError("invite_not_found", "No such invite.")
        if inv.used_at is not None:
            raise ConflictError("invite_used", "This invite was already used.")
        now = clock.utcnow()
        inv.expires_at = min(inv.expires_at, now)
        if not (inv.note or "").startswith(REVOKED):
            inv.note = REVOKED + (inv.note or "")
        _audit(db, "invite_revoked")


def unlock_account(db: Session, email: str) -> None:
    """Operator: clear the sign-in lockout of one account (an attacker can lock a known e-mail)."""
    with write_transaction(db):
        _, normalised = normalise_email(email)
        row = db.get(AuthThrottle, ("login_account", _throttle_key(normalised)))
        if row is not None:
            db.delete(row)
        _audit(db, "account_unlocked_by_operator")


def register(db: Session, *, email: str, password: str, invite_code: str, display_name: Optional[str], client_addr: str) -> UserAccount:
    if get_settings().registration != "invite":
        raise Forbidden("registration_closed", "Registration is closed.")
    now = clock.utcnow()
    failed: Optional[AppError] = None
    with write_transaction(db):
        retry = _retry_after(db, "register_client", client_addr, now)
        if retry is not None:
            raise TooManyAttempts(retry)
        if is_postgresql(db):
            try:
                registered = (pg.register(db, invite_code, email, password, display_name)
                              if tokens.well_formed(invite_code, tokens.INVITE_PREFIX) else None)
                if registered is not None:
                    return registered
                failed = Forbidden("invite_invalid", "This invite code is not valid.")
            except ConflictError as exc:
                failed = exc
            _fail(db, "register_client", client_addr, REGISTER_CLIENT_LIMIT, now)
        else:
            invite = None
            if tokens.well_formed(invite_code, tokens.INVITE_PREFIX):
                invite = db.scalar(select(RegistrationInvite).where(RegistrationInvite.code_hash == tokens.digest(invite_code)))
            bound_elsewhere = False
            if invite is not None and invite.email_normalized is not None:
                try:
                    bound_elsewhere = normalise_email(email)[1] != invite.email_normalized
                except DomainValidationError:
                    bound_elsewhere = True
            if invite is None or invite.used_at is not None or invite.expires_at <= now or bound_elsewhere:
                _fail(db, "register_client", client_addr, REGISTER_CLIENT_LIMIT, now)
                failed = Forbidden("invite_invalid", "This invite code is not valid.")
            else:
                try:
                    user = _new_account(db, email, password, display_name)
                except ConflictError as exc:
                    # an existing email: counts against the client like a bad invite, so an
                    # invite holder cannot probe many addresses (the invite stays unused)
                    _fail(db, "register_client", client_addr, REGISTER_CLIENT_LIMIT, now)
                    failed = exc
            if failed is None and invite is not None:
                workspace = Workspace(name="Personal workspace", kind="personal", legacy_unclaimed=False, created_at=now)
                db.add(workspace)
                db.flush()
                _own(db, user, workspace)
                invite.used_at, invite.used_by_user_id = now, user.id
                _audit(db, "account_registered", user.id)
    if failed is not None:
        raise failed
    return user


# --- sessions -----------------------------------------------------------------


@dataclass(frozen=True)
class Principal:
    user_id: int
    user_public_id: str
    email: str
    display_name: Optional[str]
    workspace_id: int
    workspace_public_id: str
    workspace_name: str
    session_id: int
    session_public_id: str
    client: str
    access_token: str = field(default="", repr=False, compare=False)
    account_created: Optional[datetime] = None
    device_label: Optional[str] = None
    created_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None


@dataclass(frozen=True)
class IssuedTokens:
    session: AuthSession
    access_token: str
    refresh_token: str
    access_expires_at: datetime
    refresh_expires_at: datetime


def _owned_workspace(db: Session, user_id: int) -> Optional[Workspace]:
    return db.scalar(
        select(Workspace)
        .join(WorkspaceMembership, WorkspaceMembership.workspace_id == Workspace.id)
        .where(WorkspaceMembership.user_id == user_id, WorkspaceMembership.role == "owner")
    )


def _issue(db: Session, session: AuthSession, now: datetime, previous: Optional[AuthRefreshToken] = None) -> IssuedTokens:
    s = get_settings()
    access = tokens.new_token(tokens.ACCESS_PREFIX)
    refresh = tokens.new_token(tokens.REFRESH_PREFIX)
    access_exp = min(now + timedelta(seconds=s.access_token_ttl_s), session.expires_at)
    refresh_exp = min(now + timedelta(seconds=s.refresh_idle_ttl_s), session.expires_at)
    session.previous_access_token_hash = session.access_token_hash
    session.access_token_hash = tokens.digest(access)
    session.access_expires_at = access_exp
    session.last_seen_at = now
    row = AuthRefreshToken(
        session_id=session.id, token_hash=tokens.digest(refresh), created_at=now,
        expires_at=refresh_exp, parent_id=previous.id if previous is not None else None,
    )  # fmt: skip
    db.add(row)
    db.flush()
    return IssuedTokens(session, access, refresh, access_exp, refresh_exp)


def _commit_login_attempt(db: Session, email: str | None, proof: str | None) -> None:
    """Reserve this PostgreSQL guess before any verifier can compare it."""
    with write_transaction(db):
        retry = db.scalar(select(func.public.bl_login_attempt(email, tokens.digest(proof or ""))))
    if retry is not None:
        raise TooManyAttempts(retry)


def login(db: Session, *, email: str, password: str, client: str, device_label: Optional[str], client_addr: str) -> IssuedTokens:
    """Generic 401 for every credential failure; 429 while throttled."""
    now = clock.utcnow()
    try:
        _, normalised = normalise_email(email)
    except DomainValidationError:
        normalised = None
    account_key = normalised or "invalid"
    scopes = (("login_account", account_key), ("login_client", client_addr))

    def check_limits() -> None:
        for scope, key in scopes:
            if (retry := _retry_after(db, scope, key, now)) is not None:
                raise TooManyAttempts(retry)

    if is_postgresql(db):
        # Avoid Argon2 when locked. The reservation rechecks the shared account
        # budget atomically. Recheck the HTTP source under the verification lock.
        with write_transaction(db):
            check_limits()
        proof = pg.candidate(db, normalised, password)
        rehash = passwords.hash_password(password) if proof and passwords.needs_rehash(proof) else None
        _commit_login_attempt(db, normalised, proof)
        with write_transaction(db):
            retry = _retry_after(db, "login_client", client_addr, now)
            if retry is not None:
                raise TooManyAttempts(retry)
            result = pg.issue(db, email=normalised, proof=proof, rehash=rehash,
                              client_key=_throttle_key(client_addr), client=client, label=device_label)
            if result is None:
                # Only failed HTTP logins charge the source.
                _fail(db, "login_client", client_addr, LOGIN_CLIENT_LIMIT, now)
        if result is None:
            raise invalid_credentials()
        return result
    # Count the attempt *before* the slow verify, in its own short write transaction, so
    # a parallel burst cannot run more guesses than the limit; success refunds it.
    with write_transaction(db):
        for scope, key in scopes:
            retry = _retry_after(db, scope, key, now)
            if retry is not None:
                break
        else:
            _fail(db, "login_account", account_key, LOGIN_ACCOUNT_LIMIT, now)
            _fail(db, "login_client", client_addr, LOGIN_CLIENT_LIMIT, now)
    if retry is not None:
        raise TooManyAttempts(retry)
    user = None
    if normalised is not None:
        user = db.scalar(select(UserAccount).where(UserAccount.email_normalized == normalised))
    ok = passwords.verify_password(user.password_hash if user else None, password)
    workspace = _owned_workspace(db, user.id) if (ok and user is not None) else None
    ok = ok and user is not None and user.disabled_at is None and workspace is not None
    db.rollback()  # end the read transaction before taking the write lock

    with write_transaction(db):
        if not ok:
            _audit(db, "login_failed", user.id if user else None)  # attempt already counted
        else:
            assert user is not None and workspace is not None
            user = db.get(UserAccount, user.id)
            assert user is not None
            if passwords.needs_rehash(user.password_hash):
                user.password_hash = passwords.hash_password(password)
            _clear(db, "login_account", account_key)
            _refund(db, "login_client", client_addr)
            settings = get_settings()
            session = AuthSession(
                user_id=user.id, workspace_id=workspace.id, client=client,
                device_label=(device_label or None), access_expires_at=now,
                expires_at=now + timedelta(seconds=settings.session_absolute_ttl_s),
                created_at=now, last_seen_at=now,
            )  # fmt: skip
            db.add(session)
            db.flush()
            issued = _issue(db, session, now)
            _audit(db, "login_succeeded", user.id, session.id)
    if not ok:
        raise invalid_credentials()
    return issued


def _session_usable(db: Session, session: AuthSession, now: datetime) -> bool:
    if session.revoked_at is not None or session.expires_at <= now:
        return False
    user = db.get(UserAccount, session.user_id)
    if user is None or user.disabled_at is not None:
        return False
    member = db.scalar(
        select(WorkspaceMembership.id).where(
            WorkspaceMembership.workspace_id == session.workspace_id,
            WorkspaceMembership.user_id == session.user_id,
        )
    )
    return member is not None


def refresh(db: Session, refresh_token: str) -> IssuedTokens:
    """Rotate under the write lock.

    * Unused token: mark it used, retire its unused siblings, issue a child.
    * Used token presented again within ``REFRESH_GRACE`` of its use: issue another
      child (a sibling of the first) without retiring anything. Covers a lost response
      and two tabs refreshing at once, whatever order their cookies land in; whichever
      sibling is used first retires the rest.
    * Used token outside the grace period, or a sibling retired by another child's use:
      reuse. The whole session is revoked.
    """
    if not tokens.well_formed(refresh_token, tokens.REFRESH_PREFIX):
        raise session_invalid()
    if is_postgresql(db):
        with write_transaction(db):
            result = pg.issue(db, refresh=refresh_token)
        if result is None:
            raise session_invalid()
        return result
    now = clock.utcnow()
    revoked = False
    issued: Optional[IssuedTokens] = None
    with write_transaction(db):
        row = db.scalar(select(AuthRefreshToken).where(AuthRefreshToken.token_hash == tokens.digest(refresh_token)))
        session = db.get(AuthSession, row.session_id) if row is not None else None
        if row is None or session is None or not _session_usable(db, session, now):
            pass
        elif row.used_at is None:
            if row.expires_at > now:
                row.used_at = now
                siblings = db.scalars(
                    select(AuthRefreshToken).where(
                        AuthRefreshToken.session_id == row.session_id,
                        AuthRefreshToken.parent_id.is_(row.parent_id) if row.parent_id is None
                        else AuthRefreshToken.parent_id == row.parent_id,
                        AuthRefreshToken.id != row.id,
                        AuthRefreshToken.used_at.is_(None),
                    )
                ).all()
                for sibling in siblings:
                    # retired, not used: expired at once, so presenting it later is reuse
                    # (the grace branch requires an unexpired token), never a grace re-issue
                    sibling.used_at, sibling.expires_at = now, now
                issued = _issue(db, session, now, previous=row)
        elif now - row.used_at <= REFRESH_GRACE and row.expires_at > now:
            issued = _issue(db, session, now, previous=row)
            _audit(db, "refresh_grace_reissue", session.user_id, session.id)
        else:
            _revoke(db, session, "reuse_detected", now)
            _audit(db, "refresh_reuse_detected", session.user_id, session.id)
            revoked = True
    if issued is None:
        if revoked:
            logger.warning("refresh token reuse detected; session revoked")
        raise session_invalid()
    return issued


def authenticate_access(db: Session, access_token: str) -> Principal:
    """Resolve an access token to a principal: one read joining the session, the
    account (not disabled) and a live membership of the session's workspace. The
    membership and account state are checked on every request; the workspace id on
    the session row is only a cached choice, never trusted alone."""
    if not tokens.well_formed(access_token, tokens.ACCESS_PREFIX):
        raise session_invalid()
    if is_postgresql(db):
        return pg.authenticate(db, access_token)
    now = clock.utcnow()
    digest = tokens.digest(access_token)
    row = db.execute(
        select(AuthSession, UserAccount, Workspace)
        .join(UserAccount, UserAccount.id == AuthSession.user_id)
        .join(Workspace, Workspace.id == AuthSession.workspace_id)
        .join(
            WorkspaceMembership,
            (WorkspaceMembership.workspace_id == AuthSession.workspace_id)
            & (WorkspaceMembership.user_id == AuthSession.user_id),
        )
        .where(AuthSession.access_token_hash == digest)
    ).first()
    if row is None:
        superseded = db.scalar(
            select(AuthSession.id).where(
                AuthSession.previous_access_token_hash == digest,
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now,
            )
        )
        raise access_expired() if superseded is not None else session_invalid()
    session, user, workspace = row
    if session.revoked_at is not None or session.expires_at <= now or user.disabled_at is not None:
        raise session_invalid()
    if session.access_expires_at <= now:
        raise access_expired()
    return Principal(
        user_id=user.id, user_public_id=user.public_id, email=user.email, display_name=user.display_name,
        workspace_id=workspace.id, workspace_public_id=workspace.public_id, workspace_name=workspace.name,
        session_id=session.id, session_public_id=session.public_id, client=session.client,
    )  # fmt: skip


def _revoke(db: Session, session: AuthSession, reason: str, now: datetime) -> None:
    if session.revoked_at is None:
        session.revoked_at, session.revoke_reason = now, reason
        session.access_token_hash = None


def _revoke_all(db: Session, user_id: int, reason: str, now: datetime, keep: Optional[int] = None) -> None:
    sessions = db.scalars(
        select(AuthSession).where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
    ).all()
    for s in sessions:
        if s.id != keep:
            _revoke(db, s, reason, now)


def logout(db: Session, principal: Principal) -> None:
    if is_postgresql(db):
        with write_transaction(db):
            pg.revoke(db, principal.access_token, "logout")
        return
    with write_transaction(db):
        session = db.get(AuthSession, principal.session_id)
        if session is not None:
            _revoke(db, session, "logout", clock.utcnow())
            _audit(db, "logout", principal.user_id, principal.session_id)


def logout_with_refresh(db: Session, refresh_token: str) -> None:
    """Sign-out when the access token has already expired: the refresh cookie
    identifies the device session. Unknown tokens are ignored (idempotent)."""
    if not tokens.well_formed(refresh_token, tokens.REFRESH_PREFIX):
        return
    if is_postgresql(db):
        with write_transaction(db):
            pg.revoke(db, refresh_token, "refresh_logout")
        return
    with write_transaction(db):
        row = db.scalar(select(AuthRefreshToken).where(AuthRefreshToken.token_hash == tokens.digest(refresh_token)))
        session = db.get(AuthSession, row.session_id) if row is not None else None
        if session is not None and session.revoked_at is None:
            _revoke(db, session, "logout", clock.utcnow())
            _audit(db, "logout", session.user_id, session.id)


def logout_all(db: Session, principal: Principal) -> None:
    if is_postgresql(db):
        with write_transaction(db):
            pg.revoke(db, principal.access_token, "logout_all")
        return
    with write_transaction(db):
        _revoke_all(db, principal.user_id, "logout_all", clock.utcnow())
        _audit(db, "logout_all", principal.user_id, principal.session_id)


def list_sessions(db: Session, principal: Principal) -> list[AuthSession]:
    if is_postgresql(db):
        return pg.sessions(db, principal.access_token)
    now = clock.utcnow()
    return list(
        db.scalars(
            select(AuthSession)
            .where(AuthSession.user_id == principal.user_id, AuthSession.revoked_at.is_(None), AuthSession.expires_at > now)
            .order_by(AuthSession.last_seen_at.desc(), AuthSession.id.desc())
        )
    )


def revoke_device(db: Session, principal: Principal, session_public_id: str) -> None:
    """Revoke one of the caller's own sessions. Another user's id is "not found"."""
    import uuid

    from app.core.errors import NotFoundError

    try:  # canonical lowercase form: both backends match it, and PostgreSQL's uuid
        public_id = str(uuid.UUID(session_public_id))  # cast never sees a malformed value
    except ValueError:
        raise NotFoundError("Session") from None
    with write_transaction(db):
        if is_postgresql(db):
            if not pg.revoke(db, principal.access_token, "device_revoked", public_id):
                raise NotFoundError("Session")
            return
        session = db.scalar(
            select(AuthSession).where(
                AuthSession.public_id == public_id, AuthSession.user_id == principal.user_id
            )
        )
        if session is None or session.revoked_at is not None:
            raise NotFoundError("Session")
        _revoke(db, session, "device_revoked", clock.utcnow())
        _audit(db, "session_revoked", principal.user_id, session.id)


def verify_current_password(db: Session, principal: Principal, password: str, field: str,
                            *, replacement: str | None = None) -> None:
    """Re-authentication for sensitive actions: shares the sign-in budget.
    ``429`` while throttled; ``422 password_incorrect`` on field ``field`` when wrong.
    Leaves the session without an open transaction."""
    now = clock.utcnow()
    if is_postgresql(db):
        account_key = normalise_email(principal.email)[1]
    else:
        user = db.get(UserAccount, principal.user_id)
        account_key = user.email_normalized if user is not None else "invalid"
        db.rollback()
    with write_transaction(db):
        retry = _retry_after(db, "login_account", account_key, now)
        if retry is None and not is_postgresql(db):
            _fail(db, "login_account", account_key, LOGIN_ACCOUNT_LIMIT, now)
    if retry is not None:
        raise TooManyAttempts(retry)
    if is_postgresql(db):
        proof = pg.candidate(db, account_key, password)
        # Change the password in the verification call so a single-use proof
        # never needs to be replayed. Preserve current-password error precedence.
        problem = passwords.policy_problem(replacement, account_key) if replacement is not None else None
        new_hash = passwords.hash_password(replacement) if replacement is not None and not problem else None
        _commit_login_attempt(db, account_key, proof)
        with write_transaction(db):
            ok = db.scalar(select(func.public.bl_password(principal.access_token, proof, new_hash)))
        if not ok:
            raise _field_error(field, "password_incorrect", "The password is incorrect.")
        if problem:
            raise _field_error("new_password", problem, "Choose a longer, less common password (at least 12 characters).")
        db.info["principal"] = principal
        return
    user = db.get(UserAccount, principal.user_id)
    ok = user is not None and user.disabled_at is None and passwords.verify_password(user.password_hash, password)
    db.rollback()
    if not ok:
        raise _field_error(field, "password_incorrect", "The password is incorrect.")


def charge_budget(db: Session, scope: str, key: str, limit: int) -> None:
    """Count one use of a per-key budget (fixed 15-minute window); ``429`` once ``limit`` uses
    were made. For expensive authenticated reads such as the data export."""
    now = clock.utcnow()
    if is_postgresql(db):
        with write_transaction(db):
            retry = db.scalar(select(func.public.bl_budget(scope, _throttle_key(key), True, limit)))
        if retry is not None:
            raise TooManyAttempts(retry)
        return
    with write_transaction(db):
        retry = _retry_after(db, scope, key, now)
        if retry is None:
            _fail(db, scope, key, limit + 1, now)  # locks on the use AFTER the limit-th
            row = db.get(AuthThrottle, (scope, _throttle_key(key)))
            if row is not None and row.failures > limit:
                retry = int((row.locked_until - now).total_seconds()) + 1 if row.locked_until else 1
    if retry is not None:
        raise TooManyAttempts(retry)


def change_password(db: Session, principal: Principal, current: str, new: str) -> None:
    """Requires the current password; ends every other session of the account."""
    now = clock.utcnow()
    if is_postgresql(db):
        verify_current_password(db, principal, current, "current_password", replacement=new)
        return
    verify_current_password(db, principal, current, "current_password")
    with write_transaction(db):
        user = db.get(UserAccount, principal.user_id)
        assert user is not None
        problem = passwords.policy_problem(new, user.email_normalized)
        if problem is not None:
            raise _field_error("new_password", problem, "Choose a longer, less common password (at least 12 characters).")
        user.password_hash, user.password_changed_at = passwords.hash_password(new), now
        _revoke_all(db, user.id, "password_changed", now, keep=principal.session_id)
        _clear(db, "login_account", user.email_normalized)
        _audit(db, "password_changed", user.id, principal.session_id)


def revoke_expired_access(db: Session) -> int:  # pragma: no cover - operator housekeeping
    """Clear access digests of expired sessions (housekeeping; not required for safety)."""
    now = clock.utcnow()
    with write_transaction(db):
        result = db.execute(
            update(AuthSession).where(AuthSession.expires_at <= now, AuthSession.access_token_hash.is_not(None)).values(access_token_hash=None)
        )
    return int(result.rowcount or 0)  # type: ignore[attr-defined]

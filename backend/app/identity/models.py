"""Accounts, workspaces, memberships, device sessions and auth bookkeeping (ADR-10).

None of these tables is workspace-owned: they are what workspace ownership is derived
from. Token columns hold SHA-256 hex digests, never the tokens themselves.
"""

from datetime import datetime
from typing import Optional

from sqlalchemy import CheckConstraint, ForeignKey, Index, Integer, String, Text, UniqueConstraint, text
from sqlalchemy.orm import Mapped, mapped_column

from app.core.clock import utcnow
from app.db.base import Base
from app.db.ownership import new_public_id
from app.db.types import IdInteger, PublicId, UTCDateTime

_HASH = "typeof({c})='text' AND length({c})=64"


class UserAccount(Base):
    __tablename__ = "user_account"
    __table_args__ = (
        CheckConstraint(
            "typeof(email_normalized)='text' AND email_normalized = lower(email_normalized) "
            "AND length(email_normalized) BETWEEN 3 AND 254",
            name="email_normalized_form",
        ),
        CheckConstraint("password_hash LIKE '$argon2id$%'", name="password_hash_argon2id"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    public_id: Mapped[str] = mapped_column(PublicId(), nullable=False, unique=True, default=new_public_id)
    email: Mapped[str] = mapped_column(String, nullable=False)
    email_normalized: Mapped[str] = mapped_column(String, nullable=False, unique=True)
    display_name: Mapped[Optional[str]] = mapped_column(String)
    password_hash: Mapped[str] = mapped_column(String, nullable=False)
    password_changed_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    disabled_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow, onupdate=utcnow)


class Workspace(Base):
    __tablename__ = "workspace"
    __table_args__ = (
        CheckConstraint("kind IN ('personal')", name="kind_values"),
        CheckConstraint("typeof(legacy_unclaimed)='integer' AND legacy_unclaimed IN (0,1)", name="legacy_flag"),
        Index("uq_workspace_one_legacy", "legacy_unclaimed", unique=True, sqlite_where=text("legacy_unclaimed = 1")),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    public_id: Mapped[str] = mapped_column(PublicId(), nullable=False, unique=True, default=new_public_id)
    name: Mapped[str] = mapped_column(String, nullable=False)
    kind: Mapped[str] = mapped_column(String, nullable=False, default="personal")
    legacy_unclaimed: Mapped[bool] = mapped_column(nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class WorkspaceMembership(Base):
    __tablename__ = "workspace_membership"
    __table_args__ = (
        CheckConstraint("role IN ('owner')", name="role_values"),
        UniqueConstraint("workspace_id", "user_id"),
        # One private workspace per account, one owner per workspace (Phase 7A).
        Index("uq_membership_one_owned_workspace", "user_id", unique=True, sqlite_where=text("role = 'owner'")),
        Index("uq_membership_one_owner", "workspace_id", unique=True, sqlite_where=text("role = 'owner'")),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=False)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="RESTRICT"), nullable=False, index=True)
    role: Mapped[str] = mapped_column(String, nullable=False, default="owner")
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)


class AuthSession(Base):
    """One signed-in device. Revoking it ends its access and refresh tokens."""

    __tablename__ = "auth_session"
    __table_args__ = (
        CheckConstraint("client IN ('web','mobile')", name="client_values"),
        CheckConstraint(
            "revoke_reason IS NULL OR revoke_reason IN "
            "('logout','logout_all','reuse_detected','password_changed','device_revoked','operator')",
            name="revoke_reason_values",
        ),
        CheckConstraint("(revoked_at IS NULL) = (revoke_reason IS NULL)", name="revoked_pair"),
        CheckConstraint(f"access_token_hash IS NULL OR ({_HASH.format(c='access_token_hash')})", name="access_hash_form"),
        CheckConstraint("device_label IS NULL OR length(device_label) <= 100", name="device_label_length"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    public_id: Mapped[str] = mapped_column(PublicId(), nullable=False, unique=True, default=new_public_id)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="RESTRICT"), nullable=False, index=True)
    workspace_id: Mapped[int] = mapped_column(ForeignKey("workspace.id", ondelete="RESTRICT"), nullable=False)
    client: Mapped[str] = mapped_column(String, nullable=False)
    device_label: Mapped[Optional[str]] = mapped_column(String)
    access_token_hash: Mapped[Optional[str]] = mapped_column(String(64), unique=True)
    previous_access_token_hash: Mapped[Optional[str]] = mapped_column(String(64), index=True)
    access_expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    last_seen_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    revoked_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    revoke_reason: Mapped[Optional[str]] = mapped_column(String)


class AuthRefreshToken(Base):
    """Rotating refresh token. ``used_at`` set = rotated; presenting it again is reuse."""

    __tablename__ = "auth_refresh_token"
    __table_args__ = (
        CheckConstraint(_HASH.format(c="token_hash"), name="token_hash_form"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    session_id: Mapped[int] = mapped_column(ForeignKey("auth_session.id", ondelete="CASCADE"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    # Rotation tree: every token but the first has a parent. Rotating a token retires
    # its unused siblings; a grace re-issue adds a sibling without retiring anything.
    parent_id: Mapped[Optional[int]] = mapped_column(ForeignKey("auth_refresh_token.id", ondelete="CASCADE"), index=True)


class AuthThrottle(Base):
    """Failure counters per (scope, hashed key) in fixed windows; persisted so a
    restart does not reset them."""

    __tablename__ = "auth_throttle"
    __table_args__ = (CheckConstraint(_HASH.format(c="key_hash"), name="key_hash_form"),)

    scope: Mapped[str] = mapped_column(String, primary_key=True)
    key_hash: Mapped[str] = mapped_column(String(64), primary_key=True)
    window_started_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    failures: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    locked_until: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)


class RegistrationInvite(Base):
    __tablename__ = "registration_invite"
    __table_args__ = (
        CheckConstraint(_HASH.format(c="code_hash"), name="code_hash_form"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    code_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    note: Mapped[Optional[str]] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)
    used_by_user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("user_account.id", ondelete="RESTRICT"))
    # The normalised e-mail the invite is bound to; NULL (invites created before Phase 8A) = any.
    email_normalized: Mapped[Optional[str]] = mapped_column(String)


class RecoveryToken(Base):
    """Operator-issued, expiring, single-use password recovery (only the digest is stored)."""

    __tablename__ = "recovery_token"
    __table_args__ = (
        CheckConstraint(_HASH.format(c="token_hash"), name="token_hash_form"),
        {"sqlite_autoincrement": True},
    )

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("user_account.id", ondelete="RESTRICT"), nullable=False, index=True)
    token_hash: Mapped[str] = mapped_column(String(64), nullable=False, unique=True)
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)
    expires_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False)
    used_at: Mapped[Optional[datetime]] = mapped_column(UTCDateTime)


class AuthEvent(Base):
    """Security audit trail: event types and ids only (no emails, tokens or passwords)."""

    __tablename__ = "auth_event"
    __table_args__ = ({"sqlite_autoincrement": True},)

    id: Mapped[int] = mapped_column(IdInteger, primary_key=True)
    event_type: Mapped[str] = mapped_column(String, nullable=False)
    user_id: Mapped[Optional[int]] = mapped_column(ForeignKey("user_account.id", ondelete="SET NULL"), index=True)
    session_id: Mapped[Optional[int]] = mapped_column(ForeignKey("auth_session.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(UTCDateTime, nullable=False, default=utcnow)

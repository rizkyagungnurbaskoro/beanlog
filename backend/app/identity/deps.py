"""FastAPI dependencies: the verified principal and the workspace-bound session.

Identity is resolved in its OWN short session, closed before the route's session is
created, so the route's first database access is still its own (``write_transaction``
needs ``BEGIN IMMEDIATE`` first) and identity reads never share a transaction with
product data. The workspace comes only from the verified session's membership.
"""

from collections.abc import Iterator
from typing import Annotated, Optional

from fastapi import Depends, Request
from sqlalchemy.orm import Session

from app.db.ownership import bind_workspace
from app.db.session import get_session_factory
from app.identity import service
from app.identity.service import Principal

ACCESS_COOKIE = "beanlog_at"
REFRESH_COOKIE = "beanlog_rt"
PRINCIPAL_KEY = "principal"


def bearer_token(request: Request) -> Optional[str]:
    header = request.headers.get("authorization")
    if header is None:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "bearer" or not value.strip():
        raise service.session_invalid()
    return value.strip()


def presented_access_token(request: Request) -> Optional[str]:
    """Bearer header wins (native clients); otherwise the HttpOnly cookie."""
    return bearer_token(request) or request.cookies.get(ACCESS_COOKIE)


def identity_session() -> Iterator[Session]:
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def get_principal(request: Request) -> Principal:
    token = presented_access_token(request)
    if token is None:
        raise service.not_authenticated()
    db = get_session_factory()()
    try:
        principal = service.authenticate_access(db, token)
    finally:
        db.close()
    request.state.principal = principal
    return principal


def get_workspace_db(principal: Annotated[Principal, Depends(get_principal)]) -> Iterator[Session]:
    """Request session bound to the caller's workspace. Never commits by itself."""
    session = get_session_factory()()
    bind_workspace(session, principal.workspace_id)
    session.info[PRINCIPAL_KEY] = principal
    try:
        yield session
    finally:
        session.close()


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
WorkspaceDB = Annotated[Session, Depends(get_workspace_db)]
IdentityDB = Annotated[Session, Depends(identity_session)]

"""/api/v1/auth: sign-in, refresh, sign-out, devices, password, invite registration.

Browser clients (``client: "web"``) receive tokens only as HttpOnly cookies; native
clients (``client: "mobile"``) receive them in the body and send ``Authorization:
Bearer``. Responses are never cached (``no-store`` from the API middleware).
"""

from datetime import datetime
from typing import Annotated, Literal, Optional

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from app.core.config import get_settings
from app.identity import service
from app.identity.deps import ACCESS_COOKIE, REFRESH_COOKIE, CurrentPrincipal, IdentityDB, presented_access_token
from app.identity.service import IssuedTokens, Principal

router = APIRouter(prefix="/api/v1/auth", tags=["auth"])

Client = Literal["web", "mobile"]


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class LoginRequest(_Strict):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    client: Client = "web"
    device_label: Optional[str] = Field(default=None, max_length=100)


class RefreshRequest(_Strict):
    refresh_token: Optional[str] = Field(default=None, max_length=200)


class RegisterRequest(_Strict):
    email: str = Field(min_length=1, max_length=320)
    password: str = Field(min_length=1, max_length=1024)
    invite_code: str = Field(min_length=1, max_length=200)
    display_name: Optional[str] = Field(default=None, max_length=100)


class RecoveryRedeem(_Strict):
    token: str = Field(min_length=1, max_length=200)
    new_password: str = Field(min_length=1, max_length=1024)


class PasswordChange(_Strict):
    current_password: str = Field(min_length=1, max_length=1024)
    new_password: str = Field(min_length=1, max_length=1024)


class AccountRead(BaseModel):
    public_id: str
    email: str
    display_name: Optional[str]


class WorkspaceRead(BaseModel):
    public_id: str
    name: str
    role: Literal["owner"] = "owner"


class SessionRead(BaseModel):
    public_id: str
    client: Client
    device_label: Optional[str] = None
    created_at: Optional[datetime] = None
    last_seen_at: Optional[datetime] = None
    expires_at: Optional[datetime] = None
    current: bool = False


class AuthState(BaseModel):
    account: AccountRead
    workspace: WorkspaceRead
    session: SessionRead


class TokenResult(AuthState):
    """``access_token``/``refresh_token`` are present only for ``client: "mobile"``."""

    access_expires_at: datetime
    refresh_expires_at: datetime
    token_type: Optional[Literal["Bearer"]] = None
    access_token: Optional[str] = None
    refresh_token: Optional[str] = None


class AuthConfig(BaseModel):
    registration: Literal["closed", "invite"]
    password_min_length: int


def _client_addr(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def _set_cookies(response: Response, issued: IssuedTokens) -> None:
    secure = get_settings().secure_cookies
    max_age = max(1, int((issued.refresh_expires_at - issued.session.last_seen_at).total_seconds()))
    # The access cookie outlives its token on purpose: an expired token is still sent,
    # so the API can answer ``access_expired`` (refresh) instead of "not signed in".
    response.set_cookie(ACCESS_COOKIE, issued.access_token, max_age=max_age, path="/api", httponly=True, secure=secure, samesite="strict")
    response.set_cookie(REFRESH_COOKIE, issued.refresh_token, max_age=max_age, path="/api/v1/auth", httponly=True, secure=secure, samesite="strict")


def _clear_cookies(response: Response) -> None:
    secure = get_settings().secure_cookies
    response.delete_cookie(ACCESS_COOKIE, path="/api", httponly=True, secure=secure, samesite="strict")
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth", httponly=True, secure=secure, samesite="strict")


def _state_from(db: IdentityDB, principal: Principal) -> AuthState:
    from app.identity.models import AuthSession

    s = principal if principal.access_token else db.get(AuthSession, principal.session_id)
    return AuthState(
        account=AccountRead(public_id=principal.user_public_id, email=principal.email, display_name=principal.display_name),
        workspace=WorkspaceRead(public_id=principal.workspace_public_id, name=principal.workspace_name),
        session=SessionRead(
            public_id=principal.session_public_id, client=principal.client,  # type: ignore[arg-type]
            device_label=s.device_label if s else None, created_at=s.created_at if s else None,
            last_seen_at=s.last_seen_at if s else None, expires_at=s.expires_at if s else None, current=True,
        ),
    )  # fmt: skip


def _token_result(db: IdentityDB, issued: IssuedTokens, response: Response) -> TokenResult:
    principal = service.authenticate_access(db, issued.access_token)
    state = _state_from(db, principal)
    result = TokenResult(**state.model_dump(), access_expires_at=issued.access_expires_at, refresh_expires_at=issued.refresh_expires_at)
    if issued.session.client == "mobile":
        result.token_type, result.access_token, result.refresh_token = "Bearer", issued.access_token, issued.refresh_token
    else:
        _set_cookies(response, issued)
    return result


@router.get("/config", response_model=AuthConfig)
def auth_config() -> AuthConfig:
    from app.identity.passwords import MIN_LENGTH

    return AuthConfig(registration=get_settings().registration, password_min_length=MIN_LENGTH)


@router.post("/login", response_model=TokenResult, response_model_exclude_none=True)
def login(data: LoginRequest, request: Request, response: Response, db: IdentityDB) -> TokenResult:
    issued = service.login(
        db, email=data.email, password=data.password, client=data.client,
        device_label=data.device_label, client_addr=_client_addr(request),
    )  # fmt: skip
    return _token_result(db, issued, response)


@router.post("/refresh", response_model=TokenResult, response_model_exclude_none=True)
def refresh(request: Request, response: Response, db: IdentityDB, data: Optional[RefreshRequest] = None) -> TokenResult:
    token = (data.refresh_token if data else None) or request.cookies.get(REFRESH_COOKIE)
    if token is None:
        raise service.not_authenticated()
    try:
        issued = service.refresh(db, token)
    except service.AuthError:
        _clear_cookies(response)
        raise
    return _token_result(db, issued, response)


@router.post("/logout", status_code=204)
def logout(request: Request, db: IdentityDB, data: Optional[RefreshRequest] = None) -> Response:
    """Ends this device's session. Works with an expired access token (the refresh
    token identifies the session) and is idempotent."""
    response = Response(status_code=204)
    token = presented_access_token(request)
    principal = None
    if token is not None:
        try:
            principal = service.authenticate_access(db, token)
        except service.AuthError:
            principal = None
        db.rollback()
    if principal is not None:
        service.logout(db, principal)
    else:
        refresh_token = (data.refresh_token if data else None) or request.cookies.get(REFRESH_COOKIE)
        if refresh_token:
            service.logout_with_refresh(db, refresh_token)
    _clear_cookies(response)
    return response


@router.post("/logout-all", status_code=204)
def logout_all(principal: CurrentPrincipal, db: IdentityDB) -> Response:
    service.logout_all(db, principal)
    response = Response(status_code=204)
    _clear_cookies(response)
    return response


@router.get("/session", response_model=AuthState)
def current_session(principal: CurrentPrincipal, db: IdentityDB) -> AuthState:
    return _state_from(db, principal)


@router.get("/sessions", response_model=list[SessionRead])
def sessions(principal: CurrentPrincipal, db: IdentityDB) -> list[SessionRead]:
    return [
        SessionRead(
            public_id=s.public_id, client=s.client, device_label=s.device_label,  # type: ignore[arg-type]
            created_at=s.created_at, last_seen_at=s.last_seen_at, expires_at=s.expires_at,
            current=s.id == principal.session_id,
        )
        for s in service.list_sessions(db, principal)
    ]  # fmt: skip


@router.delete("/sessions/{session_public_id}", status_code=204)
def revoke_session(
    session_public_id: Annotated[str, Path(min_length=36, max_length=36)], principal: CurrentPrincipal, db: IdentityDB
) -> Response:
    service.revoke_device(db, principal, session_public_id)
    return Response(status_code=204)


@router.post("/password", status_code=204)
def change_password(data: PasswordChange, principal: CurrentPrincipal, db: IdentityDB) -> Response:
    service.change_password(db, principal, data.current_password, data.new_password)
    return Response(status_code=204)


@router.post("/register", response_model=AccountRead, status_code=201)
def register(data: RegisterRequest, request: Request, db: IdentityDB) -> AccountRead:
    user = service.register(
        db, email=data.email, password=data.password, invite_code=data.invite_code,
        display_name=data.display_name, client_addr=_client_addr(request),
    )  # fmt: skip
    return AccountRead(public_id=user.public_id, email=user.email, display_name=user.display_name)


@router.post("/recovery/redeem", status_code=204)
def redeem_recovery(data: RecoveryRedeem, request: Request, db: IdentityDB) -> Response:
    """Spend an operator-issued recovery token: new password, every session ended, lockout cleared."""
    service.redeem_recovery(db, token=data.token, new_password=data.new_password, client_addr=_client_addr(request))
    response = Response(status_code=204)
    _clear_cookies(response)
    return response

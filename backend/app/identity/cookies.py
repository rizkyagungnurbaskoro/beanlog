"""Removing the browser's session cookies; used by every route that ends a session."""

from fastapi import Response

from app.core.config import get_settings
from app.identity.deps import ACCESS_COOKIE, REFRESH_COOKIE


def clear_cookies(response: Response) -> None:
    secure = get_settings().secure_cookies
    response.delete_cookie(ACCESS_COOKIE, path="/api", httponly=True, secure=secure, samesite="strict")
    response.delete_cookie(REFRESH_COOKIE, path="/api/v1/auth", httponly=True, secure=secure, samesite="strict")

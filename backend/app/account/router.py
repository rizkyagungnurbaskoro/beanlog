"""/api/v1/account: delete my account (App Store 5.1.1(v)) and export my data.

Both act on the verified caller only: the workspace comes from the session, never from the
request. Business logic lives in ``app.ops.account_portability`` and ``app.identity.service``.
"""

import tempfile
import threading
from typing import Iterator

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.account.export import ExportRefused, write_export
from app.identity import service
from app.identity.deps import CurrentPrincipal, IdentityDB, WorkspaceDB, presented_access_token
from app.identity.models import UserAccount
from app.ops import account_portability as portability

router = APIRouter(prefix="/api/v1/account", tags=["account"])

EXPORT_LIMIT = 3   # per account and 15 minutes
MAX_CONCURRENT_EXPORTS = 2   # on the whole server: an export reads every row and file of one workspace
# Both are checked against the bytes actually written, see app.account.export.
MAX_EXPORT_JSON_BYTES = 32 * 1024 * 1024   # the JSON text, alone or inside a zip
MAX_ZIP_BYTES = 200 * 1024 * 1024
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_EXPORTS)


class DeleteAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=1024)


@router.delete("", status_code=204)
def delete_account(data: DeleteAccountRequest, principal: CurrentPrincipal, db: IdentityDB) -> Response:
    """Re-authenticate, then permanently delete the account, its workspace data, photo files and sessions."""
    from app.identity.router import _clear_cookies

    service.verify_current_password(db, principal, data.password, "password")
    if principal.access_token:
        email = service.normalise_email(principal.email)[1]
    else:
        user = db.get(UserAccount, principal.user_id)
        email = user.email_normalized if user is not None else ""
    db.rollback()
    portability.purge_account(db, principal.user_id, principal.workspace_id, email, principal.user_public_id)
    response = Response(status_code=204)
    _clear_cookies(response)
    return response


def _chunks(handle, release, size: int = 1 << 16) -> Iterator[bytes]:
    """Stream the spooled zip; the file is closed (and so deleted) and the slot freed however the stream
    ends: completion, a client that disconnects (the generator is closed) or an error."""
    try:
        while block := handle.read(size):
            yield block
    finally:
        handle.close()
        release()


class _ExportResponse(StreamingResponse):
    """Streams the finished file and keeps the export slot until delivery ends, so there are never more
    files on disk than slots. Both are given back even if the client left before the first block."""

    def __init__(self, spool, **kwargs) -> None:
        self._spool, self._release = spool, _slots.release
        super().__init__(_chunks(spool, release=self._free), **kwargs)

    def _free(self) -> None:
        release, self._release = self._release, None
        if release is not None:
            release()

    async def __call__(self, scope, receive, send) -> None:
        try:
            await super().__call__(scope, receive, send)
        finally:
            self._spool.close()
            self._free()


@router.get("/export")
def export_account(
    request: Request, principal: CurrentPrincipal, identity: IdentityDB, db: WorkspaceDB,
    format: str = Query(default="json", pattern="^(json|zip)$"),
) -> Response:
    """The caller's data as JSON, or as a zip with the photo files."""
    site = request.headers.get("sec-fetch-site")   # a cross-site page must not be able to trigger a full export
    if site is not None and site not in ("same-origin", "none"):
        raise ExportRefused(403, "cross_site_request", "Cross-site requests are not allowed.")
    service.charge_budget(identity, "export_account", str(principal.user_id), EXPORT_LIMIT)
    if not _slots.acquire(blocking=False):
        raise ExportRefused(503, "export_busy", "Other exports are running; try again in a minute.", 60)
    keep_slot = False
    try:
        spool = tempfile.TemporaryFile()
        try:
            write_export(spool, db, principal, access_token=presented_access_token(request), format=format,
                         json_limit=MAX_EXPORT_JSON_BYTES, zip_limit=MAX_ZIP_BYTES)
            size = spool.tell()
            spool.seek(0)
        except BaseException:
            spool.close()
            raise
        headers = {"Cache-Control": "no-store", "Content-Disposition": f'attachment; filename="beanlog-export.{format}"'}
        if format == "json":
            headers["Content-Length"] = str(size)
        response = _ExportResponse(spool, media_type=f"application/{format}", headers=headers)
        keep_slot = True   # the response gives it back
        return response
    finally:
        if not keep_slot:
            _slots.release()

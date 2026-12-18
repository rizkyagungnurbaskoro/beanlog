"""/api/v1/account: delete my account (App Store 5.1.1(v)) and export my data.

Both act on the verified caller only: the workspace comes from the session, never from the
request. Business logic lives in ``app.ops.account_portability`` and ``app.identity.service``.
"""

import json
import tempfile
import threading
import zipfile
from typing import Iterator

from fastapi import APIRouter, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.core.errors import AppError
from app.identity import service
from app.identity.deps import CurrentPrincipal, IdentityDB, WorkspaceDB
from app.identity.models import UserAccount
from app.ops import account_portability as portability
from app.feedback.router import feedback_dir
from app.photos import storage

router = APIRouter(prefix="/api/v1/account", tags=["account"])

EXPORT_LIMIT = 3   # per account and 15 minutes
MAX_CONCURRENT_EXPORTS = 2   # on the whole server: an export reads every row and file of one workspace
MAX_ZIP_BYTES = 200 * 1024 * 1024
_slots = threading.BoundedSemaphore(MAX_CONCURRENT_EXPORTS)


class ExportRefused(AppError):
    def __init__(self, status: int, code: str, detail: str, retry_after: int | None = None) -> None:
        self.status_code = status
        super().__init__(detail, code=code, headers={"Retry-After": str(retry_after)} if retry_after else None)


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
        document, _ = portability.export_document(
            db, workspace_id=principal.workspace_id, email=principal.email,
            display_name=principal.display_name, created_at=principal.account_created or _account_created(identity, principal.user_id),
            user_public_id=principal.user_public_id,
        )
        headers = {"Cache-Control": "no-store"}
        body = json.dumps(document, indent=1, ensure_ascii=False, sort_keys=True)
        if format == "json":
            return Response(
                body, media_type="application/json",
                headers={**headers, "Content-Disposition": 'attachment; filename="beanlog-export.json"'},
            )
        planned = len(body) + sum(p["byte_size"] for p in document["photos"])
        if planned > MAX_ZIP_BYTES:
            raise ExportRefused(413, "export_too_large",
                                "The export is too large for one zip; download the JSON and fetch photos one by one.")
        spool = tempfile.TemporaryFile()
        try:
            with zipfile.ZipFile(spool, "w", zipfile.ZIP_DEFLATED) as archive:
                archive.writestr("export.json", body)
                for photo in document["photos"]:
                    try:
                        archive.write(storage.path_for_key(photo["storage_key"]), f"photos/{photo['storage_key']}", zipfile.ZIP_STORED)
                    except (OSError, ValueError):
                        continue   # a missing file stays listed in the manifest
                for entry in document["feedback"]:
                    for name in entry["screenshot_files"]:
                        archive.write(feedback_dir() / name, f"feedback/{name}", zipfile.ZIP_STORED)
            spool.seek(0, 2)
            if spool.tell() > MAX_ZIP_BYTES:
                raise ExportRefused(413, "export_too_large", "The export is too large for one zip.")
            spool.seek(0)
        except BaseException:
            spool.close()
            raise
        keep_slot = True   # released when the stream ends, is cut off or is garbage collected
        return StreamingResponse(
            _chunks(spool, release=_slots.release), media_type="application/zip",
            headers={**headers, "Content-Disposition": 'attachment; filename="beanlog-export.zip"'},
        )
    finally:
        if not keep_slot:
            _slots.release()


def _account_created(db, user_id: int):
    user = db.get(UserAccount, user_id)
    return user.created_at if user is not None else None

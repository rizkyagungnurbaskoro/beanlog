"""/api/v1/account: delete my account (App Store 5.1.1(v)) and export my data.

Both act on the verified caller only: the workspace comes from the session, never from the
request. Business logic lives in ``app.ops.account_portability`` and ``app.identity.service``.
"""

import json
import tempfile
import zipfile
from typing import Iterator

from fastapi import APIRouter, Query, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from app.identity import service
from app.identity.deps import CurrentPrincipal, IdentityDB, WorkspaceDB
from app.identity.models import UserAccount
from app.ops import account_portability as portability
from app.feedback.router import feedback_dir
from app.photos import storage

router = APIRouter(prefix="/api/v1/account", tags=["account"])

EXPORT_LIMIT = 3   # per account and 15 minutes


class DeleteAccountRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    password: str = Field(min_length=1, max_length=1024)


@router.delete("", status_code=204)
def delete_account(data: DeleteAccountRequest, principal: CurrentPrincipal, db: IdentityDB) -> Response:
    """Re-authenticate, then permanently delete the account, its workspace data, photo files and sessions."""
    from app.identity.router import _clear_cookies

    service.verify_current_password(db, principal, data.password, "password")
    user = db.get(UserAccount, principal.user_id)
    email = user.email_normalized if user is not None else ""
    db.rollback()
    portability.purge_account(db, principal.user_id, principal.workspace_id, email, principal.user_public_id)
    response = Response(status_code=204)
    _clear_cookies(response)
    return response


def _chunks(handle, size: int = 1 << 16) -> Iterator[bytes]:
    try:
        while block := handle.read(size):
            yield block
    finally:
        handle.close()


@router.get("/export")
def export_account(
    principal: CurrentPrincipal, identity: IdentityDB, db: WorkspaceDB,
    format: str = Query(default="json", pattern="^(json|zip)$"),
) -> Response:
    """The caller's data as JSON, or as a zip with the photo files."""
    service.charge_budget(identity, "export_account", str(principal.user_id), EXPORT_LIMIT)
    document, _ = portability.export_document(
        db, workspace_id=principal.workspace_id, email=principal.email,
        display_name=principal.display_name, created_at=_account_created(identity, principal.user_id),
        user_public_id=principal.user_public_id,
    )
    headers = {"Cache-Control": "no-store"}
    if format == "json":
        body = json.dumps(document, indent=1, ensure_ascii=False, sort_keys=True)
        return Response(
            body, media_type="application/json",
            headers={**headers, "Content-Disposition": 'attachment; filename="beanlog-export.json"'},
        )
    spool = tempfile.TemporaryFile()
    with zipfile.ZipFile(spool, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("export.json", json.dumps(document, indent=1, ensure_ascii=False, sort_keys=True))
        for photo in document["photos"]:
            try:
                archive.write(storage.path_for_key(photo["storage_key"]), f"photos/{photo['storage_key']}", zipfile.ZIP_STORED)
            except (OSError, ValueError):
                continue   # a missing file stays listed in the manifest
        for entry in document["feedback"]:
            for name in entry["screenshot_files"]:
                archive.write(feedback_dir() / name, f"feedback/{name}", zipfile.ZIP_STORED)
    spool.seek(0)
    return StreamingResponse(
        _chunks(spool), media_type="application/zip",
        headers={**headers, "Content-Disposition": 'attachment; filename="beanlog-export.zip"'},
    )


def _account_created(db, user_id: int):
    user = db.get(UserAccount, user_id)
    return user.created_at if user is not None else None

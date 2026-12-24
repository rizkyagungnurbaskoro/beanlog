"""Beta feedback: bug reports and suggestions from signed-in users (Phase 8A).

Deliberately small: a feedback entry is one line in ``<data dir>/feedback/feedback.jsonl`` and an
optional screenshot beside it. It holds the user's own text, the app and platform names and the
app version, plus the account's public id so the operator can reply. It never holds a password,
token, record from the user's collection or a device identifier. The operator reads it with
``python -m app.identity.admin list-feedback``. Storage and rules live in ``app.feedback.service``.
"""

from typing import Annotated, Literal

from fastapi import APIRouter, Request
from fastapi import Path as PathParam
from pydantic import AfterValidator, BaseModel, ConfigDict, StringConstraints

from app.feedback import service
from app.identity.deps import CurrentPrincipal
from app.photos.upload import receive_image

router = APIRouter(prefix="/api/v1/feedback", tags=["feedback"])

Version = Annotated[str, StringConstraints(min_length=1, max_length=32, pattern=r"^[0-9A-Za-z.+_-]+$")]
Platform = Annotated[str, StringConstraints(min_length=1, max_length=64, pattern=r"^[0-9A-Za-z .+_()/-]+$")]


class FeedbackIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["bug", "idea", "other"]
    message: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000), AfterValidator(service.no_controls)
    ]
    app: Literal["web", "ios"]
    app_version: Version
    platform: Platform


class FeedbackOut(BaseModel):
    id: str
    screenshot_allowed: bool = True


@router.post("", response_model=FeedbackOut, status_code=201)
def submit(data: FeedbackIn, principal: CurrentPrincipal) -> FeedbackOut:
    return FeedbackOut(id=service.submit(principal.user_public_id, data.model_dump()))


@router.post("/{feedback_id}/screenshot", status_code=204)
async def screenshot(feedback_id: Annotated[str, PathParam(pattern=r"^[0-9a-f]{16}$")], request: Request, principal: CurrentPrincipal) -> None:
    service.require_screenshot_slot(feedback_id, principal.user_public_id)
    async with receive_image(request, None) as upload:   # same checks as photos: type, size, signature, metadata stripped
        service.save_screenshot(feedback_id, upload.path, upload.info.content_type)

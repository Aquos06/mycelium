"""Routing only: the body is WebGateway.chat / feedback / upload / uploaded (service.py)."""

from __future__ import annotations

import asyncio
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Query, Request, Response

from mycelium_sdk.uploads import NAME_MAX, UPLOAD_MAX, Attachment, UploadError

from ..api.deps import Gateway
from ..service import TooMuch, UploadsOff
from .schemas import ChatIn, FeedbackIn, Sent

router = APIRouter()


@router.post("", response_model=Sent, summary="say something to Main on channel web (sense.chat)")
async def chat(req: ChatIn, gw: Gateway) -> Sent:
    try:
        return await gw.chat(req)
    except UploadsOff as e:
        raise HTTPException(400, str(e)) from None
    except TooMuch as e:
        raise HTTPException(413, str(e)) from None
    except UploadError as e:
        raise HTTPException(404, str(e)) from None


@router.post("/feedback", response_model=Sent, summary="answer an out.ask or vote on an out.say (sense.feedback)")
async def feedback(req: FeedbackIn, gw: Gateway) -> Sent:
    return await gw.feedback(req)


@router.post(
    "/uploads",
    response_model=Attachment,
    summary="keep one file to attach to a message: the body is the file itself, its name in ?name=",
)
async def upload(request: Request, gw: Gateway, name: str = Query(min_length=1, max_length=4 * NAME_MAX)) -> Attachment:
    """The raw bytes as the body, not a form: no multipart parser, and the size is checked as it arrives, so a
    file that is too big is refused after UPLOAD_MAX bytes, not after all of it."""
    data = bytearray()
    async for piece in request.stream():
        data.extend(piece)
        if len(data) > UPLOAD_MAX:
            raise HTTPException(413, f"a file can be {UPLOAD_MAX // 1024 // 1024} MB at most")
    try:
        return await asyncio.to_thread(
            gw.upload, name, bytes(data)
        )  # an office file is read into text: not on the loop
    except UploadsOff as e:
        raise HTTPException(400, str(e)) from None
    except UploadError as e:
        raise HTTPException(422, str(e)) from None


@router.get("/uploads/{file_id}", summary="a file that was attached, as it was uploaded")
async def uploaded(file_id: str, gw: Gateway) -> Response:
    try:
        meta, data = gw.uploaded(file_id)
    except UploadsOff as e:
        raise HTTPException(400, str(e)) from None
    except UploadError as e:
        raise HTTPException(404, str(e)) from None
    return Response(
        data,
        media_type=meta.media_type,
        headers={
            # what it is was read from its bytes when it was kept; the browser must not guess again
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f"inline; filename*=UTF-8''{quote(meta.name)}",
            "Cache-Control": "private, max-age=31536000, immutable",  # an id never names other bytes
        },
    )


@router.delete("/uploads/{file_id}", status_code=204, summary="forget a file taken off a message before it was sent")
async def forget(file_id: str, gw: Gateway) -> Response:
    try:
        gw.forget(file_id)
    except UploadsOff as e:
        raise HTTPException(400, str(e)) from None
    except UploadError as e:
        raise HTTPException(404, str(e)) from None
    return Response(status_code=204)

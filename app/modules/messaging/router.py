"""Messaging endpoints (REST) and the chat WebSocket."""

from __future__ import annotations

import asyncio
import json
import time
import uuid

import jwt
from fastapi import (
    APIRouter,
    Depends,
    File,
    Form,
    Query,
    UploadFile,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from app.core import db as db_module
from app.core.db import get_db
from app.core.errors import error_responses
from app.core.ratelimit import rate_limit
from app.core.realtime import pump
from app.core.security import decode_token
from app.modules.identity.deps import CurrentUser
from app.modules.identity.models import AccountStatus, User
from app.modules.messaging import service
from app.modules.messaging.models import Message
from app.modules.messaging.schemas import (
    MessageOut,
    MessagePage,
    PersonOut,
    ReadOut,
    SendIn,
    StartThreadIn,
    StartThreadOut,
    ThreadOut,
    ThreadPage,
    UnreadOut,
)

router = APIRouter(tags=["Messaging"])

# Stops a script flooding someone with messages.
SEND_LIMIT = [Depends(rate_limit("chat-send", 60, 60))]


def _msg(m: Message, me: User) -> MessageOut:
    return MessageOut(
        id=m.id, thread_id=m.thread_id, sender_id=m.sender_id, client_id=m.client_id,
        body=m.body,
        attachment_name=m.attachment_name, attachment_url=service.attachment_url(m),
        read=m.read_at is not None, created_at=m.created_at,
    )  # fmt: skip


@router.post(
    "/threads",
    response_model=StartThreadOut,
    status_code=status.HTTP_201_CREATED,
    summary="Message someone (opens the conversation if it does not exist)",
    description="About a listing, a booking or a tow job (give one id), or nothing. For a "
    "booking or job, `recipient_id` can be left out: it is the other party. Send a "
    "`client_id` so retries never create duplicates.",
    responses=error_responses(400, 404, 409, 422, 429),
    dependencies=SEND_LIMIT,
)
def start_thread(body: StartThreadIn, user: CurrentUser, db: Session = Depends(get_db)):
    thread, message = service.start_thread(
        db, user, body.recipient_id, body.listing_id, body.message, booking_id=body.booking_id,
        job_id=body.job_id, client_id=body.client_id,
    )  # fmt: skip
    return StartThreadOut(thread_id=thread.id, message=_msg(message, user))


@router.get(
    "/threads",
    response_model=ThreadPage,
    summary="My conversations",
    description="Filter by `listing_id`, `booking_id` or `job_id` to find an existing chat.",
)
def list_threads(
    user: CurrentUser,
    limit: int = Query(20, ge=1, le=100),
    cursor: str | None = None,
    listing_id: uuid.UUID | None = None,
    booking_id: uuid.UUID | None = None,
    job_id: uuid.UUID | None = None,
    db: Session = Depends(get_db),
) -> ThreadPage:
    rows, next_cursor = service.list_threads(
        db, user, limit=limit, cursor=cursor, listing_id=listing_id, booking_id=booking_id,
        job_id=job_id,
    )  # fmt: skip
    return ThreadPage(items=[_thread_out(row) for row in rows], next_cursor=next_cursor)


def _thread_out(row: dict) -> ThreadOut:
    thread = row["thread"]
    other = row["other"]
    return ThreadOut(
        id=thread.id,
        other=PersonOut(id=other.id, name=other.display_name),
        listing_id=thread.listing_id,
        listing_title=row["listing_title"],
        booking_id=thread.booking_id,
        job_id=thread.job_id,
        subject_title=row["subject_title"],
        last_message_at=thread.last_message_at,
        last_message_preview=thread.last_message_preview,
        unread=row["unread"],
    )


@router.get(
    "/threads/unread-count",
    response_model=UnreadOut,
    summary="Unread messages in total (for a badge)",
)
def unread(user: CurrentUser, db: Session = Depends(get_db)) -> UnreadOut:
    return UnreadOut(unread=service.unread_total(db, user))


@router.get(
    "/threads/{thread_id}",
    response_model=ThreadOut,
    summary="One of my conversations",
    responses=error_responses(404),
)
def thread(thread_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)):
    item = service.get_thread(db, thread_id, user)
    return _thread_out(service.describe_threads(db, user, [item])[0])


@router.get(
    "/threads/{thread_id}/messages",
    response_model=MessagePage,
    summary="Messages in a conversation (newest first)",
    responses=error_responses(404),
)
def list_messages(
    thread_id: uuid.UUID,
    user: CurrentUser,
    limit: int = Query(30, ge=1, le=100),
    cursor: str | None = None,
    db: Session = Depends(get_db),
) -> MessagePage:
    rows, next_cursor = service.list_messages(db, user, thread_id, limit=limit, cursor=cursor)
    return MessagePage(items=[_msg(m, user) for m in rows], next_cursor=next_cursor)


@router.post(
    "/threads/{thread_id}/messages",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Send a message",
    responses=error_responses(404, 409, 429),
    dependencies=SEND_LIMIT,
)
def send(thread_id: uuid.UUID, body: SendIn, user: CurrentUser, db: Session = Depends(get_db)):
    return _msg(service.send_message(db, user, thread_id, body.body, body.client_id), user)


@router.post(
    "/threads/{thread_id}/attachments",
    response_model=MessageOut,
    status_code=status.HTTP_201_CREATED,
    summary="Send a photo or PDF (up to 8 MB)",
    responses=error_responses(400, 404, 409, 429),
    dependencies=SEND_LIMIT,
)
async def send_attachment(
    thread_id: uuid.UUID,
    user: CurrentUser,
    file: UploadFile = File(...),
    caption: str = Form(""),
    client_id: str | None = Form(None, max_length=64),
    db: Session = Depends(get_db),
):
    message = service.send_attachment(
        db,
        user,
        thread_id,
        file.filename or "file",
        file.content_type or "",
        await file.read(service.ATTACHMENT_MAX + 1),
        caption,
        client_id,
    )
    return _msg(message, user)


@router.post(
    "/threads/{thread_id}/read",
    response_model=ReadOut,
    summary="Mark the other person's messages as read",
    responses=error_responses(404),
)
def mark_read(thread_id: uuid.UUID, user: CurrentUser, db: Session = Depends(get_db)) -> ReadOut:
    return ReadOut(marked=service.mark_read(db, user, thread_id))


# --- WebSocket ---------------------------------------------------------------------------
def _user_for_token(token: str) -> tuple[uuid.UUID, float] | None:
    """Blocking helper (runs in a thread): the user id if the token is valid and active."""
    try:
        claims = decode_token(token, expected_type="access")
        user_id = uuid.UUID(claims["sub"])
        expires = float(claims["exp"])
    except (jwt.PyJWTError, ValueError, KeyError, TypeError):
        return None
    db = db_module.new_session()
    try:
        user = db.get(User, user_id)
        ok = user is not None and user.erased_at is None and user.status != AccountStatus.SUSPENDED
        return (user_id, expires) if ok else None
    finally:
        db.close()


@router.websocket("/ws/events")
@router.websocket("/ws/chat")
async def chat(websocket: WebSocket, token: str = Query("")) -> None:
    """Authenticate in the first frame. Legacy clients may still send a query token."""
    legacy = bool(token)
    if not legacy:
        await websocket.accept()
        try:
            async with asyncio.timeout(5):
                frame = await websocket.receive_text()
            payload = json.loads(frame) if len(frame) <= 8192 else None
            if isinstance(payload, dict) and payload.get("type") == "auth":
                token = payload.get("token", "")
        except WebSocketDisconnect:
            return
        except (TimeoutError, ValueError):
            token = ""
    if not isinstance(token, str) or not token:
        await websocket.close(code=4401)
        return
    session = await run_in_threadpool(_user_for_token, token)
    if session is None:
        await websocket.close(code=status.WS_1008_POLICY_VIOLATION if legacy else 4401)
        return
    user_id, expires = session
    if legacy:
        await websocket.accept()
    try:
        async with asyncio.timeout(max(0, expires - time.time())):
            await pump(
                websocket,
                service.hub,
                user_id,
                first={"type": "ready"},
                heartbeat=None if legacy else 20,
            )
    except TimeoutError:
        await websocket.close(code=4401)

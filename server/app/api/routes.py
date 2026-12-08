"""HTTP API.

Caller side (public, rate-limited):
  POST  /api/calls/offer              WebRTC offer → answer; starts a voice call
  PATCH /api/calls/offer              trickle ICE candidates
  POST  /api/text/sessions            start a text conversation (same agent, no audio: demos, tests, accessibility)
  POST  /api/text/sessions/{id}/turns one caller message → the agent's reply and the live case record
Agent console (bearer token, or ?token= for the event stream):
  GET   /api/console/handovers        queue, newest first
  GET   /api/console/handovers/{id}
  POST  /api/console/handovers/{id}/claim
  GET   /api/console/stream           server-sent events: new and updated handovers
Ops:
  GET   /api/health
"""

from __future__ import annotations

import asyncio
import hmac
import json
import time
from typing import Any

from fastapi import APIRouter, BackgroundTasks, Body, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from loguru import logger
from pydantic import BaseModel, Field

from app.api.limits import SlidingWindowLimiter, client_ip
from app.care.conversation import CareConversation
from app.care.session import CareSession

TEXT_SESSION_TTL_S = 30 * 60
MAX_TEXT_SESSIONS = 500
MAX_TEXT_CHARS = 1000


class TurnIn(BaseModel):
    text: str = Field(min_length=1, max_length=MAX_TEXT_CHARS)


class ClaimIn(BaseModel):
    agent: str = Field(min_length=1, max_length=80)


def _ip(request: Request) -> str | None:
    return client_ip(request, request.app.state.settings.trusted_proxy_hops)


def require_console(request: Request) -> None:
    """Bearer token on the console API. Without CONSOLE_TOKEN (local dev) only localhost may use it."""
    token = request.app.state.settings.console_token.get_secret_value()
    given = request.headers.get("authorization", "").removeprefix("Bearer ").strip() or \
        request.query_params.get("token", "")
    if token:
        if not hmac.compare_digest(given.encode(), token.encode()):
            raise HTTPException(401, "Console token required.")
        return
    host = request.client.host if request.client else ""
    if host not in ("127.0.0.1", "::1", "localhost", "testclient"):
        raise HTTPException(401, "Set CONSOLE_TOKEN to use the console remotely.")


def build_router() -> APIRouter:
    router = APIRouter(prefix="/api")
    offer_limiter = SlidingWindowLimiter(limit=10, window_secs=3600)
    text_limiter = SlidingWindowLimiter(limit=120, window_secs=3600)

    @router.get("/health")
    async def health(request: Request):
        st = request.app.state
        return {"ok": True, "active_calls": st.active_calls, "max_calls": st.settings.max_concurrent_calls}

    # Voice

    @router.post("/calls/offer")
    async def offer(request: Request, background_tasks: BackgroundTasks, raw: Any = Body(...)):
        from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequest

        st = request.app.state
        try:
            body = SmallWebRTCRequest.from_dict(dict(raw))
        except Exception:
            raise HTTPException(400, "Invalid offer.") from None
        if body.pc_id is not None:  # renegotiation of a call we already answered
            if body.pc_id not in st.active_pcs:
                raise HTTPException(404, "Unknown call.")

            async def noop(connection):
                pass

            return await st.webrtc_handler.handle_web_request(request=body, webrtc_connection_callback=noop)

        if (retry := offer_limiter.hit(_ip(request))) is not None:
            raise HTTPException(429, "Too many calls from this address.", headers={"Retry-After": str(retry)})
        if st.active_calls >= st.settings.max_concurrent_calls:
            raise HTTPException(429, "All lines are busy. Please try again in a minute.")
        st.active_calls += 1
        conv = st.new_conversation(CareSession(channel="browser"))
        ctx: dict[str, Any] = {"pc_id": None, "done": False, "connection": None}

        def on_finished(end_reason: str):
            if ctx["done"]:
                return
            ctx["done"] = True
            st.active_pcs.discard(ctx["pc_id"])
            st.active_calls -= 1
            logger.info(f"call {conv.session.id} ended: {end_reason}")

        async def run(connection):
            try:
                await st.run_call(connection=connection, conv=conv, settings=st.settings, kokoro=st.kokoro,
                                  whisper=st.whisper, on_finished=on_finished)
            except Exception:
                logger.exception(f"call {conv.session.id} failed to start")
                on_finished("error")

        async def on_connection(connection):
            ctx["connection"] = connection
            background_tasks.add_task(run, connection)

        try:
            answer = await st.webrtc_handler.handle_web_request(request=body, webrtc_connection_callback=on_connection)
            if not answer or not answer.get("pc_id"):
                raise RuntimeError("WebRTC handler returned without an answer")
            ctx["pc_id"] = answer["pc_id"]
            st.active_pcs.add(answer["pc_id"])
            return answer | {"session_id": conv.session.id}
        except Exception as e:
            logger.exception("could not connect the call")
            if ctx["connection"] is not None:
                await ctx["connection"].disconnect()
            on_finished("error")
            raise HTTPException(500, "Couldn't connect the call.") from e

    @router.patch("/calls/offer")
    async def ice(request: Request, raw: Any = Body(...)):
        from pipecat.transports.smallwebrtc.request_handler import IceCandidate, SmallWebRTCPatchRequest

        try:  # a dataclass: the candidates must be built explicitly, or they stay dicts
            body = SmallWebRTCPatchRequest(pc_id=raw["pc_id"],
                                           candidates=[IceCandidate(**c) for c in raw.get("candidates", [])])
        except (KeyError, TypeError) as e:
            raise HTTPException(400, "Invalid ICE candidate request.") from e
        if body.pc_id not in request.app.state.active_pcs:
            raise HTTPException(404, "Unknown call.")
        await request.app.state.webrtc_handler.handle_patch_request(body)
        return {"status": "success"}

    # Text channel

    def _sessions(request: Request) -> dict[str, tuple[CareConversation, float]]:
        sessions = request.app.state.text_sessions
        now = time.monotonic()
        for sid in [k for k, (_, ts) in sessions.items() if now - ts > TEXT_SESSION_TTL_S]:
            conv, _ = sessions.pop(sid)
            asyncio.create_task(conv.finish("timeout"))
        return sessions

    @router.post("/text/sessions")
    async def start_text(request: Request):
        if (retry := text_limiter.hit(_ip(request))) is not None:
            raise HTTPException(429, "Too many requests.", headers={"Retry-After": str(retry)})
        sessions = _sessions(request)
        if len(sessions) >= MAX_TEXT_SESSIONS:
            raise HTTPException(429, "Too many open conversations.")
        conv = request.app.state.new_conversation(CareSession(channel="text"))
        greeting = conv.greeting()
        await conv.agent_said(greeting)
        sessions[conv.session.id] = (conv, time.monotonic())
        return {"session_id": conv.session.id, "reply": greeting, "case": conv.session.public_view()}

    @router.post("/text/sessions/{sid}/turns")
    async def text_turn(sid: str, body: TurnIn, request: Request):
        if (retry := text_limiter.hit(_ip(request))) is not None:
            raise HTTPException(429, "Too many requests.", headers={"Retry-After": str(retry)})
        sessions = _sessions(request)
        if sid not in sessions:
            raise HTTPException(404, "Conversation not found or expired.")
        conv, _ = sessions[sid]
        if conv.session.status != "active":
            raise HTTPException(409, "This conversation has ended.")
        sessions[sid] = (conv, time.monotonic())
        try:
            reply = await conv.text_turn(body.text)
        except Exception as e:
            logger.exception("text turn failed")
            reply = await conv.fallback(f"model error: {type(e).__name__}")
        ended = conv.session.status != "active" or conv.control.end_requested
        if ended:
            sessions.pop(sid, None)
            await conv.finish("escalated" if conv.session.escalation else "agent_ended")
        return {"reply": reply, "case": conv.session.public_view(), "ended": ended,
                "handover_id": conv.session.handover_id}

    # Agent console

    @router.get("/console/handovers", dependencies=[Depends(require_console)])
    async def list_handovers(request: Request):
        return [h.model_dump() for h in await request.app.state.store.list_handovers()]

    @router.get("/console/handovers/{hid}", dependencies=[Depends(require_console)])
    async def get_handover(hid: str, request: Request):
        h = await request.app.state.store.get_handover(hid)
        if h is None:
            raise HTTPException(404, "Not found.")
        return h.model_dump()

    @router.post("/console/handovers/{hid}/claim", dependencies=[Depends(require_console)])
    async def claim(hid: str, body: ClaimIn, request: Request):
        h = await request.app.state.store.claim_handover(hid, body.agent)
        if h is None:
            raise HTTPException(404, "Not found.")
        return h.model_dump()

    @router.get("/console/stream", dependencies=[Depends(require_console)])
    async def stream(request: Request):
        store = request.app.state.store
        q = store.subscribe()

        async def events():
            try:
                yield "retry: 3000\n\n"
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        event = await asyncio.wait_for(q.get(), timeout=15)
                        yield f"data: {json.dumps(event, default=str)}\n\n"
                    except TimeoutError:
                        yield ": keep-alive\n\n"
            finally:
                store.unsubscribe(q)

        return StreamingResponse(events(), media_type="text/event-stream",
                                 headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})

    return router

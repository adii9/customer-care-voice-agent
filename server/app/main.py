"""Server entry point: `python -m app.main` (or `uvicorn app.main:app` after `build_real_app`)."""

from __future__ import annotations

import sys
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from loguru import logger

from app.api.routes import build_router
from app.care.analyst import claude_classifier
from app.care.conversation import CareConversation, CareDeps
from app.care.handover import claude_summarizer
from app.care.store import Store, make_store
from app.care.systems import EnterpriseSystems
from app.config import Settings, check_startup_config

LOG_FORMAT = "{time:YYYY-MM-DDTHH:mm:ss.SSSZ} {level} {extra} {name}:{function} {message}"


def configure_logging(level: str) -> None:
    logger.remove()
    logger.add(sys.stderr, format=LOG_FORMAT, level=level.upper())


def create_app(*, settings: Settings, store: Store, deps_factory, run_call=None, webrtc_handler=None,
               kokoro=None, whisper=None) -> FastAPI:
    """deps_factory() -> CareDeps for a new conversation (tests inject fake models)."""
    app = FastAPI(title="Customer care voice agent", docs_url="/api/docs", openapi_url="/api/openapi.json")
    app.state.settings = settings
    app.state.store = store
    app.state.kokoro = kokoro
    app.state.whisper = whisper
    app.state.run_call = run_call
    app.state.webrtc_handler = webrtc_handler
    app.state.active_calls = 0
    app.state.active_pcs = set()
    app.state.text_sessions = {}
    app.state.new_conversation = lambda session: CareConversation(session, deps_factory())
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["GET", "POST", "PATCH"],
                       allow_headers=["authorization", "content-type"])

    @app.middleware("http")
    async def security_headers(request, call_next):
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Permissions-Policy", "microphone=(self), camera=()")
        return response

    app.include_router(build_router())
    static = Path(settings.static_dir)
    if static.is_dir():
        app.mount("/assets", StaticFiles(directory=static / "assets"), name="assets")

        @app.get("/")
        async def index():
            return FileResponse(static / "index.html")

        @app.get("/console")
        async def console():
            return FileResponse(static / "console.html")
    return app


def ice_servers(settings: Settings, server_cls) -> list:
    out = []
    for url in settings.webrtc_ice_servers:
        if url.startswith(("turn:", "turns:")) and settings.turn_username:
            out.append(server_cls(urls=url, username=settings.turn_username,
                                  credential=settings.turn_credential.get_secret_value()))
        else:
            out.append(server_cls(urls=url))
    return out


def build_real_app() -> FastAPI:
    settings = Settings()
    configure_logging(settings.log_level)
    check_startup_config(settings)
    from aiortc import RTCIceServer
    from pipecat.transports.smallwebrtc.request_handler import SmallWebRTCRequestHandler

    from app.observability.tracing import make_tracer
    from app.orchestration.model import make_chat_model
    from app.voice.pipeline import run_call
    from app.voice.speech import load_kokoro, load_whisper

    agent_model = make_chat_model(settings, settings.agent_model)
    analyst_model = make_chat_model(settings, settings.analyst_model, max_tokens=300, streaming=False)
    summary_model = make_chat_model(settings, settings.summary_model, max_tokens=700, streaming=False,
                                    timeout=10)
    classify = claude_classifier(analyst_model)
    summarize = claude_summarizer(summary_model)
    store = make_store(settings)
    systems = EnterpriseSystems(settings.enterprise_api_url, token=settings.enterprise_api_token.get_secret_value(),
                                timeout=settings.enterprise_api_timeout_s)
    tracer = make_tracer(settings)  # None unless LANGSMITH_API_KEY is set

    def deps() -> CareDeps:
        return CareDeps(chat_model=agent_model, store=store, classify=classify, summarize=summarize, systems=systems,
                        languages=settings.languages, default_language=settings.default_language, tracer=tracer)

    kokoro = load_kokoro(settings.languages) if settings.tts_provider == "kokoro" else None
    whisper = load_whisper(settings) if settings.stt_provider == "whisper" else None
    return create_app(
        settings=settings, store=store, deps_factory=deps, run_call=run_call, kokoro=kokoro, whisper=whisper,
        webrtc_handler=SmallWebRTCRequestHandler(ice_servers=ice_servers(settings, RTCIceServer) or None),
    )


if __name__ == "__main__":
    import uvicorn

    s = Settings()
    uvicorn.run(build_real_app(), host=s.host, port=s.port, log_level="warning")

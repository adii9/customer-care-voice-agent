"""One voice call: browser audio (WebRTC) → STT (local Whisper or Deepgram) → policy/brain (Claude via LangGraph)
→ TTS (local Kokoro) → browser.

    transport.in → STT → unclear-speech filter → user aggregator (VAD + Smart Turn) → LangGraphBrain
                 → TTS → transport.out → speech watcher → assistant aggregator

The CareConversation plugs in at three points:
- turn notes: the escalation guard's policy notes go on each caller turn the brain sends to Claude;
- turn done: if the guard demanded a handover and the model didn't do it, the pipeline speaks the handover line
  and escalates itself; after any handover the call ends once the line has been spoken;
- transcript events: each final caller/agent turn goes to the case record, the analyst, and the caller's page.
Failure handling: two failed brain turns in a row hand the caller to a person (fallback), and a crash still
publishes the handover so nobody is dropped silently.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable

from loguru import logger
from pipecat.audio.turn.smart_turn.base_smart_turn import SmartTurnParams
from pipecat.audio.turn.smart_turn.local_smart_turn_v3 import LocalSmartTurnAnalyzerV3
from pipecat.audio.vad.silero import SileroVADAnalyzer
from pipecat.frames.frames import BotStoppedSpeakingFrame, Frame, TTSSpeakFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.worker import PipelineParams, PipelineWorker
from pipecat.processors.aggregators.llm_context import LLMContext
from pipecat.processors.aggregators.llm_response_universal import (
    AssistantTurnStoppedMessage,
    LLMContextAggregatorPair,
    LLMUserAggregatorParams,
    UserTurnStoppedMessage,
)
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.base_transport import TransportParams
from pipecat.transports.smallwebrtc.transport import SmallWebRTCTransport
from pipecat.turns.user_turn_strategies import TurnAnalyzerUserTurnStopStrategy, UserTurnStrategies
from pipecat.workers.runner import WorkerRunner

from app.care.conversation import CareConversation
from app.config import Settings
from app.language import phrase
from app.observability.latency import attach_latency_logging
from app.orchestration.brain import LangGraphBrain
from app.voice.filters import UnclearSpeechFilter
from app.voice.speech import make_stt, make_tts

CONNECT_TIMEOUT_SECS = 20  # a peer that never connects must not hold a line forever
BRAIN_FAILURES_BEFORE_FALLBACK = 2
HANDOVER_SPEECH_WAIT_S = 12.0  # longest we wait for the handover line before ending the call anyway
END_OF_TURN_FALLBACK_SECS = 1.5  # Smart Turn ends an "incomplete" turn after this much silence


class SpeechWatcher(FrameProcessor):
    """Counts the times the bot finished speaking, so the call can end right after its last line."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.stops = 0
        self._changed = asyncio.Event()

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if isinstance(frame, BotStoppedSpeakingFrame):
            self.stops += 1
            self._changed.set()
        await self.push_frame(frame, direction)

    async def wait_for_stop_after(self, seen: int, timeout: float) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + timeout
        while self.stops <= seen:
            self._changed.clear()
            remaining = deadline - loop.time()
            if remaining <= 0:
                return False
            try:
                await asyncio.wait_for(self._changed.wait(), remaining)
            except TimeoutError:
                return False
        return True


def build_user_params() -> LLMUserAggregatorParams:
    return LLMUserAggregatorParams(
        vad_analyzer=SileroVADAnalyzer(),
        user_turn_strategies=UserTurnStrategies(stop=[TurnAnalyzerUserTurnStopStrategy(
            turn_analyzer=LocalSmartTurnAnalyzerV3(params=SmartTurnParams(stop_secs=END_OF_TURN_FALLBACK_SECS)))]),
        empty_user_turn=None,  # UnclearSpeechFilter owns "please repeat"
    )


async def run_call(*, connection, conv: CareConversation, settings: Settings, kokoro, whisper=None,
                   on_finished: Callable[[str], None]) -> None:
    with logger.contextualize(call_id=conv.session.id):
        await _run_call(connection=connection, conv=conv, settings=settings, kokoro=kokoro, whisper=whisper,
                        on_finished=on_finished)


async def _run_call(*, connection, conv: CareConversation, settings: Settings, kokoro, whisper,
                    on_finished: Callable[[str], None]) -> None:
    state = {"end_reason": "disconnected", "greeted": False, "ending": False, "brain_failures": 0}
    worker: PipelineWorker | None = None
    speech = SpeechWatcher()

    async def hang_up_after_speech(reason: str, seen: int) -> None:
        state["ending"], state["end_reason"] = True, reason
        await speech.wait_for_stop_after(seen, HANDOVER_SPEECH_WAIT_S)
        await worker.stop_when_done()

    async def on_turn_done():
        if not brain.last_turn_failed:
            state["brain_failures"] = 0
        if state["ending"]:
            return
        if (line := await conv.enforce()) is not None:  # the guard required a handover the model didn't make
            seen = speech.stops
            await worker.queue_frames([TTSSpeakFrame(line)])
            await conv.agent_said(line)
            asyncio.create_task(hang_up_after_speech("escalated", seen))
            return
        if conv.session.escalation is not None:  # the model handed over and has said its line
            asyncio.create_task(hang_up_after_speech("escalated", speech.stops))
            return
        if conv.control.end_requested:
            state["ending"], state["end_reason"] = True, "agent_ended"
            await worker.stop_when_done()

    def on_turn_cancelled():
        # The caller talked over a goodbye: the call goes on.
        if conv.control.end_requested and not state["ending"]:
            conv.control.end_requested = False

    brain = LangGraphBrain(model=conv.deps.chat_model, system_prompt=conv.system_prompt,
                           current_language=conv.language, tools=conv.tools, memory=conv.memory,
                           turn_notes=conv.notes_for_turn, on_turn_done=on_turn_done,
                           on_turn_cancelled=on_turn_cancelled, languages=conv.deps.languages,
                           default_language=conv.deps.default_language, tracing=conv.trace.context)
    stt = make_stt(settings, whisper=whisper)
    tts = make_tts(settings, kokoro=kokoro)
    unclear = UnclearSpeechFilter(current_language=conv.language, on_unclear=conv.unclear_speech)
    transport = SmallWebRTCTransport(webrtc_connection=connection,
                                     params=TransportParams(audio_in_enabled=True, audio_out_enabled=True))
    # Seeded with a user turn so the first Claude request never starts with the assistant greeting.
    context = LLMContext(messages=[{"role": "user", "content": "(caller connected)"}])
    user_agg, assistant_agg = LLMContextAggregatorPair(context, user_params=build_user_params())
    pipeline = Pipeline([transport.input(), stt, unclear, user_agg, brain, tts, transport.output(), speech,
                         assistant_agg])
    worker = PipelineWorker(pipeline, params=PipelineParams(enable_metrics=True))
    attach_latency_logging(worker, call_id=conv.session.id)

    async def send(event: dict):
        await worker.rtvi.send_server_message(event)

    conv.set_event_sink(send)  # case updates and handover notices go to the caller's page

    @worker.rtvi.event_handler("on_client_ready")
    async def on_client_ready(rtvi):
        if not state["greeted"]:
            state["greeted"] = True
            greeting = conv.greeting()
            await worker.queue_frames([TTSSpeakFrame(greeting)])

    @worker.rtvi.event_handler("on_client_message")
    async def on_client_message(rtvi, message):
        if message.type == "hangup":
            state["end_reason"] = "caller_hangup"
            await worker.cancel()

    @user_agg.event_handler("on_user_turn_stopped")
    async def on_user_turn_stopped(aggregator, strategy, message: UserTurnStoppedMessage):
        if message.content:
            await send({"type": "transcript", "role": "user", "text": message.content})
            await conv.caller_said(message.content)

    @assistant_agg.event_handler("on_assistant_turn_stopped")
    async def on_assistant_turn_stopped(aggregator, message: AssistantTurnStoppedMessage):
        if message.content:
            await send({"type": "transcript", "role": "assistant", "text": message.content})
            await conv.agent_said(message.content)

    @worker.event_handler("on_pipeline_error")
    async def on_pipeline_error(w, frame):
        logger.error(f"Pipeline error from {frame.processor}: {frame.error}")
        if frame.processor is not brain or state["ending"]:
            return
        state["brain_failures"] += 1
        if state["brain_failures"] >= BRAIN_FAILURES_BEFORE_FALLBACK:
            line = await conv.fallback(f"the AI failed {state['brain_failures']} turns in a row")
            seen = speech.stops
            await worker.queue_frames([TTSSpeakFrame(line)])
            asyncio.create_task(hang_up_after_speech("escalated", seen))
            return
        await worker.queue_frames([TTSSpeakFrame(phrase("fallback", conv.language()))])

    connected = asyncio.Event()

    @transport.event_handler("on_client_connected")
    async def on_client_connected(t, client):
        connected.set()

    @transport.event_handler("on_client_disconnected")
    async def on_client_disconnected(t, client):
        await worker.cancel()

    async def connect_deadline():
        try:
            await asyncio.wait_for(connected.wait(), CONNECT_TIMEOUT_SECS)
        except TimeoutError:
            logger.warning("client never connected; ending call")
            await worker.cancel()

    async def time_limit():
        await connected.wait()
        await asyncio.sleep(settings.max_call_minutes * 60)
        if state["ending"]:
            return
        # Out of time: nobody is left without a next step.
        if conv.session.escalation is None and conv.session.status == "active":
            await conv.escalate("Call reached the time limit without resolution", "normal", requested_by="policy")
        state["ending"], state["end_reason"] = True, "timeout"
        await worker.queue_frames([TTSSpeakFrame(phrase("goodbye", conv.language()))])
        await worker.stop_when_done()

    timers = [asyncio.create_task(connect_deadline()), asyncio.create_task(time_limit())]
    conv.trace.start()
    try:
        runner = WorkerRunner(handle_sigint=False)
        await runner.add_workers(worker)
        await runner.run()
    except Exception:
        state["end_reason"] = "error"
        logger.exception("call crashed")
        if conv.session.escalation is None and conv.session.caller_turns():
            await conv.fallback("the call crashed")  # the specialist calls back with full context
    finally:
        for t in timers:
            t.cancel()
        conv.set_event_sink(None)
        await conv.finish(state["end_reason"])
        s = conv.session
        conv.trace.end({"end_reason": state["end_reason"], "status": s.status, "caller_turns": len(s.caller_turns()), "handover_id": s.handover_id,
                        "escalation": s.escalation.__dict__ if s.escalation else None,
                        "category": s.assessment.category, "frustration": s.assessment.frustration,
                        "transcript": [f"{t.role}: {t.text}" for t in s.transcript]},
                       error="call crashed" if state["end_reason"] == "error" else None)
        on_finished(state["end_reason"])

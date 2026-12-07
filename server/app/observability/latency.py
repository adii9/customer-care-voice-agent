"""Per-turn latency logging: one structured line per caller turn, with the stage breakdown (shipped to
CloudWatch Logs on AWS, where a metric filter turns turn_latency_ms into a metric and an alarm).

    turn_latency_ms=1840 call_id=12 agent_id=3
    turn_latency_breakdown total_ms=1840 endpointing_wait_ms=200 transcription_ms=610 llm_inference_ms=520 ...
"""

from collections import defaultdict

from loguru import logger
from pipecat.observers.user_bot_latency_observer import LatencyBreakdown, MeasuredFrom, UserBotLatencyObserver


def _ms(seconds: float) -> int:
    return round(seconds * 1000)


def breakdown_ms(breakdown: LatencyBreakdown) -> dict[str, int]:
    """{"total_ms": .., "<stage>_ms": .. (repeated stages summed), "ttfb_<processor>_ms": ..}"""
    by_key: dict[str, float] = defaultdict(float)
    for c in breakdown.contributions:
        by_key[c.key] += c.duration_secs
    out = {"total_ms": _ms(breakdown.total_secs)}
    out |= {f"{key}_ms": _ms(secs) for key, secs in by_key.items()}
    out |= {f"ttfb_{t.processor}_ms": _ms(t.duration_secs) for t in breakdown.ttfb}
    return out


def format_breakdown(breakdown: LatencyBreakdown) -> str:
    return " ".join(f"{key}={ms}" for key, ms in breakdown_ms(breakdown).items())


def attach_latency_logging(worker, *, call_id: str | None, agent_id: str | None = None,
                           on_breakdown=None) -> UserBotLatencyObserver:
    """Add a UserBotLatencyObserver to `worker` (needs PipelineParams(enable_metrics=True) for breakdowns).
    on_breakdown(breakdown) also gets each breakdown (the call trace records it on the turn)."""
    observer = UserBotLatencyObserver()
    ids = f"call_id={call_id} agent_id={agent_id}"

    @observer.event_handler("on_latency_measured")
    async def on_latency_measured(obs, latency_secs: float):
        logger.info(f"turn_latency_ms={_ms(latency_secs)} {ids}")

    @observer.event_handler("on_latency_breakdown")
    async def on_latency_breakdown(obs, breakdown: LatencyBreakdown):
        name = "greeting" if breakdown.measured_from == MeasuredFrom.CLIENT_CONNECTED else "turn"
        logger.info(f"{name}_latency_breakdown {format_breakdown(breakdown)} {ids}")
        if on_breakdown is not None:
            on_breakdown(breakdown)

    @observer.event_handler("on_first_bot_speech_latency")
    async def on_first_bot_speech_latency(obs, latency_secs: float):
        logger.info(f"greeting_latency_ms={_ms(latency_secs)} {ids}")

    worker.add_observer(observer)
    return observer

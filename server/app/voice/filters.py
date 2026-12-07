import unicodedata
from collections.abc import Awaitable, Callable

from loguru import logger
from pipecat.frames.frames import Frame, TranscriptionFrame, TTSSpeakFrame
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.language import phrase

# Phrases Whisper commonly hallucinates on silence or background noise.
_HALLUCINATIONS = {"thanks for watching", "thank you for watching", "subtitles by the amara.org community"}


def is_unclear(text: str) -> bool:
    normalized = text.strip().lower().rstrip(".!?")
    if normalized in _HALLUCINATIONS:
        return True
    # A lone digit is a real answer ("press 1", "5 items").
    if any(unicodedata.category(c) == "Nd" for c in text):
        return False
    # Count letters, marks and digits. Marks matter: Hindi vowel signs (e.g. the "ा" in "हाँ")
    # are category M and are not matched by regex \w.
    return sum(1 for c in text if unicodedata.category(c)[0] in "LMN") < 2


class UnclearSpeechFilter(FrameProcessor):
    def __init__(self, current_language: Callable[[], str], on_unclear: Callable[[], Awaitable[None]] | None = None,
                 **kwargs):
        """current_language: the call's language. on_unclear: told each time we ask the caller to repeat (the
        escalation guard hands over after repeated misunderstandings)."""
        super().__init__(**kwargs)
        self._on_unclear = on_unclear
        self._current_language = current_language
        self._unclear_streak = 0

    async def process_frame(self, frame: Frame, direction: FrameDirection):
        await super().process_frame(frame, direction)
        if not isinstance(frame, TranscriptionFrame):
            await self.push_frame(frame, direction)
            return
        if is_unclear(frame.text):
            self._unclear_streak += 1
            logger.debug(f"Dropped unclear transcription {frame.text!r} (streak {self._unclear_streak})")
            if self._unclear_streak >= 2:
                self._unclear_streak = 0
                await self.push_frame(TTSSpeakFrame(phrase("repeat", self._current_language())))
                if self._on_unclear is not None:
                    await self._on_unclear()
            return
        self._unclear_streak = 0
        await self.push_frame(frame, direction)

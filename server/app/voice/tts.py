from collections.abc import AsyncGenerator

import numpy as np
from kokoro_onnx import Kokoro
from loguru import logger
from pipecat.audio.utils import create_stream_resampler
from pipecat.frames.frames import ErrorFrame, Frame, TTSAudioRawFrame
from pipecat.services.kokoro.tts import KokoroTTSService
from pipecat.services.tts_service import TTSService
from pipecat.transcriptions.language import Language
from pipecat.utils.text.base_text_aggregator import Aggregation, TextType
from pipecat.utils.text.simple_text_aggregator import SimpleTextAggregator
from pipecat.utils.tracing.service_decorators import traced_tts

from app.language import detect_language

# Pipecat waits 3 s for a sentence's audio by default; local Kokoro on a busy or
# low-memory Mac can take longer, and three misses disable TTS for the call.
FIRST_AUDIO_TIMEOUT_SECS = 8.0


# A reply's first clause goes to TTS at its comma once it is this long, instead of waiting for the
# sentence end: local Kokoro's time to first audio grows with text length.
FIRST_CLAUSE_MIN_CHARS = 25
_CLAUSE_MARKS = ",;:"


class FirstClauseAggregator(SimpleTextAggregator):
    """Sentence aggregator that also releases the first long-enough clause of each response early."""

    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self._clause_sent = False

    async def aggregate(self, text: str):
        if self._aggregation_type == TextType.TOKEN:
            async for a in super().aggregate(text):
                yield a
            return
        for char in text:
            self._text += char
            if (not self._clause_sent and char in _CLAUSE_MARKS
                    and len(self._text.strip()) >= FIRST_CLAUSE_MIN_CHARS):
                self._clause_sent = True
                clause, self._text = self._text.strip(" "), ""
                yield Aggregation(text=clause, type=TextType.SENTENCE)
                continue
            result = await self._check_sentence_with_lookahead(char)
            if result:
                self._clause_sent = True  # only the opening of a response is split early
                yield result

    async def reset(self):
        await super().reset()
        self._clause_sent = False

    async def handle_interruption(self):
        await super().handle_interruption()
        self._clause_sent = False


def pick_voice(text: str, voice_en: str, voice_hi: str) -> tuple[str, str]:
    """Return (kokoro voice, espeak language) for one sentence."""
    if detect_language(text) == "hi":
        return voice_hi, "hi"
    return voice_en, "en-us"


class MultilingualKokoroTTS(KokoroTTSService):
    """Kokoro TTS that shares one loaded model and switches voice per sentence."""

    def __init__(self, *, kokoro: Kokoro, voice_en: str, voice_hi: str, **kwargs):
        # Deliberately skip KokoroTTSService.__init__: it loads a fresh ~300 MB model per
        # instance. Pipecat's own WhisperSTTServiceMLX uses the same pattern.
        TTSService.__init__(
            self,
            push_start_frame=True,
            push_stop_frames=True,
            stop_frame_timeout_s=FIRST_AUDIO_TIMEOUT_SECS,
            settings=KokoroTTSService.Settings(model=None, voice=voice_en, language=Language.EN, speed=1.0),
            **kwargs,
        )
        self._kokoro = kokoro
        self._voice_en = voice_en
        self._voice_hi = voice_hi
        self._resampler = create_stream_resampler()
        self._text_aggregator = FirstClauseAggregator(
            aggregation_type=self._text_aggregation_mode, language=self._text_aggregator.language)

    @traced_tts
    async def run_tts(self, text: str, context_id: str) -> AsyncGenerator[Frame, None]:
        voice, lang = pick_voice(text, self._voice_en, self._voice_hi)
        try:
            await self.start_tts_usage_metrics(text)
            stream = self._kokoro.create_stream(text, voice=voice, lang=lang, speed=1.0)
            async for samples, sample_rate in stream:
                await self.stop_ttfb_metrics()
                audio = (samples * 32767).astype(np.int16).tobytes()
                audio = await self._resampler.resample(audio, sample_rate, self.sample_rate)
                yield TTSAudioRawFrame(audio=audio, sample_rate=self.sample_rate, num_channels=1, context_id=context_id)
        except Exception as e:
            # Non-fatal: the sentence is skipped, the call continues, text stays in the transcript.
            logger.error(f"Kokoro failed on sentence {text!r}: {e}")
            yield ErrorFrame(error=f"Kokoro failed on a sentence: {e}")
        finally:
            await self.stop_ttfb_metrics()

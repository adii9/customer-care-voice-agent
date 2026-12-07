"""Speech services: Deepgram streaming STT, and Kokoro (local, open-weight) or Deepgram Aura TTS.

Each sits behind Pipecat's STTService / TTSService interface, so swapping a provider is a change here only.
"""

from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService

from app.config import Settings

# Deepgram recommends ~100 ms endpointing for code-switching; short enough that the final transcript lands right after
# the caller stops (Smart Turn decides when the turn is really over).
DEEPGRAM_ENDPOINTING_MS = 100


def make_stt(settings: Settings) -> STTService:
    from pipecat.services.deepgram.stt import DeepgramSTTService

    if {"en", "hi"} <= set(settings.languages):
        # Nova-3 multilingual code-switching (Hindi/Hinglish callers); hints bias detection to en/hi.
        language, extra = "multi", {"language_hint": ["en", "hi"]}
    else:
        language, extra = ("hi" if settings.default_language == "hi" else "en-IN"), {}
    return DeepgramSTTService(
        api_key=settings.deepgram_api_key.get_secret_value(),
        settings=DeepgramSTTService.Settings(
            model=settings.deepgram_model, language=language, interim_results=True, smart_format=True,
            punctuate=True, endpointing=DEEPGRAM_ENDPOINTING_MS, extra=extra,
        ),
    )


def make_tts(settings: Settings, *, kokoro) -> TTSService:
    if settings.tts_provider == "kokoro":
        if kokoro is None:
            raise RuntimeError("TTS_PROVIDER=kokoro but the Kokoro model was not loaded at startup")
        from app.voice.tts import MultilingualKokoroTTS

        return MultilingualKokoroTTS(kokoro=kokoro, voice_en=settings.kokoro_voice_en, voice_hi=settings.kokoro_voice_hi)
    from pipecat.services.deepgram.tts import DeepgramTTSService

    return DeepgramTTSService(api_key=settings.deepgram_api_key.get_secret_value(),
                              settings=DeepgramTTSService.Settings(voice=settings.deepgram_tts_voice))


def load_kokoro():
    """Load and warm up Kokoro once per process (~330 MB, downloaded on first run and cached), so the first call
    isn't slow. Both language paths are warmed: English and Hindi use different phonemizers."""
    from kokoro_onnx import Kokoro
    from loguru import logger
    from pipecat.services.kokoro.tts import KOKORO_CACHE_DIR, _ensure_model_files

    model_file = KOKORO_CACHE_DIR / "kokoro-v1.0.onnx"
    voices_file = KOKORO_CACHE_DIR / "voices-v1.0.bin"
    _ensure_model_files(model_file, voices_file)
    model = Kokoro(str(model_file), str(voices_file))
    model.create("Hello.", voice="af_heart", lang="en-us")
    model.create("नमस्ते।", voice="hf_alpha", lang="hi")
    logger.info("Kokoro loaded and warmed up")
    return model

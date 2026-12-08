"""Speech services. STT: Sarvam streaming (default with SARVAM_API_KEY), local Whisper (default without one) or
Deepgram streaming. TTS: Sarvam Bulbul (default with the key), local Kokoro (default without) or Deepgram Aura.

Each sits behind Pipecat's STTService / TTSService interface, so swapping a provider is a setting, not a code change.
The local models are loaded once per process and shared by every call (loading per call would cost seconds and
hundreds of MB each time).
"""

from pipecat.services.stt_service import STTService
from pipecat.services.tts_service import TTSService

from app.config import Settings

# Recognition hints for Sarvam (saaras:v4): the brand, models and id formats callers read out.
SARVAM_KEYTERMS = ["BMW", "My BMW app", "iX", "i4", "i5", "X5", "xDrive", "Wallbox", "Service Inclusive", "ORD-2041",
                   "CHG-7701", "CHG-7702", "WC-311"]

# Deepgram recommends ~100 ms endpointing for code-switching; short enough that the final transcript lands right after
# the caller stops (Smart Turn decides when the turn is really over).
DEEPGRAM_ENDPOINTING_MS = 100


def make_stt(settings: Settings, *, whisper=None) -> STTService:
    if settings.stt_provider == "sarvam":
        from pipecat.services.sarvam.stt import SarvamSTTService
        from pipecat.transcriptions.language import Language

        # Streams while the caller speaks; Silero VAD's stop flushes the final transcript (no server-side VAD).
        return SarvamSTTService(
            api_key=settings.sarvam_api_key.get_secret_value(), keyterms=SARVAM_KEYTERMS,
            settings=SarvamSTTService.Settings(model=settings.sarvam_stt_model, language=Language.EN_IN),
        )
    if settings.stt_provider == "whisper":
        if whisper is None:
            raise RuntimeError("STT_PROVIDER=whisper but the Whisper model was not loaded at startup")
        from app.voice.stt import SharedWhisperSTT

        return SharedWhisperSTT(whisper, model_name=settings.whisper_model)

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
    if settings.tts_provider == "sarvam":
        from pipecat.services.sarvam.tts import SarvamTTSService

        return SarvamTTSService(
            api_key=settings.sarvam_api_key.get_secret_value(),
            settings=SarvamTTSService.Settings(model=settings.sarvam_tts_model, voice=settings.sarvam_tts_voice,
                                               language="en-IN"),
        )
    if settings.tts_provider == "kokoro":
        if kokoro is None:
            raise RuntimeError("TTS_PROVIDER=kokoro but the Kokoro model was not loaded at startup")
        from app.voice.tts import MultilingualKokoroTTS

        return MultilingualKokoroTTS(kokoro=kokoro, voice_en=settings.kokoro_voice_en, voice_hi=settings.kokoro_voice_hi)
    from pipecat.services.deepgram.tts import DeepgramTTSService

    return DeepgramTTSService(api_key=settings.deepgram_api_key.get_secret_value(),
                              settings=DeepgramTTSService.Settings(voice=settings.deepgram_tts_voice))


def load_whisper(settings: Settings):
    """Load and warm up faster-whisper once per process (base.en ~145 MB, downloaded from Hugging Face on first run
    and cached; the Docker image bakes it in)."""
    import numpy as np
    from faster_whisper import WhisperModel
    from loguru import logger

    model = WhisperModel(settings.whisper_model, device="cpu", compute_type=settings.whisper_compute_type,
                         cpu_threads=settings.whisper_cpu_threads, num_workers=max(1, settings.max_concurrent_calls))
    segments, _ = model.transcribe(np.zeros(16000, dtype=np.float32), language="en")
    list(segments)
    logger.info(f"Whisper {settings.whisper_model} loaded and warmed up")
    return model


def load_kokoro(languages=("en",)):
    """Load and warm up Kokoro once per process (~330 MB, downloaded on first run and cached), so the first call
    isn't slow."""
    from kokoro_onnx import Kokoro
    from loguru import logger
    from pipecat.services.kokoro.tts import KOKORO_CACHE_DIR, _ensure_model_files

    model_file = KOKORO_CACHE_DIR / "kokoro-v1.0.onnx"
    voices_file = KOKORO_CACHE_DIR / "voices-v1.0.bin"
    _ensure_model_files(model_file, voices_file)
    model = Kokoro(str(model_file), str(voices_file))
    model.create("Hello.", voice="af_heart", lang="en-us")
    if "hi" in languages:
        model.create("नमस्ते।", voice="hf_alpha", lang="hi")
    logger.info("Kokoro loaded and warmed up")
    return model

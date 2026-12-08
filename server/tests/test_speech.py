"""Speech provider selection and the shared Whisper service (with a fake model: no download)."""

from types import SimpleNamespace

import numpy as np
import pytest
from pipecat.frames.frames import TranscriptionFrame
from pydantic import SecretStr

from app.config import ConfigError, Settings, check_startup_config
from app.voice.speech import SARVAM_KEYTERMS, make_stt, make_tts
from app.voice.stt import INITIAL_PROMPT, SharedWhisperSTT


class FakeWhisper:
    def __init__(self, text="My order is ORD-2041.", no_speech_prob=0.01):
        self.calls = []
        self.text, self.p = text, no_speech_prob

    def transcribe(self, audio, **kw):
        self.calls.append((audio, kw))
        return iter([SimpleNamespace(text=self.text, no_speech_prob=self.p)]), None


def settings(**kw):
    return Settings(_env_file=None, anthropic_api_key=SecretStr("x"), **kw)


def test_without_a_sarvam_key_speech_is_local_and_needs_no_key():
    s = settings()
    assert s.stt_provider == "whisper" and s.tts_provider == "kokoro" and s.languages == ["en"]
    check_startup_config(s)  # only ANTHROPIC_API_KEY is required


def test_hosted_speech_is_opt_in_even_with_a_key():
    # Caller audio stays local unless a hosted provider is chosen explicitly (data minimisation under GDPR).
    s = settings(sarvam_api_key=SecretStr("k"))
    assert s.stt_provider == "whisper" and s.tts_provider == "kokoro"
    s = settings(sarvam_api_key=SecretStr("k"), stt_provider="sarvam", tts_provider="sarvam")
    assert s.stt_provider == "sarvam" and s.tts_provider == "sarvam"
    check_startup_config(s)


def test_sarvam_chosen_without_its_key_fails_clearly():
    with pytest.raises(ConfigError, match="SARVAM_API_KEY"):
        check_startup_config(settings(stt_provider="sarvam"))
    with pytest.raises(ConfigError, match="TTS_PROVIDER=sarvam needs SARVAM_API_KEY"):
        check_startup_config(settings(tts_provider="sarvam"))


def test_make_sarvam_services_use_the_configured_models():
    from pipecat.services.sarvam.stt import SarvamSTTService
    from pipecat.services.sarvam.tts import SarvamTTSService

    s = settings(sarvam_api_key=SecretStr("k"), sarvam_tts_voice="kavya", stt_provider="sarvam", tts_provider="sarvam")
    stt, tts = make_stt(s), make_tts(s, kokoro=None)
    assert isinstance(stt, SarvamSTTService) and stt._settings.model == "saaras:v4"
    assert stt._keyterms == SARVAM_KEYTERMS
    assert isinstance(tts, SarvamTTSService) and tts._settings.model == "bulbul:v4-flash" and tts._settings.voice == "kavya"


def test_deepgram_is_optional_but_needs_its_key():
    with pytest.raises(ConfigError, match="DEEPGRAM_API_KEY"):
        check_startup_config(settings(stt_provider="deepgram"))


def test_make_stt_shares_the_preloaded_model():
    model = FakeWhisper()
    a = make_stt(settings(), whisper=model)
    b = make_stt(settings(), whisper=model)
    assert isinstance(a, SharedWhisperSTT) and a._model is model and b._model is model


def test_make_stt_without_a_loaded_model_fails_clearly():
    with pytest.raises(RuntimeError, match="Whisper model was not loaded"):
        make_stt(settings())


async def test_shared_whisper_transcribes_english_with_the_domain_prompt():
    model = FakeWhisper()
    stt = SharedWhisperSTT(model, model_name="base.en")
    audio = (np.zeros(16000) * 32767).astype(np.int16).tobytes()
    frames = [f async for f in stt.run_stt(audio)]
    assert isinstance(frames[0], TranscriptionFrame) and "ORD-2041" in frames[0].text
    kw = model.calls[0][1]
    assert kw["language"] == "en" and kw["initial_prompt"] == INITIAL_PROMPT


async def test_shared_whisper_drops_non_speech():
    stt = SharedWhisperSTT(FakeWhisper(text="Thank you.", no_speech_prob=0.9), model_name="base.en")
    frames = [f async for f in stt.run_stt(b"\x00\x00" * 16000)]
    assert frames == []

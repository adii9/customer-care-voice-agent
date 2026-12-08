"""Settings from the environment (and server/.env locally). Secrets are SecretStr and never logged.

On AWS the same variables come from the ECS task definition; secret values are injected from Secrets Manager.
"""

from typing import Literal

from pydantic import SecretStr, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class ConfigError(RuntimeError):
    pass


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    # LLM (Claude API)
    anthropic_api_key: SecretStr = SecretStr("")
    agent_model: str = "claude-haiku-5-5"  # the voice agent: fastest first token
    analyst_model: str = "claude-haiku-5-5"  # sentiment / intent / confidence beside each turn
    summary_model: str = "claude-sonnet-5-5"  # the handover note (off the hot path)

    # Speech. Default: local Whisper STT and Kokoro TTS (CPU, no key, caller audio never leaves the deployment).
    # Hosted streaming options are opt-in, because they send caller audio to a further processor: deepgram (has an EU
    # endpoint) or sarvam (India-hosted; lowest latency in testing). Set STT_PROVIDER / TTS_PROVIDER to pick one.
    stt_provider: Literal["sarvam", "whisper", "deepgram"] | None = None
    sarvam_api_key: SecretStr = SecretStr("")
    sarvam_stt_model: str = "saaras:v4"
    sarvam_tts_model: str = "bulbul:v4-flash"  # low latency (<250 ms to first audio per Sarvam)
    sarvam_tts_voice: str = "neha_en_customer"  # an English "customer support" style voice (also: ishita_, shalini_,
    #                                             simran_en_customer); Sarvam's voices are all Indian English
    whisper_model: str = "base.en"  # English-only; small.en / distil-medium.en are more accurate and slower
    whisper_compute_type: str = "int8"
    whisper_cpu_threads: int = 0  # 0 = let CTranslate2 decide
    deepgram_api_key: SecretStr = SecretStr("")
    deepgram_model: str = "nova-3-general"
    tts_provider: Literal["sarvam", "kokoro", "deepgram"] | None = None
    kokoro_voice_en: str = "af_heart"
    kokoro_voice_hi: str = "hf_alpha"
    deepgram_tts_voice: str = "aura-2-asteria-en"
    languages: list[str] = ["en"]
    default_language: str = "en"

    # LangSmith tracing (optional): each call becomes one trace. Off while LANGSMITH_API_KEY is empty.
    langsmith_api_key: SecretStr = SecretStr("")
    langsmith_project: str = "customer-care-voice-agent"
    langsmith_endpoint: str = ""  # empty = LangSmith's default (US); https://eu.api.smith.langchain.com for EU
    langsmith_mask_pii: bool = True  # mask emails, phones, cards, VINs in traced inputs/outputs

    # Calls
    max_concurrent_calls: int = 4
    max_call_minutes: int = 10
    webrtc_ice_servers: list[str] = ["stun:stun.l.google.com:19302"]
    # TURN relay for media when the server has no public IP (ECS tasks in private subnets): turn:/turns: URLs in
    # WEBRTC_ICE_SERVERS plus these credentials.
    turn_username: str = ""
    turn_credential: SecretStr = SecretStr("")

    # Enterprise systems API (CRM, orders, charger telemetry, warranty): the mock service locally, a gateway in prod
    enterprise_api_url: str = "http://127.0.0.1:8100"
    enterprise_api_token: SecretStr = SecretStr("")
    enterprise_api_timeout_s: float = 3.0

    # Cases and handovers: memory (local) | aws (DynamoDB + SQS)
    store_backend: Literal["memory", "aws"] = "memory"
    aws_region: str = "eu-central-1"  # Frankfurt: cases, transcripts and logs stay in the EU
    dynamodb_table: str = "care-cases"
    handover_queue_url: str | None = None
    retention_days: int = 90  # cases and transcripts in DynamoDB expire after this (TTL)

    # Agent console: bearer token required on /api/console/* (empty = local dev only, console open on localhost)
    console_token: SecretStr = SecretStr("")

    # Server
    trusted_proxy_hops: int = 0  # 1 behind the ALB: the caller's IP is the last X-Forwarded-For entry
    host: str = "127.0.0.1"
    port: int = 8000
    log_level: str = "INFO"
    cors_origins: list[str] = ["http://localhost:5173"]
    static_dir: str = "../web/dist"
    environment: Literal["development", "production"] = "development"

    @model_validator(mode="after")
    def _default_speech_providers(self):
        if self.stt_provider is None:
            self.stt_provider = "whisper"
        if self.tts_provider is None:
            self.tts_provider = "kokoro"
        return self


def check_startup_config(s: Settings, *, voice: bool = True) -> None:
    """Fail fast with a clear message instead of failing on the first call."""
    problems = []
    if not s.anthropic_api_key.get_secret_value():
        problems.append("ANTHROPIC_API_KEY is not set")
    for kind in ("STT", "TTS"):
        if voice and getattr(s, f"{kind.lower()}_provider") == "sarvam" and not s.sarvam_api_key.get_secret_value().strip():
            problems.append(f"{kind}_PROVIDER=sarvam needs SARVAM_API_KEY (or leave {kind}_PROVIDER unset for local speech)")
    if voice and s.stt_provider == "deepgram" and not s.deepgram_api_key.get_secret_value():
        problems.append("STT_PROVIDER=deepgram needs DEEPGRAM_API_KEY (or use STT_PROVIDER=whisper)")
    if voice and s.tts_provider == "deepgram" and not s.deepgram_api_key.get_secret_value():
        problems.append("TTS_PROVIDER=deepgram needs DEEPGRAM_API_KEY")
    if s.store_backend == "aws" and not s.dynamodb_table:
        problems.append("STORE_BACKEND=aws needs DYNAMODB_TABLE")
    if s.environment == "production" and not s.console_token.get_secret_value():
        problems.append("ENVIRONMENT=production needs CONSOLE_TOKEN (the agent console would be open)")
    if problems:
        raise ConfigError("Configuration problems:\n  - " + "\n  - ".join(problems) +
                          "\nSee server/.env.example.")

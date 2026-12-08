# syntax=docker/dockerfile:1
# One image: the web pages (built here) + the API and voice pipeline. The local speech models (Kokoro TTS, Whisper
# STT) are baked in at build time so containers start fast and never download at runtime (BAKE_KOKORO=false /
# BAKE_WHISPER=false for a smaller image that downloads them on first start). Pick another English Whisper with
# --build-arg WHISPER_MODEL=small.en.

FROM node:22-slim AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web/ ./
RUN npm run build

FROM python:3.12-slim AS app
ARG BAKE_KOKORO=true
ARG BAKE_WHISPER=true
ARG WHISPER_MODEL=base.en
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
# libgomp: onnxruntime (Silero VAD, Smart Turn, Kokoro). espeak-ng ships inside the espeakng-loader wheel.
RUN apt-get update && apt-get install -y --no-install-recommends libgomp1 \
    && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir "uv>=0.9,<1"

WORKDIR /app
COPY server/pyproject.toml server/uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project

# Unprivileged user; the Kokoro and Whisper models are cached in its home.
RUN useradd --system --uid 10001 --home /app care && chown care /app
USER care
ENV HOME=/app
RUN if [ "$BAKE_KOKORO" = "true" ]; then python -c "from pipecat.services.kokoro.tts import KOKORO_CACHE_DIR as d, \
_ensure_model_files as f; f(d / 'kokoro-v1.0.onnx', d / 'voices-v1.0.bin')"; fi
RUN if [ "$BAKE_WHISPER" = "true" ]; then python -c "from faster_whisper import WhisperModel; \
WhisperModel('$WHISPER_MODEL', device='cpu', compute_type='int8')"; fi
ENV WHISPER_MODEL=$WHISPER_MODEL
COPY --chown=care server/app ./app
COPY --chown=care --from=web /web/dist ./web

ENV HOST=0.0.0.0 PORT=8000 STATIC_DIR=/app/web
EXPOSE 8000
HEALTHCHECK --interval=30s --timeout=5s --start-period=90s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8000/api/health', timeout=4)" || exit 1
CMD ["python", "-m", "app.main"]

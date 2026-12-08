# syntax=docker/dockerfile:1
# The mock enterprise systems (CRM, orders, charger telemetry, connected services, warranty) as their own service.
FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy \
    UV_PROJECT_ENVIRONMENT=/opt/venv PATH="/opt/venv/bin:$PATH"
RUN pip install --no-cache-dir "uv>=0.9,<1"
WORKDIR /srv
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --frozen --no-dev --no-install-project
COPY mock_enterprise ./mock_enterprise
RUN useradd --system --uid 10002 enterprise
USER enterprise
ENV HOST=0.0.0.0 PORT=8100
EXPOSE 8100
HEALTHCHECK --interval=15s --timeout=3s --start-period=5s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8100/health', timeout=2)" || exit 1
CMD ["python", "-m", "mock_enterprise"]

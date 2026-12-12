# syntax=docker/dockerfile:1
# Servizio facoltativo di riconoscimento della scrittura a mano (vedi app.py).
# Build dalla cartella ocr/: docker build -t gradient-ocr ocr
FROM python:3.12-slim-bookworm AS deps
COPY --from=ghcr.io/astral-sh/uv:0.13.5 /uv /usr/local/bin/uv
ENV UV_LINK_MODE=copy UV_PYTHON_DOWNLOADS=never
WORKDIR /app
COPY pyproject.toml uv.lock ./
RUN --mount=type=cache,target=/root/.cache/uv uv sync --locked --no-dev --no-install-project
# Il modello si scarica qui, una volta: a runtime il servizio non accede a Internet.
ARG OCR_MODEL=microsoft/trocr-base-handwritten
ENV HF_HOME=/opt/hf
RUN /app/.venv/bin/python -c "import sys; from transformers import TrOCRProcessor, VisionEncoderDecoderModel as M; TrOCRProcessor.from_pretrained(sys.argv[1]); M.from_pretrained(sys.argv[1])" "$OCR_MODEL"

FROM python:3.12-slim-bookworm
ARG OCR_MODEL=microsoft/trocr-base-handwritten
ENV PATH="/app/.venv/bin:$PATH" PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    HF_HOME=/opt/hf HF_HUB_OFFLINE=1 TRANSFORMERS_OFFLINE=1 OCR_MODEL=$OCR_MODEL
WORKDIR /app
RUN groupadd --gid 10001 gradient && useradd --uid 10001 --gid gradient --no-create-home gradient
COPY --from=deps /app/.venv /app/.venv
COPY --from=deps /opt/hf /opt/hf
COPY app.py ./
USER 10001:10001
EXPOSE 8001
HEALTHCHECK --interval=30s --timeout=5s --start-period=120s --retries=3 \
    CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8001/healthz', timeout=3).close()"]
CMD ["uvicorn", "app:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1", "--no-access-log"]

# One image for the `worker` and `api` services. CPU-only torch; the embedding model is
# downloaded at build time so containers start offline (HF_HUB_OFFLINE=1 in compose).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf

WORKDIR /app
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install --extra-index-url https://download.pytorch.org/whl/cpu .

COPY alembic.ini ./
COPY prompts ./prompts
COPY config ./config
COPY eval/retrieval_config.json ./eval/retrieval_config.json
COPY alembic ./alembic
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('BAAI/bge-small-en-v1.5'); snapshot_download('cross-encoder/ms-marco-MiniLM-L-6-v2')"

# Runs as root so the ./data bind mount is writable whatever the host user is.
RUN mkdir -p /data

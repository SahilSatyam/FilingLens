# GPU worker image: same app as ./Dockerfile, but CUDA torch (2.14.1+cu130).
# The CUDA wheels bundle the runtime, so the host needs only the NVIDIA driver.
# Build context is the repo root (see docker-compose.gpu.yml).
FROM python:3.12-slim

ENV PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    HF_HOME=/opt/hf

WORKDIR /app
# Pin the CUDA build first; the later `pip install .` then sees torch>=2.14.1,<2.17 satisfied.
RUN pip install torch==2.14.1 --index-url https://download.pytorch.org/whl/cu130
COPY pyproject.toml README.md ./
COPY src ./src
RUN pip install .

COPY alembic.ini ./
COPY prompts ./prompts
COPY config ./config
COPY eval/retrieval_config.json ./eval/retrieval_config.json
COPY alembic ./alembic
RUN python -c "from huggingface_hub import snapshot_download; snapshot_download('BAAI/bge-small-en-v1.5'); snapshot_download('cross-encoder/ms-marco-MiniLM-L-6-v2')"

RUN mkdir -p /data

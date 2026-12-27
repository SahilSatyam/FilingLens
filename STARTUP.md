# FilingLens: startup guide

How to run FilingLens after cloning it. For day-to-day operation see `docs/runbook.md`.

## What it is

Question answering over SEC 10-K filings. Each claim in an answer cites a verbatim quote. Code checks every quote before the answer is returned. If the filings do not answer, the result is `not_disclosed`.

## Tech stack

| Area | Tool | Version / note |
|---|---|---|
| Language | Python | 3.12 (`>=3.11` allowed) |
| API | FastAPI + Uvicorn | `/healthz`, `/readyz`, `POST /v1/diligence/query` |
| Agent pipeline | LangGraph, langchain-core | query graph and tool `query_10k_diligence` |
| Database | PostgreSQL 16 + pgvector 0.8 | image `pgvector/pgvector:0.8.0-pg16` |
| Migrations | Alembic + SQLAlchemy 2 + psycopg 3 | |
| Queue | Celery + Redis 7.4 | ingest worker, concurrency 2 |
| Ingest | edgartools | downloads 10-Ks from SEC EDGAR |
| Embeddings | `BAAI/bge-small-en-v1.5` (sentence-transformers, torch) | CPU by default |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` | CPU |
| Retrieval | dense + lexical + RRF fusion in SQL | then rerank |
| LLM | DeepSeek (`deepseek-chat`, judge `deepseek-reasoner`) | through the OpenAI SDK |
| LLM gateway | Portkey gateway 1.15.2 | retries and timeout in `config/portkey.json` |
| Tracking | MLflow 3.19 | eval runs, retriever config versions, prompts |
| CLI | Typer | `filinglens.cli`, `filinglens.eval` |
| Quality | ruff, mypy (strict), pytest | |
| CI | GitHub Actions | `ci.yml` (PR gate, Tier A offline), `tier-b.yml` (live, 1st and 15th) |
| Packaging | Docker Compose v2 | six services |

## Architecture

```
EDGAR -> Celery worker -> Postgres + pgvector   (download, split Items, chunk, embed)

question -> FastAPI -> embed -> hybrid SQL -> MiniLM rerank
         -> DeepSeek via Portkey (JSON) -> verifier -> answer with citations
```

Compose services: `postgres`, `redis`, `worker`, `api`, `mlflow`, `portkey`.

## Requirements

- Docker Desktop (or Docker Engine) with Compose v2.
- About 4 GB of RAM for Docker. The first image build takes several minutes and downloads torch and two models.
- A DeepSeek API key (needed for live answers, not for retrieval).
- An email-style user agent for SEC EDGAR, such as `Your Name you@example.com`. SEC requires it.
- For development outside Docker: Python 3.12 and [`uv`](https://docs.astral.sh/uv/).

Free ports on the host: `5432` (Postgres), `6379` (Redis), `8000` (API), `5000` (MLflow), `8787` (Portkey). All bind to `127.0.0.1`.

## 1. Clone and configure

```
git clone https://github.com/SahilSatyam/FilingLens.git
cd FilingLens
cp .env.example .env      # PowerShell: Copy-Item .env.example .env
mkdir data/raw            # PowerShell: New-Item -ItemType Directory data/raw
```

Edit `.env`. These four are required:

```
SEC_USER_AGENT=Your Name you@example.com
POSTGRES_PASSWORD=choose-a-password
DEEPSEEK_API_KEY=sk-...
LOG_LEVEL=INFO
```

The other keys in `.env.example` have defaults in `docker-compose.yml`. Leave them empty. `.env` is git-ignored. Never commit it.

## 2. Start the stack

```
docker compose up -d --build
docker compose ps
```

Wait until the services are healthy. The worker runs `alembic upgrade head` on start, which creates the tables.

## 3. Load the filings

Six 10-Ks: Apple, Johnson & Johnson, Exxon Mobil, JPMorgan Chase, and Weyco Group for two years.

```
docker compose exec worker python -m filinglens.cli ingest --all
```

This downloads from EDGAR, splits Items, chunks and embeds (2693 chunks). It is resumable. Run it again if it stops. Rerun with `--force` to rebuild.

If a filing sticks in `pending`, see section 3 of `docs/runbook.md`.

### Optional: ingest on an NVIDIA GPU

The default Docker image has CPU torch, so the worker embeds on CPU: 303 s for all 2693 chunks in Docker on an RTX 4050 laptop (234 s in a local venv). The GPU worker image does the same step in 17 s (MLflow run `3cb3b5ea944c4fdc99081b864ac1160f`), and the vectors match the CPU ones (cosine 1.000000). A full GPU ingest in Docker from empty embeddings took 86 s, most of it re-chunking. See `docs/benchmarks.md`. The GPU is for ingest embedding only. Query embedding, rerank and CI stay on CPU.

**Docker path (Windows 11 or Linux).** Needs an NVIDIA driver on the host and, on Windows, Docker Desktop with the WSL2 backend. Test the GPU in Docker first:

```
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi
```

If that prints your GPU, start the stack with the GPU worker override:

```
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm --no-deps -T worker python -m filinglens.cli ingest --all --eager 2>&1 | findstr "device resolved embed_chunks"
```

The override changes only the `worker` service (image `filinglens-worker-gpu`, CUDA torch 2.14.1+cu130, `gpus: all`, `EMBED_DEVICE=auto`). The first build downloads about 3 GB. `ingest --force` re-chunks but does not re-embed chunks that already have a vector, so it does not show GPU speed on an ingested corpus; use `scripts/bench_embed.py` for timing. On Docker Desktop's default 4 GB VM, run one-off commands with `run --rm --no-deps -T worker ...` instead of `exec` into the Celery worker: its two prefork children each load the model, and with MLflow and the API the VM ran out of memory. `scripts/gpu_check.ps1` (Windows) or `scripts/gpu_check.sh` (Linux) runs all these steps and prints the timing. Use the same `-f` pair for later `up`, `run` and `exec` commands, or the CPU worker comes back. The log line shows `"device": "cuda"` on success. Measured on an RTX 4050 laptop: GPU embedding 17 s vs 303 s for the CPU worker image (`docs/benchmarks.md`).

**venv path (no Docker for the worker).** Needs an NVIDIA driver and Python 3.12. Postgres must be up and migrated (steps 1 and 2 do this):

```
docker compose up -d postgres redis
uv venv .venv-gpu --python 3.12
uv pip install --python .venv-gpu --torch-backend cu130 -e .
.venv-gpu/bin/python -c "import torch; print(torch.cuda.is_available())"     # must print True
```

On Windows, use `.venv-gpu\Scripts\python.exe` in place of `.venv-gpu/bin/python`. Then ingest in the same process, with no worker (`--eager`):

```
# PowerShell
$env:EMBED_DEVICE="auto"   # or "cuda" to force the GPU
$env:DATABASE_URL="postgresql://filinglens:<POSTGRES_PASSWORD>@127.0.0.1:5432/filinglens"
$env:SEC_USER_AGENT="Your Name you@example.com"
$env:DATA_DIR="./data"
.\.venv-gpu\Scripts\python.exe -m filinglens.cli ingest --all --eager
```

On Linux or macOS, use `export` for the same four variables.

`EMBED_DEVICE=auto` (the default) uses the GPU when torch sees one, else the CPU. It logs the chosen device once. If you force `cuda` and CUDA is missing, the code stops with `EMBED_DEVICE=cuda but no CUDA device is available`. It does not fall back to CPU. `pyproject.toml` allows `torch>=2.14.1,<2.17`, so the CPU build (2.16.x) and the CUDA build (`2.14.1+cu130`) both fit. `--torch-backend cu130` makes uv take torch from the CUDA 13.0 index (needs uv 0.8 or later). For another driver, use another backend such as `cu128`, or `auto` to let uv pick from the driver.

## 4. Check and ask

```
curl -s localhost:8000/readyz
curl -s localhost:8000/v1/diligence/query -H "content-type: application/json" \
  -d '{"question": "How did consolidated net sales change between fiscal 2024 and fiscal 2025?", "tickers": ["WEYS"], "top_k": 8}'
```

PowerShell users: use `curl.exe`, or `Invoke-RestMethod`.

Interactive docs: http://localhost:8000/docs. Leave `filing_years` and `items` out of the request body unless you filter on purpose. The example values `0` and `"string"` match nothing.

Response fields: `status` (`answered` or `not_disclosed`), `summary`, `claims` with quotes, `retrieved_chunk_ids`, `latency_ms`, `reason`, `trace_id`.

MLflow UI: http://localhost:5000.

### Fetch newer filings or more companies

```
curl -s localhost:8000/v1/filings/refresh -H "content-type: application/json" \
  -d '{"ticker": "MSFT", "count": 1}'
curl -s localhost:8000/v1/filings/<accession>
```

The worker must be running. To add a company to the dropdown, edit `src/filinglens/companies.py`, then rebuild with `docker compose up -d --build`.

## 5. Run the tests and the eval gate

Dev setup, outside Docker:

```
uv venv .venv --python 3.12
uv pip install --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest -q
```

Offline eval gate (Tier A). It replays recorded model answers on a frozen corpus and needs no API key. The database must be up and migrated:

```
export DATABASE_URL=postgresql://filinglens:<POSTGRES_PASSWORD>@127.0.0.1:5432/filinglens
alembic upgrade head
python -m filinglens.eval fixture-load
python -m filinglens.eval run --tier A --name my-run
```

It takes 4 to 5 minutes on CPU. Exit codes: 0 pass, 1 metric regression or floor failure, 2 hard-gate failure, 3 unusable baseline.

Live eval (Tier B) calls DeepSeek and costs tokens:

```
export PORTKEY_URL=http://127.0.0.1:8787
python -m filinglens.eval run --tier B --repeats 3 --name my-live-run
```

Do not edit `metrics.baseline.json` unless the PR explains it. See section 6 of the runbook.

## 6. Stop and clean up

```
docker compose stop          # keep data
docker compose down          # remove containers, keep volumes
docker compose down -v       # also delete the database and MLflow data
```

## CI secrets

The live workflow `tier-b.yml` needs the repository secret `DEEPSEEK_API_KEY`.

## Troubleshooting

| Problem | Fix |
|---|---|
| `set POSTGRES_PASSWORD in .env` on `up` | Fill the required keys in `.env`. |
| Port already in use (5000, 5432, 8000) | Stop the other program, or change the port mapping in `docker-compose.yml`. |
| Every answer is `refused` (`llm_unavailable`) | Check `DEEPSEEK_API_KEY` and that the `portkey` container is healthy. |
| `not_disclosed` for a question that should work | Run the ingest step. Check that `filing_years` and `items` are not set to placeholders. |
| Slow queries (3 to 4 s) | The reranker runs on CPU. This is expected. |
| Ingest embedding on GPU | See "Optional: ingest on an NVIDIA GPU" in step 3. |
| GPU worker logs `"device": "cpu"` | `auto` falls back to CPU when torch sees no GPU. Run `docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi`. If it fails, fix the driver or enable WSL2 in Docker Desktop. Check you used both `-f` files. |

## More

- `docs/runbook.md`: operation, triage, registry, baseline rules
- `docs/benchmarks.md`: measured numbers with run IDs
- `docs/reports/final_report.md`: results and open limits
- `.kiro/specs/filinglens/`: requirements, design, tasks

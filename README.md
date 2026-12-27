# FilingLens

> Question answering over SEC 10-K filings for due diligence, with citations that are checked in code.

Every claim in an answer cites a verbatim quote from a filing. A verifier checks each quote before the answer leaves the API. If the filings do not answer the question, the result is `not_disclosed`. The system does not guess.

| | |
|---|---|
| **Corpus** | 6 filings: Apple, Johnson & Johnson, Exxon Mobil, JPMorgan Chase, Weyco Group (2 years) |
| **Chunks** | 2693 |
| **Model** | DeepSeek (`deepseek-chat`), through a Portkey gateway |
| **Runs on** | Docker Compose, 6 services, CPU only |

---

## Contents

1. [Quick start](#quick-start)
2. [How it works](#how-it-works)
3. [The verifier](#the-verifier)
4. [Tech stack](#tech-stack)
5. [API](#api)
6. [Evaluation](#evaluation)
7. [Results](#results)
8. [Development](#development)
9. [Project layout](#project-layout)
10. [Known limits](#known-limits)
11. [Documentation](#documentation)

---

## Quick start

**You need:** Docker Desktop (Compose v2), a DeepSeek API key, and an SEC user agent (`Your Name you@example.com`).

```bash
git clone https://github.com/SahilSatyam/FilingLens.git
cd FilingLens
cp .env.example .env          # fill SEC_USER_AGENT, POSTGRES_PASSWORD, DEEPSEEK_API_KEY
mkdir -p data/raw

docker compose up -d --build                                   # start the 6 services
docker compose exec worker python -m filinglens.cli ingest --all   # load the filings, once
curl -s localhost:8000/readyz                                  # check it is ready
```

Ask a question:

```bash
curl -s localhost:8000/v1/diligence/query -H "content-type: application/json" \
  -d '{"question": "How did consolidated net sales change between fiscal 2024 and fiscal 2025?", "tickers": ["WEYS"]}'
```

| Page | URL |
|---|---|
| API docs (try requests here) | http://localhost:8000/docs |
| MLflow | http://localhost:5000 |

Stop with `docker compose down`. Your data stays in the Docker volumes.

**Full setup guide**, including GPU ingest and troubleshooting: [`STARTUP.md`](STARTUP.md).

---

## How it works

```
 INGEST
 SEC EDGAR ──► Celery worker ──► Postgres + pgvector
               download, split Items, chunk, embed (bge-small)

 QUERY
 question ──► FastAPI ──► embed ──► hybrid SQL search ──► MiniLM rerank
                                    (dense + lexical, RRF)
          ──► DeepSeek via Portkey (JSON) ──► verifier ──► answer with citations

 TRACKING
 MLflow: eval runs, retriever config versions (staging / production), prompts
```

| Service | Job | Port |
|---|---|---|
| `postgres` | filings, chunks, vectors, eval runs | 5432 |
| `redis` | Celery queue | 6379 |
| `worker` | ingest pipeline | – |
| `api` | query endpoint | 8000 |
| `mlflow` | tracking and registry | 5000 |
| `portkey` | LLM gateway: retries, timeout | 8787 |

All ports bind to `127.0.0.1`.

---

## The verifier

A claim is kept only when **all four** checks pass:

| # | Check |
|---|---|
| 1 | The cited chunk was retrieved for this question. |
| 2 | The quote appears in that chunk word for word. |
| 3 | The ticker and the filing year match. |
| 4 | Every figure in the claim appears in the quote. |

Failed claims are dropped. If no claim survives, the answer becomes `not_disclosed`. Six canary cases test the verifier on every offline eval run, so a weakened verifier fails CI.

---

## Tech stack

| Layer | Tools |
|---|---|
| Language | Python 3.12 |
| API | FastAPI, Uvicorn, Pydantic 2 |
| Pipeline | LangGraph, langchain-core |
| Storage | PostgreSQL 16, pgvector 0.8, SQLAlchemy 2, Alembic, psycopg 3 |
| Queue | Celery, Redis 7.4 |
| Ingest | edgartools (SEC EDGAR), lxml |
| Embeddings | `BAAI/bge-small-en-v1.5` (sentence-transformers, torch) |
| Reranker | `cross-encoder/ms-marco-MiniLM-L-6-v2` |
| LLM | DeepSeek via the OpenAI SDK, Portkey gateway 1.15.2 |
| Tracking | MLflow 3.19 |
| CLI | Typer |
| Quality | ruff, mypy (strict), pytest |
| CI | GitHub Actions |

---

## API

`POST /v1/diligence/query`

```json
{
  "question": "How did consolidated net sales change between fiscal 2024 and fiscal 2025?",
  "tickers": ["WEYS"],
  "top_k": 8
}
```

`filing_years` and `items` are optional filters. Leave them out unless you want to filter.

| Response field | Meaning |
|---|---|
| `status` | `answered`, `not_disclosed`, or `refused` |
| `summary` | short answer |
| `claims` | each claim with its chunk ID and verbatim quote |
| `retrieved_chunk_ids` | chunks the retriever returned |
| `latency_ms` | time per stage: embed, sql, rerank, llm, verify |
| `reason` | why it was not answered, if so |
| `trace_id` | ID for logs and MLflow |

### Add the latest filings

`POST /v1/filings/refresh` finds a company's newest 10-Ks on SEC EDGAR and queues them. The worker then downloads, splits Items, chunks, embeds and indexes each one. `ticker` is a dropdown in `/docs`.

```json
{ "ticker": "MSFT", "count": 2, "force": false }
```

| Field | Meaning |
|---|---|
| `ticker` | one of the companies in `GET /v1/companies` |
| `count` | how many of the newest 10-Ks, 1 to 5 |
| `force` | re-ingest even if already indexed |

Each filing comes back as `queued` or `already_indexed`. Track progress with `GET /v1/filings/{accession}`. The status goes `pending` → `downloaded` → `chunked` → `embedded` → `indexed`. A new filing can be queried once it reaches `embedded`.

To add a company to the dropdown, add it to `src/filinglens/companies.py`.

New filings are not in the golden set or the Tier A fixture, so eval and CI results do not change.

### All endpoints

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/v1/diligence/query` | ask a question |
| `POST` | `/v1/filings/refresh` | fetch and ingest the latest 10-Ks |
| `GET` | `/v1/filings` | list filings and status, optional `?ticker=` |
| `GET` | `/v1/filings/{accession}` | one filing's status, chunk and vector counts |
| `GET` | `/v1/companies` | companies in the dropdown |
| `GET` | `/healthz`, `/readyz` | liveness, readiness |

---

## Evaluation

40 golden questions: 36 answerable, 4 unanswerable, split into dev and test.

| Tier | When | Model calls | Purpose |
|---|---|---|---|
| **A** | every PR | replayed from recorded cassettes, no network | gates merges |
| **B** | 1st and 15th of each month, 06:00 IST, or manual | live DeepSeek, 3 repeats | catches model drift |

Each run is checked against `metrics.baseline.json`. A run fails when a metric drops more than 0.02 below the baseline, or falls under its floor. Hard gates fail it at once: invalid schema, a cited chunk that was not retrieved, a quote that is not verbatim, or a cassette miss.

```bash
python -m filinglens.eval fixture-load
python -m filinglens.eval run --tier A --name my-run              # offline, about 5 min on CPU
python -m filinglens.eval run --tier B --repeats 3 --name live    # live, costs tokens
```

| Exit code | Meaning |
|---|---|
| 0 | pass |
| 1 | regression or floor failure |
| 2 | hard-gate failure |
| 3 | unusable baseline |

---

## Results

Real runs. Run IDs are in [`docs/reports/final_report.md`](docs/reports/final_report.md).

| Metric (Tier A baseline, 40 questions) | Value |
|---|---|
| Recall@10 / MRR | 0.764 / 0.605 |
| Answered (answerable questions) | 32 of 36 |
| Groundedness (LLM judge) | 58 of 60 claims |
| Unanswerable → `not_disclosed` | 4 of 4 |
| Retrieval p95 / end-to-end p95 (CPU laptop) | 2.5 s / 3.3 s |
| Ingest embedding, 2693 chunks: CPU / RTX 4050 (Docker) | 303 s / 17 s |

Latest live Tier B run (3 repeats, gate passed):

| Metric | Run | Baseline |
|---|---|---|
| Groundedness | 0.962 | 0.967 |
| Citation precision | 0.737 | 0.739 |
| Answered rate | 0.889 | 0.889 |
| Abstention rate | 1.000 | 1.000 |

---

## Development

```bash
uv venv .venv --python 3.12
uv pip install --index-strategy unsafe-best-match \
  --extra-index-url https://download.pytorch.org/whl/cpu -e ".[dev]"

ruff check . && ruff format --check . && mypy && pytest -q
```

GPU ingest, for ingest embedding only (RTX 4050: 17 s vs 303 s on CPU, same vectors). In Docker, with the GPU worker image:

```bash
docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm --no-deps -T worker python -m filinglens.cli ingest --all --eager
```

Or in a CUDA venv:

```bash
uv venv .venv-gpu --python 3.12
uv pip install --python .venv-gpu --torch-backend cu130 -e .
EMBED_DEVICE=auto .venv-gpu/bin/python -m filinglens.cli ingest --all --eager
```

The venv path needs `DATABASE_URL`, `SEC_USER_AGENT` and `DATA_DIR` set. `scripts/gpu_check.ps1` (Windows) or `scripts/gpu_check.sh` (Linux) checks the whole GPU path. See [`STARTUP.md`](STARTUP.md).

---

## Project layout

```
src/filinglens/
├── ingest/       EDGAR client, Item parser, chunker, pipeline
├── retrieval/    hybrid SQL search, reranker, retriever service
├── agents/       LangGraph pipeline, LangChain tool query_10k_diligence
├── llmops/       Portkey client with cassettes, prompts, pricing, MLflow registry
├── eval/         golden set, metrics, judge, Tier A/B runner, gate, fixture, CLI
├── api.py        /healthz, /readyz, POST /v1/diligence/query
├── filings_api.py  refresh, filing status, companies
├── companies.py  tickers and CIKs for the refresh dropdown
├── cli.py        migrate, ingest, report
└── verify.py     citation verifier
eval/             golden questions, frozen fixture, cassettes, retrieval config
prompts/          answer and judge prompts
config/           Portkey config, model prices
docker/           MLflow image, Postgres init
docs/             runbook, benchmarks, reports
.github/workflows ci.yml (PR gate), tier-b.yml (live drift check)
```

---

## Known limits

- The test split was reused after a design choice, so test numbers are not fully held out. A separate held-out set on later filings (MSFT, NVDA) was run once: Recall@10 0.765, groundedness 0.95, answered 14 of 17 (draft labels, `eval/golden/heldout_v1.jsonl`).
- The judge and the generator come from the same model family.
- The sample is small. One retrieval miss moves Recall@10 by about 0.028, which already fails the 0.02 tolerance.
- Rerank and query embedding run on CPU, about 3 to 4 s per query on a laptop.

---

## Documentation

| Doc | What it covers |
|---|---|
| [`STARTUP.md`](STARTUP.md) | setup from a clean clone, GPU ingest, troubleshooting |
| [`docs/runbook.md`](docs/runbook.md) | operating, triage, registry, baseline rules |
| [`docs/benchmarks.md`](docs/benchmarks.md) | measured numbers with run IDs |
| [`docs/reports/final_report.md`](docs/reports/final_report.md) | results and open items |
| [`.kiro/specs/filinglens/`](.kiro/specs/filinglens/) | requirements, design, tasks |

# FilingLens Design

Traces to `requirements.md` (R-ids in brackets). Six containers only: `postgres`, `redis`, `worker`, `api`, `mlflow`, `portkey`. The eval harness is a CLI that runs in the `api` image, not a service.

## 1. Architecture

```mermaid
flowchart LR
  subgraph Ingest
    EDGAR[(SEC EDGAR)] -->|throttled 5 rps, cached HTML| W[Celery worker]
    W --> PG[(Postgres + pgvector)]
    R[(Redis broker)] --- W
  end
  subgraph Serve
    U[Agent / client] --> API[FastAPI + LangGraph tool]
    API -->|hybrid RRF SQL| PG
    API -->|rerank, in-process| RR[MiniLM cross-encoder]
    API -->|chat completions| PK[Portkey OSS gateway]
    PK -->|retry, timeout| DS[(DeepSeek API)]
  end
  subgraph Lifecycle
    EV[Eval CLI] --> API
    EV --> ML[MLflow 3.x]
    ML --> PG
    API -->|load alias| ML
  end
```

Request path: client, API, embed query (bge-small, in process), one SQL query (dense + lexical + RRF), rerank, DeepSeek via Portkey, citation verifier, response. [R19-R21, R28-R33]

Why this shape: Postgres is the only store (vectors, text, state, eval records). Celery only moves work. Rerank and embed run inside the API and worker processes, so no model-server is needed. [R16, R61]

## 2. Postgres schema (pgvector 0.8+, Postgres 16)

Alembic owns it. [R68] MLflow uses a separate database (`mlflow`) in the same server.

```sql
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE filings (
  filing_id      BIGSERIAL PRIMARY KEY,
  accession      TEXT NOT NULL UNIQUE,
  cik            TEXT NOT NULL,
  ticker         TEXT NOT NULL,
  company        TEXT NOT NULL,
  fiscal_year    INT  NOT NULL,
  period_end     DATE NOT NULL,
  raw_path       TEXT NOT NULL,            -- disk cache, R4
  text_sha256    TEXT,                     -- hash of normalized text; gold offsets bind to it
  status         TEXT NOT NULL DEFAULT 'pending'
                 CHECK (status IN ('pending','downloaded','chunked','embedded','indexed','failed','needs_review')),
  chunker_version TEXT,
  updated_at     TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE sections (
  section_id   BIGSERIAL PRIMARY KEY,
  filing_id    BIGINT NOT NULL REFERENCES filings ON DELETE CASCADE,
  item         TEXT NOT NULL,              -- '1','1A','7','8',...
  title        TEXT,
  start_char   INT NOT NULL,
  end_char     INT NOT NULL,
  UNIQUE (filing_id, item)
);

CREATE TABLE chunks (
  chunk_id      BIGSERIAL PRIMARY KEY,
  chunk_hash    TEXT NOT NULL UNIQUE,      -- R12
  filing_id     BIGINT NOT NULL REFERENCES filings ON DELETE CASCADE,
  section_id    BIGINT NOT NULL REFERENCES sections ON DELETE CASCADE,
  ordinal       INT NOT NULL,
  kind          TEXT NOT NULL CHECK (kind IN ('prose','table','table_part')),
  heading_path  TEXT[] NOT NULL,
  text          TEXT NOT NULL,             -- original, quoted by citations
  embed_text    TEXT NOT NULL,             -- breadcrumb + text, R9
  start_char    INT NOT NULL,
  end_char      INT NOT NULL,
  units         TEXT,
  is_toc        BOOLEAN NOT NULL DEFAULT false,   -- R26
  tsv           TSVECTOR GENERATED ALWAYS AS (to_tsvector('english', embed_text)) STORED
);
CREATE INDEX chunks_tsv_gin   ON chunks USING gin (tsv);
CREATE INDEX chunks_filing_ix ON chunks (filing_id, section_id);

CREATE TABLE embeddings (
  chunk_id   BIGINT NOT NULL REFERENCES chunks ON DELETE CASCADE,
  model_id   TEXT   NOT NULL,              -- 'BAAI/bge-small-en-v1.5@<rev>', R13
  vec        vector(384) NOT NULL,
  PRIMARY KEY (chunk_id, model_id)
);
-- build after bulk load; one partial index per model_id
CREATE INDEX emb_hnsw_bge_small ON embeddings USING hnsw (vec vector_cosine_ops)
  WITH (m = 16, ef_construction = 64) WHERE model_id = 'BAAI/bge-small-en-v1.5@<rev>';

CREATE TABLE dead_letters (
  id BIGSERIAL PRIMARY KEY, filing_id BIGINT REFERENCES filings,
  task TEXT NOT NULL, error_class TEXT NOT NULL, error TEXT NOT NULL,
  created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);  -- R15

CREATE TABLE eval_runs (
  run_id        TEXT PRIMARY KEY,          -- = MLflow run id
  tier          TEXT NOT NULL CHECK (tier IN ('A','B')),
  dataset_hash  TEXT NOT NULL,             -- R44
  retriever_version TEXT NOT NULL,
  git_sha       TEXT NOT NULL,
  seed          INT NOT NULL,
  metrics       JSONB NOT NULL,            -- counts and rates, R41
  passed        BOOLEAN NOT NULL,
  created_at    TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE eval_results (
  run_id TEXT REFERENCES eval_runs ON DELETE CASCADE,
  question_id TEXT NOT NULL,
  split TEXT NOT NULL CHECK (split IN ('dev','test')),
  retrieved_chunk_ids BIGINT[] NOT NULL,
  hit_at_5 BOOLEAN, hit_at_10 BOOLEAN, reciprocal_rank REAL,
  answer JSONB, verdicts JSONB,
  PRIMARY KEY (run_id, question_id)
);

CREATE TABLE llm_calls (
  call_id      BIGSERIAL PRIMARY KEY,
  ts           TIMESTAMPTZ NOT NULL DEFAULT now(),
  purpose      TEXT NOT NULL CHECK (purpose IN ('generate','judge','draft_question')),
  model        TEXT NOT NULL,              -- as returned by the API
  prompt_hash  TEXT NOT NULL,
  prompt_version TEXT,
  tokens_in INT, tokens_out INT, latency_ms INT,
  status       TEXT NOT NULL,              -- ok | retry | error | cache_hit | cassette_hit
  cost_usd     NUMERIC(10,6),              -- computed from a configured price table
  run_id       TEXT,                       -- eval run, if any
  trace_id     TEXT NOT NULL
);  -- R36. Never stores the key or the full prompt.
```

Retrieval SQL (one statement, `:ticker`, `:year`, `:item` optional; `SET LOCAL hnsw.ef_search = 100; SET LOCAL hnsw.iterative_scan = relaxed_order;` first) [R19-R23]:

```sql
WITH dense AS (
  SELECT e.chunk_id, row_number() OVER (ORDER BY e.vec <=> :qvec) AS r
  FROM embeddings e JOIN chunks c USING (chunk_id) JOIN filings f USING (filing_id)
  WHERE e.model_id = :model AND NOT c.is_toc
    AND (:ticker IS NULL OR f.ticker = :ticker)
    AND (:year   IS NULL OR f.fiscal_year = :year)
  ORDER BY e.vec <=> :qvec LIMIT 50
), lex AS (
  SELECT c.chunk_id, row_number() OVER (ORDER BY ts_rank_cd(c.tsv, q, 32) DESC) AS r
  FROM chunks c JOIN filings f USING (filing_id), websearch_to_tsquery('english', :qtext) q
  WHERE c.tsv @@ q AND NOT c.is_toc
    AND (:ticker IS NULL OR f.ticker = :ticker)
    AND (:year   IS NULL OR f.fiscal_year = :year)
  ORDER BY ts_rank_cd(c.tsv, q, 32) DESC LIMIT 50
)
SELECT chunk_id,
       COALESCE(1.0/(60 + d.r),0)*1.0 + COALESCE(1.0/(60 + l.r),0)*0.7 AS rrf
FROM dense d FULL OUTER JOIN lex l USING (chunk_id)
ORDER BY rrf DESC LIMIT 50;
```

The Item filter joins `sections` the same way (omitted above for space). `iterative_scan` is [K] and must be checked in M2 (see Open risks). Tier A swaps the HNSW scan for exact search by running `SET LOCAL enable_indexscan = off` on the fixture DB. [R46]

## 3. Celery task graph

Broker: Redis. No result backend. State in `filings.status`. [R14-R16]

```mermaid
flowchart LR
  A[ingest_filing] --> B[download_filing]
  B --> C[parse_and_chunk]
  C --> D[embed_chunks]
  D --> E[build_indexes_if_ready]
```

| Task | Input | Does | Writes | Retry |
|---|---|---|---|---|
| `ingest_filing(accession)` | accession | Creates the `filings` row if missing, chains the rest. | `filings` | none |
| `download_filing` | accession | Fetch via throttle, cache gzip HTML by accession. | `raw_path`, status `downloaded` | transient: 5x, backoff+jitter |
| `parse_and_chunk` | accession | edgartools Item split, section-aware chunker, TOC flag. | `sections`, `chunks` (`ON CONFLICT (chunk_hash) DO NOTHING`), `text_sha256`, status `chunked` or `needs_review` | parse error: no retry, dead letter |
| `embed_chunks` | accession, model_id | Batch embed chunks lacking a vector for `model_id`. | `embeddings` (`ON CONFLICT DO NOTHING`), status `embedded` | transient: 5x |
| `build_indexes_if_ready` | none | If all filings are `embedded`, create the HNSW index if absent, `ANALYZE`, set `indexed`. | indexes | 2x |

Worker settings: `acks_late=True`, `reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`, Redis visibility timeout 2 h (more than the longest task). Safe because every write is an upsert or a status set. The embedding model loads once per process (`worker_process_init`). Concurrency 2 on CPU. [R14, R18]

Re-index: bump `chunker_version`. New `chunk_hash` values appear, old chunks stay until `reindex --prune` removes the ones of the old version after the new index passes the gate. [R12]

## 4. API and tool contract

FastAPI app. LangGraph is used for one small graph: `retrieve -> generate -> verify`. No agent loop, no planner. The tool wraps the same service function as the REST route. [R58]

```python
from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field

class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

class DiligenceQuery(Strict):
    question: Annotated[str, Field(min_length=8, max_length=1000)]
    tickers: list[str] | None = None            # filter
    filing_years: list[int] | None = None       # e.g. [2025, 2024] for YoY
    items: list[str] | None = None              # '1A','7',...
    top_k: Annotated[int, Field(ge=1, le=20)] = 8

class Citation(Strict):
    ticker: str
    filing_year: int
    section: str                                # e.g. 'Item 7 > Liquidity'
    chunk_id: int
    quote: Annotated[str, Field(min_length=10, max_length=600)]   # verbatim, R31

class Claim(Strict):
    text: str
    citations: Annotated[list[Citation], Field(min_length=1)]     # R30

class DiligenceAnswer(Strict):
    status: Literal["answered", "not_disclosed", "refused"]
    summary: str | None                         # None unless answered
    claims: list[Claim]
    retrieved_chunk_ids: list[int]
    retriever_version: str
    prompt_version: str
    trace_id: str
    latency_ms: dict[str, int]                  # embed, sql, rerank, llm, verify
```

Tool registration:

```python
@tool("query_10k_diligence", args_schema=DiligenceQuery)
def query_10k_diligence(**kw) -> DiligenceAnswer: ...
```

Tool description (what the agent sees): "Answer a private-equity diligence question from the indexed 10-K filings. Returns cited claims or `not_disclosed`. Use filters for company or year."

Verifier (`verify` node, pure code) [R31-R33]:
1. Every `chunk_id` is in `retrieved_chunk_ids`.
2. `normalize(quote) in normalize(chunk.text)`.
3. `ticker` and `filing_year` match the chunk's filing; `section` matches its Item.
4. Drop failing claims. No claims left: `refused`. Zero chunks above the rerank floor, or the model says nothing is supported: `not_disclosed`, `summary=None`.

Generation uses JSON-schema output in DeepSeek JSON mode, one retry on invalid JSON, then `refused`. The prompt tells the model to copy quotes exactly and to say "not disclosed" when the context does not answer. [R29]

Errors: 422 for schema errors, 503 when Portkey or Postgres is down (`readyz` fails), 200 with `status` for refusals. [R60]

## 5. Evaluation harness

CLI: `python -m filinglens.eval run --tier A|B --split dev|test`.

- Dataset: `eval/golden/v1.jsonl`, one line per question: `id, question, type, split, status(draft|approved), gold:[{accession, quote, start, end}]`. Hash of the file plus the `text_sha256` of each filing is the dataset hash. [R37-R39, R44]
- Retrieval metrics computed with the 50% overlap rule on offsets. [R40]
- Judge: DeepSeek `deepseek-reasoner` (different model from the `deepseek-chat` generator), temperature 0 where supported, enum verdicts, verified quotes, cached by `sha256(model, prompt_version, input)`. [R42, R43]
- Cassettes: `eval/cassettes/*.json`, keyed by `sha256(model, prompt, params)`. Replay layer sits in the LLM client (not at the network), so Tier A has no sockets (enforced with a socket-blocking pytest fixture). Miss raises `CassetteMiss`. [R45, R46]
- Gate: `eval/gate.py` loads `metrics.baseline.json`, applies hard gates then the 0.02 tolerance, exits non-zero on failure. [R45, R47]
- Everything logs to MLflow (params: git sha, seeds, dataset hash, retriever version; metrics; per-question table as an artifact). [R51, R64]

CI layout: Tier A runs `ruff`, `mypy --strict`, unit tests, integration tests (Postgres service container with the fixture DB), and the gate. Tier B is a separate workflow with `schedule` and `workflow_dispatch`, and needs `DEEPSEEK_API_KEY` as a CI secret. [R46-R48]

## 6. MLflow tracking and registry lifecycle

Server: `mlflow server --backend-store-uri postgresql://.../mlflow --artifacts-destination /mlartifacts`. Pinned 3.x. [R52]

Lifecycle, with the registered model `filinglens-retriever`: [R53-R56]

```mermaid
stateDiagram-v2
  [*] --> Registered: register config (new version)
  Registered --> Evaluated: Tier A run on dev+test
  Evaluated --> Rejected: gate fails (tag eval_status=failed)
  Evaluated --> Passed: gate passes (tag eval_status=passed)
  Passed --> Staging: alias staging
  Staging --> Production: smoke test OK, owner approves, alias production
  Production --> Production: rollback = move alias to previous version
```

- Promotion script refuses to set `staging` unless the version has `eval_status=passed` and the tagged run's dataset hash equals the current one.
- API loads `models:/filinglens-retriever@production` at startup and every 60 s (alias cache time), keeps the last good config if MLflow is down. [R55]
- Changing the embedding model creates a new version and a new index (`model_id` key). Rollback to the old model works while the old vectors still exist.
- Prompts: `filinglens-answer` and `filinglens-judge` in the Prompt Registry, same alias flow. [R57]

## 7. Portkey gateway config (DeepSeek)

Compose service `portkey` (image `portkeyai/gateway`, pinned tag, port 8787, internal network only). The API talks to it with the OpenAI SDK pointed at `http://portkey:8787/v1`. [R28]

`config/portkey.json`, sent as header `x-portkey-config` by the client (retry and timeout live in this file, not in code):

```json
{
  "retry": { "attempts": 3, "on_status_codes": [429, 500, 502, 503, 504] },
  "request_timeout": 60000,
  "strategy": { "mode": "single" },
  "targets": [{ "provider": "deepseek", "override_params": { "temperature": 0 } }]
}
```

Headers per call: `x-portkey-provider: deepseek`, `Authorization: Bearer ${DEEPSEEK_API_KEY}`, `x-portkey-config: <json above>`, `x-portkey-trace-id: <trace_id>`. Model ids come from env (`GENERATOR_MODEL=deepseek-chat`, `JUDGE_MODEL=deepseek-reasoner`), not from the gateway file. Exact header and config key names must be checked against the pinned image in M1 [K]. No fallback target in v1 (a second provider needs another key and is not approved). Persistent analytics are not available in OSS, so cost and latency go to `llm_calls` and MLflow. [R36, R62]

Key handling: the key lives in `.env` (git-ignored) and is injected into the API and worker containers. The gateway receives it per request. A log filter redacts `Authorization`. A pre-commit/CI secret scan blocks `sk-` patterns. [R62]

## 8. Failure handling and rollback

| Failure | Detection | Response |
|---|---|---|
| EDGAR 403/429/5xx | HTTP status | Backoff with jitter, 5 tries, then status `failed` + `dead_letters`. Throttle is shared, so no burst. [R3, R14] |
| Parse error or empty Item | Exception or length check | No retry. Dead letter, or `needs_review` with a log line. Fix parser, re-run the task. [R11, R15] |
| Worker killed mid-task | `acks_late` redelivery | Task reruns. Upserts make it safe. [R12] |
| Duplicate task | Same accession twice | No-op by `chunk_hash` and `ON CONFLICT`. [R12] |
| Embedding model changed | New `model_id` | New vectors and index. Old index stays until prune. [R13] |
| DeepSeek 429/5xx/timeout | Portkey retries, then error | API returns `refused` with `reason=llm_unavailable`, 503 only if Portkey itself is down. Logged in `llm_calls`. |
| Invalid LLM JSON | Pydantic validation | One retry, then `refused`. |
| Bad citation | Verifier | Claim dropped; no claims left: `refused`. [R32] |
| MLflow down | Alias fetch error | Keep last loaded config, `readyz` shows `degraded`. Eval and promotion stop. |
| Retrieval regression after promotion | Tier B drift alert, smoke test fail | Move alias `production` to the previous version (one command, in runbook). No data change. [R56] |
| Bad re-index | Gate fails on new `chunker_version` | Old chunks are still there. Point `ACTIVE_CHUNKER_VERSION` back and skip prune. [R12] |
| Cassette miss in CI | `CassetteMiss` | Test fails. Re-record locally with live key, review the diff, commit. [R46] |

Rollback order: alias first (seconds), config next, data last. Data is append-only until an explicit prune.

## Open risks

1. **Portkey OSS header and config names** are from memory [K]. Verify against the pinned image in M1 before writing the client.
2. **DeepSeek JSON mode and temperature**: the reasoner model may ignore `temperature` and may not support JSON mode. If so, the judge falls back to `deepseek-chat` with a different prompt, and the family-bias risk gets worse. Check in M3.
3. **`hnsw.iterative_scan`** (pgvector 0.8+) is unverified. Fallback: pre-filter by `filing_id` set with a btree, or exact scan (the corpus is small, so exact scan may be fast enough, and then HNSW may be unneeded; measure before deciding).
4. **Partial HNSW index per `model_id`** needs the query to repeat the same `WHERE model_id = ...` literal. Planner use must be checked with `EXPLAIN`.
5. **Rerank on the API process** competes with request handling for CPU. If p95 misses R24, run rerank in a thread pool with a bound, not a new service.
6. **Generated `tsv` column** from `embed_text` includes the breadcrumb, which boosts ticker and Item words. Check that it does not distort lexical ranking.
7. **Cassettes record DeepSeek output**: reviewable but large in git. Keep them small (dev + test, 40 questions, 2 call types).
8. **Cost estimate** needs a price table that the owner must confirm; DeepSeek prices change.

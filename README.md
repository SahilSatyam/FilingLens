# FilingLens

Question answering over SEC 10-K filings for due diligence. Every claim in an answer cites a verbatim quote from a filing, and code checks each quote before the answer is returned. If the filings do not answer the question, the answer is `not_disclosed`.

Corpus: six 10-K filings (Apple, Johnson & Johnson, Exxon Mobil, JPMorgan Chase, and Weyco Group for two years).

## How it works
```
EDGAR -> Celery worker -> Postgres + pgvector        (ingest: download, split Items, chunk, embed)
question -> FastAPI -> embed -> hybrid SQL (dense + lexical + RRF) -> MiniLM rerank
         -> DeepSeek via Portkey (JSON) -> verifier -> answer with citations
MLflow: eval runs, retriever config versions (staging / production), prompts
CI: Tier A replays recorded LLM answers offline on a frozen corpus and gates every PR
```
Six containers, started with one command: postgres, redis, worker, api, mlflow, portkey.

The verifier keeps a claim only if all of these hold:
- the cited chunk was retrieved;
- the quote is in that chunk word for word;
- the ticker and year match;
- every figure in the claim appears in the quote.

## Results (real runs, details and run IDs in `docs/reports/final_report.md`)
| Metric (Tier A baseline, 40 questions) | Value |
|---|---|
| Retrieval Recall@10 / MRR | 0.764 / 0.605 |
| Answered (answerable questions) | 32 of 36 |
| Groundedness (LLM judge) | 58 of 60 claims |
| Unanswerable questions answered `not_disclosed` | 4 of 4 |
| Retrieval p95 / end-to-end p95 (CPU laptop) | 2.5 s / 3.3 s |
| Ingest embedding, 2693 chunks: CPU / RTX 4050 | 234 s / 17 s |

Limits:
- The test split was used again after a design choice, so test numbers are not held out.
- The judge and the generator are the same model family.
- CI (lint, types, tests, offline Tier A gate) is green on GitHub. The nightly live Tier B workflow needs the DeepSeek key as a repository secret, so it has only been run locally.

## Quick start
Needs Docker Desktop (Compose v2), Python 3.12 and `uv`.
```
# .env (git-ignored): SEC_USER_AGENT, POSTGRES_PASSWORD, DEEPSEEK_API_KEY, LOG_LEVEL=INFO
mkdir data/raw
docker compose up -d --build
docker compose exec worker python -m filinglens.cli ingest --all
curl -s localhost:8000/readyz
curl -s localhost:8000/v1/diligence/query -H "content-type: application/json" \
  -d '{"question": "How many full-time equivalent employees did Weyco Group have?", "tickers": ["WEYS"]}'
```
Development:
```
uv venv .venv --python 3.12
uv pip install --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu -e ".[dev]"
ruff check . && ruff format --check . && mypy && pytest -q
python -m filinglens.eval run --tier A      # offline gate on the frozen fixture (runbook section 4)
```

## Layout
```
src/filinglens/
  ingest/      EDGAR client, Item parser, chunker, pipeline
  retrieval/   hybrid SQL search, reranker, retriever service
  agents/      LangGraph pipeline, LangChain tool query_10k_diligence
  llmops/      Portkey client with cassettes, prompts, pricing, MLflow registry
  eval/        golden set, metrics, judge, Tier A/B runner, gate, fixture, CLI
  api.py       /healthz, /readyz, POST /v1/diligence/query
  verify.py    citation verifier
eval/          golden questions, frozen fixture, cassettes, retrieval config
prompts/       answer and judge prompts
docs/          runbook, reports (M1 to M4, final report), specs in .kiro/specs
```

## More
- Benchmarks with run IDs: `docs/benchmarks.md`
- Operating it: `docs/runbook.md`
- What was measured and what is still open: `docs/reports/final_report.md`
- Requirements, design and tasks: `.kiro/specs/filinglens/`


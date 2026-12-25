# FilingLens

Async SEC 10-K due-diligence RAG and LLMOps pipeline.

**Stack:** Python, Celery + Redis, PostgreSQL / pgvector, LangChain / LangGraph, MLflow, Portkey, pytest, Ruff.

## What it does
- **Ingest:** Celery workers fetch, parse and section-chunk 10-K filings, then batch-embed into pgvector.
- **Retrieve:** hybrid BM25 + dense search, then cross-encoder re-ranking.
- **Agents:** structured LangChain / LangGraph tool outputs for diligence workflows.
- **LLMOps:** MLflow tracks chunking/embedding experiments and promotes prompts/models in its registry. Portkey gateway handles routing, caching, latency and cost telemetry.
- **Eval:** golden-dataset harness measures Recall@K, Precision@K and LLM-as-judge groundedness. Runs as pytest / Ruff CI gates.

## Layout
```
src/filinglens/
  ingest/     Celery tasks: parse, chunk, embed
  retrieval/  hybrid search, re-ranker
  agents/     LangGraph tools
  llmops/     MLflow + Portkey
  eval/       metrics, golden-set runner
tests/golden/ golden dataset
```

## Dev
```
docker compose up -d   # postgres+pgvector, redis
pip install -e ".[dev]"
ruff check . && pytest
```
Status: scaffold.

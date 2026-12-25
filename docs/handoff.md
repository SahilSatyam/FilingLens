# FilingLens handoff (2026-12-25)

Read first: `.kiro/steering/standards.md`, `.kiro/specs/filinglens/tasks.md`, `design.md`, `requirements.md`.

## Rules that bind
- Never `git push`. Commit locally only. Ask the owner before any push.
- DeepSeek is the LLM, called through the Portkey gateway. The key lives only in `.env` (git-ignored). Never print it or commit it.
- No fake metrics. Every number comes from a real run.
- `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` must pass before each commit.
- Do not start a milestone before the previous one is closed. M2 closes only after the owner approves the golden set (T2.6).

## State
| Item | State |
|---|---|
| M1 | Closed |
| Docker follow-up | Done. See `docs/reports/docker_followup_result.md` |
| M2 T2.1 to T2.5, T2.7 | Done, committed locally |
| M2 T2.6 | Owner review pending. Blocks everything below |
| M2 T2.8 to T2.11 | Not started |
| M3, M4, final review, README rewrite | Not started |

Local commits ahead of `origin/main` (not pushed): `eaf72cb` retrieval + golden tools + metrics, `88a12f8` 40 draft questions, plus a format commit. A git bundle carries them: `FilingLens-handoff.bundle`.

## What exists (M2)
- `src/filinglens/retrieval/search.py`: one SQL statement, dense + lexical + RRF, filters (ticker, year, Item), `SET LOCAL hnsw.ef_search` and `hnsw.iterative_scan`. `SearchParams` holds the tunable knobs.
- `retrieval/rerank.py`: MiniLM-L6 cross-encoder. `retrieval/service.py`: `retrieve()` with per-stage timings.
- `eval/metrics.py`: span metrics (50% overlap rule), hand-computed tests.
- `eval/golden.py`, `eval/frozen.py`: schema, loader, dataset hash, offset validator, frozen text rebuild from `data/raw`.
- `scripts/golden_build.py`: builds `eval/golden/v1.jsonl` from drafts. `docs/reports/m2_golden_review.md`: review sheet for the owner.
- `tests/test_retrieval_corpus.py` runs on the real indexed corpus DB and skips if it is not indexed.

## Findings so far
- Corpus indexed: 6 filings, 136 sections, 2693 chunks, 2693 embeddings. Chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`. Clean ingest 468 s on CPU (R17).
- The partial HNSW index is used for the dense leg, also without forcing it. `iterative_scan` modes off, strict_order and relaxed_order all return full top-k with three filters.
- One query measured at embed 29 ms, SQL 14 ms. This is not the R24 measurement. Measure p50/p95 over the dev set.
- Portkey image 1.15.2 works with DeepSeek from inside the compose network (200, retry header 200, timeout header 408). From the Windows host, a POST to `localhost:8787` was reset. Do not use the host port for POSTs.
- The mlflow image needed `psycopg[binary]` (SQLAlchemy 2.1 uses psycopg v3). Fixed.
- Golden set: 40 drafts (10 dev, 30 test, 4 unanswerable, 5 Weyco cross-year, 14 lookup, 9 multi_section, 8 table). Dev has one unanswerable (q37). All `status=draft`.

## Setup on the new machine
1. Install Docker Desktop, Python 3.12, `uv`, git.
2. Clone from the bundle or the remote: `git clone FilingLens-handoff.bundle FilingLens` (then `git checkout main`).
3. Create `.env` with: `SEC_USER_AGENT`, `POSTGRES_PASSWORD` (no `@ : / # ?`), `DEEPSEEK_API_KEY`, `LOG_LEVEL=INFO`. Use a NEW DeepSeek key (the old one was pasted into a chat; rotate it).
4. `mkdir data/raw`, then `docker compose up -d --build`. All six services must be healthy.
5. `uv venv .venv --python 3.12` then `uv pip install --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu -e ".[dev]"`.
6. Set `DATABASE_URL=postgresql://filinglens:<pw>@127.0.0.1:5432/filinglens` and `TEST_DATABASE_ADMIN_URL=postgresql://filinglens:<pw>@127.0.0.1:5432/postgres`.
7. `docker compose exec worker python -m filinglens.cli ingest --all` (about 8 min). Check chunk-hash md5 matches the value above.
8. `pytest -q`. Everything should pass.

## Next steps, in order
1. Owner: review `docs/reports/m2_golden_review.md`, set `status` to `approved` in `eval/golden/v1.jsonl`. Re-run `pytest tests/test_golden.py`.
2. T2.8: eval CLI for retrieval only on dev. Tune `ef_search`, RRF weights, candidates on dev only. Log to MLflow (`http://localhost:5000`) and `eval_runs`. Retrieve with reranker and without; report both.
3. T2.9: `ts_rank_cd` vs pg_search BM25 on lexical Recall@50, throwaway container, not in compose. Write `docs/reports/m2_lexical.md`.
4. T2.10 optional: bge-reranker-base A/B. Adopt only with owner approval.
5. T2.11: run the test split once with frozen config.
6. Close M2: run its 8 verification checks, replace R50 floors for retrieval with "measured minus approved band", and ask the owner to confirm R24.
7. M3, then M4, then an independent review (fresh agent, adversarial), then rewrite `README.md`. Tick tasks in `tasks.md` as each closes.

## Gotchas
- PowerShell: no `&&`. Use `;`. Quote args carefully when calling `curl.exe`.
- `parse_filing` output is the frozen text. Its sha256 must equal `filings.text_sha256`. Gold offsets bind to it.
- Host memory is tight. Run targeted tests. Do not start wide sub-agent waves.
- Compose containers read `.env` only at start. After changing the key, run `docker compose up -d`.
- Workers drafted the golden questions. Do not mark any question approved yourself.

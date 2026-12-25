# FilingLens handoff (updated 2026-12-25, after M2 runs)

Read first: `.kiro/steering/standards.md`, `.kiro/specs/filinglens/tasks.md`, `design.md`, `requirements.md`, `docs/reports/m2_summary.md`.

## Rules that bind
- Never `git push` without asking the owner. Commit locally, atomic conventional commits.
- DeepSeek is the LLM, called through the Portkey gateway. The key lives only in `.env` (git-ignored). Never print or commit it.
- No fake metrics. Every number comes from a real run, with its MLflow run ID.
- `ruff check`, `ruff format --check`, `mypy --strict`, `pytest` pass before each commit.
- Do not start a milestone before the previous one is closed. Do not edit `status` of golden questions.

## State
| Item | State |
|---|---|
| M1 | Closed |
| Docker follow-up | Done (`docs/reports/docker_followup_result.md`) |
| M2 T2.1 to T2.11 | Done and ticked in `tasks.md` |
| M2 closure | Waits for 2 owner decisions (below) |
| M3, M4, final review, README rewrite | Not started |

## M2 results (real runs, MLflow experiment `filinglens-retrieval`)
Frozen config `eval/retrieval_config.json`: ef_search 100, candidates 50, w_dense 1.0, w_lex 0.7, lexical websearch, rerank MiniLM-L6 with rerank_n 30, top_k 10.

| Split | Questions | Recall@5 | Recall@10 | MRR | MLflow run |
|---|---|---|---|---|---|
| dev | 9 | 0.611 | 0.778 | 0.529 | `78563a711d89425c8c09ec3b172256e3` |
| test (run once) | 27 | 0.685 | 0.704 | 0.628 | `8e216c53d5e04a6e9f26f64cf632d5f7` |

Latency (R24) on the first machine, CPU: total p50 1.85 s, p95 2.38 s; rerank is 97% of it. Target was p95 1.5 s: missed.

Findings that change later work:
- The lexical leg returns zero rows for every question (websearch ANDs all words). Search is effectively dense + rerank. BM25 beat OR-`ts_rank_cd` standalone (Recall@50 0.83 vs 0.72, n=9) but was not adopted (needs a second Postgres image). See `m2_lexical.md`.
- bge-reranker-base gave no gain and was 3 to 8 times slower. Not adopted.
- 7 of 27 test questions have no hit in the top 10. Failure analysis is the next quality lever.
- The test split was run once. `retrieval_eval run --split test` refuses a second run without `--force`. Do not tune on test.

## Owner decisions still open (needed to close M2)
1. R24: revise to the measured p95 (about 2.4 s), or try a cheaper rerank (`rerank_n=15`, 256-token limit) and re-tune on dev.
2. R50 floors: guessed Recall@10 >= 0.85 fails (0.704 measured). Proposal: measured minus 0.10, giving Recall@10 >= 0.60 and MRR >= 0.53. Edit `requirements.md` only after the owner approves a band.
3. Lexical leg: keep, switch to OR, or add BM25.

## What exists
- Retrieval: `src/filinglens/retrieval/{search,rerank,service}.py` (one SQL for dense + lexical + RRF, filters, ef_search, iterative_scan, `lexical_mode`).
- Eval: `eval/{metrics,golden,frozen,retrieval_eval}.py`. CLI: `python -m filinglens.eval.retrieval_eval run|tune`. Logs to MLflow, `eval_runs`, `eval_results`.
- Golden set: `eval/golden/v1.jsonl` (40, all approved), `scripts/golden_build.py`.
- Scripts: `scripts/lexical_compare.py` (needs the throwaway ParadeDB container, command in the file), `scripts/rerank_ab.py`.
- Tests: 58 pass. `tests/test_retrieval_corpus.py` needs the indexed corpus DB and skips without it.
- `pyproject.toml` does not yet list `mlflow-skinny`. Add `mlflow-skinny==3.19.0` to an `eval` extra (it was installed by hand into `.venv`).

## Setup on the new machine
1. Install Docker Desktop, Python 3.12, `uv`, git. `git pull`.
2. Create `.env`: `SEC_USER_AGENT`, `POSTGRES_PASSWORD` (no `@ : / # ?`), `DEEPSEEK_API_KEY` (use a NEW key; the old one was pasted in a chat), `LOG_LEVEL=INFO`.
3. `mkdir data/raw`, `docker compose up -d --build`. All six services must be healthy (the mlflow image is fixed to use psycopg v3).
4. `uv venv .venv --python 3.12`, then `uv pip install --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu -e ".[dev]" mlflow-skinny==3.19.0`.
5. Set `DATABASE_URL`, `TEST_DATABASE_ADMIN_URL` (user `filinglens`, host `127.0.0.1:5432`) and `MLFLOW_TRACKING_URI=http://localhost:5000`.
6. `docker compose exec worker python -m filinglens.cli ingest --all` (about 8 min). Expect 6 filings, 136 sections, 2693 chunks, chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`. If the md5 differs, the frozen text changed and the golden offsets are invalid: stop.
7. `pytest -q` (58 pass). Latency numbers will differ per machine; re-measure R24 there if the owner asks.

## Next steps, in order
1. Get the owner's answers to the 3 decisions above. Apply them (R24 and R50 edits in `requirements.md`, tick M2 verification, mark M2 closed in `tasks.md`).
2. M3 (T3.1 to T3.10): LLM client to Portkey with `llm_calls` logging and key redaction, prompts, Pydantic schemas, verifier, LangGraph, FastAPI, judge, calibration (owner labels pairs), live eval on dev, cassettes, JSON-mode check. Portkey header names that worked are in `docs/runbook.md` section 7 and `scripts/portkey_smoke.sh`. Call Portkey over the compose network (`http://portkey:8787`); host POSTs to `localhost:8787` were reset on Windows.
3. M4 (T4.1 to T4.9): eval CLI tiers, cassettes, fixture DB, gate, baseline, CI, registry, runbook, secret scan.
4. Independent adversarial review by a fresh agent, then rewrite `README.md`. Fix `docs/adlc` if still stale.

## Gotchas
- PowerShell: no `&&`, use `;`. Quote `curl.exe` args with care.
- `parse_filing` output is the frozen text; its sha256 must equal `filings.text_sha256`.
- Compose containers read `.env` only at start. After changing the key run `docker compose up -d`.
- Host memory is tight on the first machine. Avoid wide sub-agent waves and overlapping model runs (overlap distorted latency in the reranker A/B).
- Owner tasks that workers cannot do: T3.8 judge labels, approving golden changes, approving floors and bands.

# FilingLens Tasks

Four milestones. A milestone closes only when all its verification checks pass. Do not start a milestone before the previous one is closed. Each task cites requirement IDs from `requirements.md`. Design sections are in `design.md`.

Rules for every task: tests ship with the code; `ruff`, `mypy --strict`, `pytest` pass; commit locally; never `git push`. [R65, R67]

## M1: Ingestion foundation

Goal: the 6 filings are downloaded, split into Items and chunks, embedded, and stored, repeatably.

- [x] T1.1 Repo skeleton: `pyproject.toml` (Python 3.11, pinned deps), `ruff`/`mypy` config, structured JSON logging, settings via Pydantic from env, `.env.example` (all vars, no values). [R62, R63, R65]
- [x] T1.2 `docker-compose.yml` with `postgres` (pgvector image, pinned), `redis`, `worker`, `api` (stub `/healthz`), `mlflow`, `portkey`. Second database `mlflow` created at init. [R61, R52]
- [x] T1.3 Alembic migration for `filings`, `sections`, `chunks`, `embeddings`, `dead_letters`, `llm_calls`, `eval_runs`, `eval_results`. Test: apply on an empty DB, assert schema. [R68, R6, R12, R13]
- [x] T1.4 EDGAR client: `User-Agent`, gzip, shared 5 rps throttle, disk cache by accession. Test with a local HTTP stub (unit) and one live fetch of the 6 filings (manual). [R2, R3, R4]
- [x] T1.5 Parser: edgartools Item split with the lxml fallback; TOC flag; empty/short Item warning and `needs_review`. Log Item lengths for all 6 filings. [R1, R5, R11, R26]
- [x] T1.6 Chunker: section-aware prose chunks (~400 tokens), table-per-chunk, row-group split with repeated header and units, breadcrumb, offsets, `chunker_version`, `chunk_hash`. Unit tests on hand-built HTML covering: table with units, table over the limit, Item boundary, footnote attached. [R5-R10, R12]
- [x] T1.7 Embedding module: bge-small with query prefix for queries only, batch, model loaded once, `model_id` includes revision. [R13, R18, R66]
- [x] T1.8 Celery app and the five tasks of design section 3, with `acks_late`, retry policy, dead letters, status transitions. [R14-R16]
- [x] T1.9 CLI `ingest --all` and `ingest --accession`. Integration test: ingest a small fixture filing twice against real Postgres, assert row counts and hashes are unchanged on the second run. [R12]
- [x] T1.10 Verify the Portkey OSS image: start it, send one OpenAI-style request to DeepSeek with the real key, record the header names that worked in `docs/runbook.md`. [R28]

**M1 verification checks**
1. `docker compose up` starts all 6 services healthy from a clean checkout. [R61]
2. `ingest --all` completes for all 6 filings; `filings.status = 'indexed'` or `needs_review` (with logged reason) for each. [R16]
3. A second `ingest --all` changes zero rows (compare table counts and a hash of `chunk_hash` values). [R12]
4. Kill the worker mid-embed (`docker kill`), restart, rerun: final counts equal a clean run. [R12, R14]
5. SQL check: no chunk spans two Items; every table chunk has units or `units IS NULL` flagged in a report. [R5, R7]
6. Item-length report for 6 filings committed to `docs/reports/m1_items.md`, from the real run. [R11]
7. Measured ingest time recorded; R17 target confirmed or revised by the owner. [R17]
8. `ruff`, `mypy --strict`, `pytest` green. [R65]

## M2: Retrieval and evaluation dataset

**Status: closed 2026-12-25.** All 8 checks pass; evidence in docs/reports/m2_summary.md.

Goal: hybrid retrieval works, is measured on an owner-approved golden set, and the lexical choice is tested.

- [x] T2.1 Retrieval SQL (dense + lexical + RRF) with filters, `ef_search`, and `iterative_scan` check. `EXPLAIN` test that the partial HNSW index is used. [R19, R20, R22, R23]
- [x] T2.2 Reranker module (MiniLM-L6) over the top 30 to 50. [R21]
- [x] T2.3 Retriever service function with timings per stage. [R24]
- [x] T2.4 Golden set tooling: schema, loader, hash, offset validator (every gold quote must match the frozen text at its offsets). [R37, R38, R44]
- [x] T2.5 Draft golden questions from raw filings (not from indexed chunks), 40 total: 10 dev, 30 test, at least 4 unanswerable, cross-year on Weyco. Paraphrase questions. Mark all `status=draft`. [R37, R39]
- [x] T2.6 Owner review of all drafts. Only `approved` rows count. (Owner task; workers wait.) [R39]
- [x] T2.7 Metrics module: Recall@5, Recall@10, MRR, Precision@K, overlap rule. Unit tests with hand-computed cases written from scratch. [R40, R41]
- [x] T2.8 Retrieval-only eval run on dev, logged to MLflow and `eval_runs`. Tune `ef_search`, RRF weights, candidate counts on dev only. [R23, R44, R51]
- [x] T2.9 Lexical comparison: `ts_rank_cd` vs pg_search BM25 (pinned, separate throwaway container, not in compose) on lexical Recall@50. Write the result and decision to `docs/reports/m2_lexical.md`. [R27]
- [x] T2.10 Optional A/B: bge-reranker-base offline, report nDCG gain against latency. Adopt only with owner approval. [R21]
- [x] T2.11 Run on test split once, with config frozen, and log it. [R44]

**M2 verification checks**
1. Retrieval returns the full `top_k` with each filter combination (ticker, year, Item) on a test list of queries. [R22]
2. `EXPLAIN` shows the HNSW index used (or the report states why exact search was chosen). [R19]
3. Owner has approved 40 questions; the gold-offset validator passes on all of them. [R38, R39]
4. Metric unit tests pass, with hand-computed expected values. [R41]
5. Dev and test Recall@5/@10 and MRR are in MLflow with counts, from real runs. [R41, R51]
6. Retrieval p50/p95 measured on the owner's machine; R24 confirmed or revised. [R24]
7. `docs/reports/m2_lexical.md` exists with the measured comparison. [R27]
8. Floors in R50 replaced by "measured minus owner-approved band" for retrieval metrics. [R50]

## M3: Generation, citations and the API

**Status: closed 2026-12-25.** Owner decisions applied (judge labels approved, agreement level 0.90, R25 = 3.34 s, price table). Evidence: `docs/reports/m3_summary.md`. Informational only, not gating on their own: latency, cost, per-question citation counts. Groundedness gates via the baseline, with the bias caveat in the final report.

Goal: grounded answers through DeepSeek and Portkey, verified in code, served by FastAPI and as a LangChain tool.

- [x] T3.1 LLM client: OpenAI SDK to Portkey, headers per design section 7, `llm_calls` logging, key redaction, replay/record mode switch. [R28, R35, R36, R62]
- [x] T3.2 Prompts `filinglens-answer` and `filinglens-judge` as files plus registry registration. [R29, R34, R57]
- [x] T3.3 Pydantic schemas of design section 4. Unit tests: extra field rejected, empty citations rejected. [R30, R59]
- [x] T3.4 Verifier module (pure code) with unit tests for: missing chunk ID, non-verbatim quote, wrong year, all claims dropped, empty retrieval. [R31-R33]
- [x] T3.5 LangGraph graph `retrieve -> generate -> verify`; `refused` and `not_disclosed` paths. [R29, R32, R33]
- [x] T3.6 FastAPI routes `/v1/diligence/query`, `/healthz`, `/readyz`; LangChain tool `query_10k_diligence` over the same function. [R58-R60]
- [x] T3.7 Judge module: per-claim enum verdicts, verified evidence quotes, cache, score in code. [R42, R43]
- [x] T3.8 Judge calibration: hand-label 30 to 50 (claim, context) pairs (owner or approved worker draft with owner check), report agreement. [R43]
- [x] T3.9 End-to-end eval (live) on dev: groundedness, citation precision, abstention rate. Record cassettes. [R41, R46]
- [x] T3.10 Check DeepSeek JSON mode and temperature support for both models; record in `docs/runbook.md`. [R35]

**M3 verification checks**
1. `curl` of 5 sample questions returns schema-valid answers; every quote is a verbatim substring of its cited chunk (script check, not eyeballing). [R30, R31]
2. All 4+ unanswerable questions return `not_disclosed` with no figures. [R33, R45]
3. Verifier unit tests pass for all listed failure cases. [R32]
4. `llm_calls` has a row per LLM call; `grep` of logs, DB, MLflow and cassettes finds no key material. [R36, R62]
5. Judge calibration agreement is recorded; if it is below an owner-approved level, the judge does not gate. [R43]
6. End-to-end p50/p95 measured; R25 confirmed or revised. [R25]
7. Tool works from a LangChain agent smoke script with the same output schema as REST. [R58]
8. `/readyz` fails when Portkey is stopped and recovers when started. [R60]

## M4: Lifecycle, CI gate and hardening

**Status: tasks done 2026-12-25; checks recorded in `docs/reports/m4_summary.md`.** Not closed by a real GitHub run: CI (checks 1, 7 on a PR, check 4 as the nightly job) was never run on GitHub. Check 1's `ef_search=1` example cannot fail Tier A (exact search on the fixture); a broken RRF weight run was used instead.

Goal: promotions and PRs are gated by real, reproducible evaluation.

- [x] T4.1 Eval CLI (`run --tier`), MLflow logging, dataset hash, seeds. [R44, R51, R64]
- [x] T4.2 Cassette record/replay with `CassetteMiss`; socket-blocking fixture for Tier A. [R45, R46]
- [x] T4.3 Fixture DB for Tier A (frozen chunks and vectors from a real run, committed or built deterministically) and the flat exact search switch. [R46]
- [x] T4.4 Gate script: hard gates, baseline compare with 0.02 tolerance, exit codes. Tests: pass, each hard-gate failure, tolerance edge. [R45, R47]
- [x] T4.5 First baseline: run on the approved set, write `metrics.baseline.json` with the run ID, set floors with the owner. [R49, R50]
- [x] T4.6 CI workflow Tier A on PR; Tier B workflow nightly/manual, N=3, drift alert. [R46, R48]
- [x] T4.7 Registry scripts: register, tag, alias `staging`, smoke test, alias `production`, rollback. API loads by alias with cached fallback. [R53-R56]
- [x] T4.8 `docs/runbook.md` updated to match what was built, and every command in it run once. [R56]
- [x] T4.9 Secret scan in pre-commit and CI. [R62]

**M4 verification checks**
1. A PR that degrades retrieval (for example `ef_search=1` or RRF weights broken) fails Tier A. A no-op PR passes. Both runs linked from the PR. [R47]
2. A PR that makes an unanswerable question return a figure fails the hard gate. [R45]
3. Tier A runs with network disabled and passes; removing one cassette makes it fail. [R46]
4. Tier B nightly run completes N=3 with spread reported in MLflow. [R48]
5. Promotion script refuses `staging` for a version without `eval_status=passed`. Rollback moves `production` back and `/readyz` shows the old version. [R54, R56]
6. Clean-clone test: `docker compose up`, `ingest --all`, eval Tier A, all pass from the runbook alone. [R61]
7. Baseline file changes only in a PR that cites a run ID. [R49]
8. Final report lists every metric with its MLflow run ID. [R51]

## Traceability

Every R1 to R68 appears in at least one task (a range such as R5-R10 covers each ID in it). Check with `grep -o 'R[0-9]\+' tasks.md | sort -uV` against `requirements.md` during M4. Gaps found there are bugs in this file.

## Open risks

1. **Owner review (T2.6, T3.8) is on the critical path** and cannot be sped up by workers.
2. **edgartools quality** may force more parser work in T1.5 than planned, especially for JPMorgan.
3. **Cassette re-recording costs DeepSeek tokens** whenever a prompt or chunker changes. Keep prompts stable after M3.
4. **Fixture DB (T4.3)** must be a real extract, not a hand-built toy, or Tier A proves little. It also adds repo size.
5. **Small test set (30 test questions)**: differences under about 3 points are noise. The 0.02 tolerance can pass or fail on one question flip; the gate reports counts and the owner decides borderline cases.
6. **Family bias** in the judge (same vendor as the generator) is not removed by calibration. State it in the final report.
7. **Compose boot time and RAM** on the owner's machine are unknown; Postgres, Redis, MLflow, Portkey, a worker and an API with two models loaded could be heavy.





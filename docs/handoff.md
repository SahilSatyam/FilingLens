# FilingLens handoff (updated 2026-12-25, after M4 and the review)

Read first: `docs/reports/final_report.md`, then `docs/runbook.md`, `.kiro/steering/standards.md`, `.kiro/specs/filinglens/tasks.md`.

## State
| Item | State |
|---|---|
| M1, M2, M3 | Closed (owner decisions applied) |
| M4 | Tasks T4.1 to T4.9 done; checks in `docs/reports/m4_summary.md`. GitHub CI green (run 51829778392) |
| Independent review | Done (2 critical, 7 high, 8 medium, 7 low). Critical and most high/medium fixed. Open list in the final report |
| README | Rewritten |

Baseline: `metrics.baseline.json`, Tier A run `6eb14833dd9443df92a44a5b29fa8757`. CI green: run 51829778392.

## Rules
Never `git push` without asking. Key only in `.env`. DeepSeek through Portkey. No fake metrics. ruff, ruff format --check, mypy --strict, pytest before each commit. Do not change golden status. Do not tune on test.

## Next steps (owner picks)
1. Done: `DEEPSEEK_API_KEY` is a repository secret; Tier B runs on the 1st and 15th (06:00 IST) and passed in run 51950452870.
3. A fresh held-out question set (the current test split is tuned on test).
4. Judge hard negatives (at least 10) and a false-supported rate.
5. Optional: R33 relevance floor; nightly HNSW-vs-exact recall check; per-call MLflow logging (R36). GPU ingest embedding is done (venv and Docker, `docs/benchmarks.md`).
6. Rotate the DeepSeek key (it was pasted in a chat).

## Setup on another machine
Follow `docs/runbook.md` section 1. Expect 6 filings, 2693 chunks, chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`. Tier A: runbook section 4.


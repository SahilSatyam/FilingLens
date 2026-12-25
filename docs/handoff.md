# FilingLens handoff (updated 2026-12-25, after M4 and the review)

Read first: `docs/reports/final_report.md`, then `docs/runbook.md`, `.kiro/steering/standards.md`, `.kiro/specs/filinglens/tasks.md`.

## State
| Item | State |
|---|---|
| M1, M2, M3 | Closed (owner decisions applied) |
| M4 | Tasks T4.1 to T4.9 done; checks in `docs/reports/m4_summary.md`. GitHub CI never run |
| Independent review | Done (2 critical, 7 high, 8 medium, 7 low). Critical and most high/medium fixed. Open list in the final report |
| README | Rewritten |

Baseline: `metrics.baseline.json`, Tier A run `8f3ba4d0217c493fa03cbdd35a0fc3e3`.

## Rules
Never `git push` without asking. Key only in `.env`. DeepSeek through Portkey. No fake metrics. ruff, ruff format --check, mypy --strict, pytest before each commit. Do not change golden status. Do not tune on test.

## Next steps (owner picks)
1. Push and watch the first GitHub CI run. Expect possible cassette misses from CPU float differences (Windows vs Ubuntu). If so, re-record on the CI image, or run Tier A in the compose `api` image.
2. Confirm or change the generation floors (baseline minus 0.10).
3. A fresh held-out question set (the current test split is tuned on test).
4. Judge hard negatives (at least 10) and a false-supported rate.
5. Optional: R33 relevance floor; nightly HNSW-vs-exact recall check; per-call MLflow logging (R36); GPU for ingest embedding.
6. Rotate the DeepSeek key (it was pasted in a chat).

## Setup on another machine
Follow `docs/runbook.md` section 1. Expect 6 filings, 2693 chunks, chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`. Tier A: runbook section 4.

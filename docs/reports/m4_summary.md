# M4 summary: lifecycle, CI gate and hardening (2026-12-25)

Host: Windows 11 laptop, CPU only, Docker Desktop. All runs are in MLflow (`http://localhost:5000`), experiments `filinglens-tier-a`, `filinglens-tier-b`, `filinglens-registry`, and in the `eval_runs` table of the database each run used.

## What was built
| Task | Built | Where |
|---|---|---|
| T4.1 | Eval CLI `python -m filinglens.eval run --tier A\|B`, dataset hash, seeds, MLflow logging, `eval_runs` and `eval_results` rows | `src/filinglens/eval/{cli,runner}.py` |
| T4.2 | Cassette record/replay with `CassetteMiss`; Python-socket network guard; Tier A refuses non-loopback DB or tracking URLs | `llmops/client.py`, `eval/offline.py` |
| T4.3 | Fixture: the real ingested corpus (6 filings, 136 sections, 2693 chunks, 2693 vectors, chunk-hash md5 `0cd1bf3f…`), 4.8 MB, loaded without the HNSW index, so Tier A runs exact search | `eval/fixture/`, `eval/fixture.py` |
| T4.4 | Gate: hard gates first, then baseline compare with 0.02 tolerance and floors; exit codes 0/1/2/3 | `eval/gate.py`, `tests/test_gate.py` |
| T4.5 | Baseline from a Tier A run | `metrics.baseline.json` (run `8f3ba4d0217c493fa03cbdd35a0fc3e3`) |
| T4.6 | CI: lint, types, tests, then Tier A on PR; Tier B nightly/manual N=3 | `.github/workflows/{ci,tier-b}.yml` |
| T4.7 | Registry: register, tag-eval, promote staging/production, smoke, rollback; API loads by alias every 60 s in the background with a cached copy | `llmops/registry.py`, `llmops/registry_cli.py` |
| T4.8 | Runbook rewritten to what exists; commands run once | `docs/runbook.md` |
| T4.9 | Secret scan in pre-commit and CI | `scripts/secret_scan.py`, `.pre-commit-config.yaml` |

## Baseline (Tier A, replay, exact search)
Current baseline: run `6eb14833dd9443df92a44a5b29fa8757` (same metrics, line-ending-safe dataset hash). Earlier: run `8f3ba4d0217c493fa03cbdd35a0fc3e3`, 40 approved questions (36 answerable, 4 unanswerable), git `2abd9bb`.

| Metric | Value | Count |
|---|---|---|
| Recall@10 (pooled dev+test) | 0.764 | 29 of 36 hit@10 |
| MRR (pooled) | 0.605 | |
| dev Recall@10 / MRR | 0.722 / 0.518 | 9 questions |
| test Recall@10 / MRR | 0.778 / 0.634 | 27 questions, see caveat 1 below |
| Groundedness (judge) | 0.967 | 58 of 60 claims supported |
| Citation precision | 0.739 | |
| Answered rate | 0.889 | 32 of 36; 4 wrongly `not_disclosed`, 0 refused |
| Abstention on unanswerable | 1.00 | 4 of 4, no figures |
| Hard gates | all 0 | including 6 verifier canaries |

Floors: owner's R50 test floors (Recall@10 0.60, MRR 0.53); every other gated metric is baseline minus 0.10. The owner confirmed the generation floors on 2026-12-26.

The first baseline (run `8bdac1da4e534328a7d1918f4bf2c42a`) was replaced after the review: the verifier now drops 2 claims whose figures are not in their quotes (62 to 60 claims).

## Verification checks
1. **Degraded retrieval fails, no-op passes.** No-op Tier A run `e19bf30107484231b2ee833fa4a03ebf`: gate 0. Broken RRF weights (`w_dense=0, w_lex=0`) run `6d7ede8f5d8242d6b48d08d77cecc807`: gate 2 (40 cassette misses, because the prompts changed); pooled Recall@10 fell from 0.764 to 0.556. The `ef_search=1` example in the task text cannot fail Tier A: the fixture has no HNSW index, so `ef_search` has no effect there. Not run on a GitHub PR: nothing was pushed for CI from the build machine.
2. **Unanswerable with a figure fails the hard gate:** `tests/test_hard_gates.py` (a fake model copies a real figure with a verbatim quote; the verifier accepts it; `figure_in_unanswerable` = 1; gate exit 2). Pass.
3. **Offline, and one cassette removed fails.** Every Tier A run above ran under the network guard with 0 blocked calls after MLflow telemetry was turned off (the first replay run `4206225e…` caught one telemetry call). Run `744f82a9934b46c1a02f47cbd7db19ae` with one cassette deleted: `cassette_miss` = 1, gate 2. Pass.
4. **Tier B, N=3, spread in MLflow.** Summary run `9ace9af18432499ebddf20898a1bdb95`; repeats `1f6747733abf4ae8985092b36411e5be`, `19a9a73d673e480784b7c14040790dce`, `81b01c3f06514a4c9baafd9c41a0413a`. Retrieval spread 0 (deterministic). Groundedness mean 0.968, std 0.0002; citation precision mean 0.710, std 0.003. Gate vs baseline: pass. This was run locally, not by the nightly workflow. It ran before the review fixes, so it used the old verifier.
5. **Promotion and rollback.** Version 2 (broken weights) tagged `eval_status=failed`; `promote --alias staging` printed `REFUSED: version 2 has eval_status=failed`. Versions 1 and 3 passed eval and smoke. Production moved from 1 to 3; `rollback` moved it back to 1, and `/readyz` showed `ok v3`, then `ok v1`. With MLflow stopped, `/readyz` answered in 0.05 s with `degraded v1 (cached)`, and a query still answered. These registry checks ran before the review fixes. Since then `tag-eval` also checks that the run evaluated that version's config, and smoke needs dev hit@10 >= 0.60. Neither was re-run against the live registry.
6. **Clean clone.** Fresh clone at `c37f234`, separate compose project: 6 services healthy, `ingest --all` from SEC in 488 s, chunk-hash md5 equal to the M1 value, Tier A gate 0 (that run went to the clean project's own MLflow, deleted with it, so no run ID is cited). Pass for that commit. A second clean clone on current main is in `final_report.md` (ingest 513 s, 142 tests pass).
7. **Baseline changes only with a cited run ID:** `scripts/check_baseline_change.py` in CI on PRs. It also fails when metrics change but the run ID does not. Unit-tested; never run on a real PR.
8. **Every metric has an MLflow run ID:** see `docs/reports/final_report.md`.

## Spend
`llm_calls` cost at the owner's Peak rates (upper bound): main database 0.0427 USD (M3 work); fixture database 0.2467 USD (Tier A record, Tier B 3 repeats, and the other eval runs). Cassette hits cost 0. 3 rows are errors, with no cost.



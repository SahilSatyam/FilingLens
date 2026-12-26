verdict: pass

Round 2 independent check of `docs/reports/final_report.md`, `README.md` and `docs/benchmarks.md`, 2026-12-26. HEAD is `dd72459` (docs-only commits after `762f03e`). Nothing was edited except this file. Round 1 was not relied on.

Round 1 failures, re-checked: the missing run ID `b5583a1e...` no longer appears in any of the three docs; rerank share is now "about 96%" and 1870.69/1955.77 = 95.65%, within 1 point; ingest time 513 s vs 488 s is now explained as two clean-clone runs (command output, unverifiable, not contradicted).

All 17 cited MLflow run IDs exist, are FINISHED and match. The two other 32-hex strings are not run IDs: `0cd1bf3f...` is the chunk-hash md5 (matches the DB) and `e9ed2c12...` is a Portkey/API trace ID (not an MLflow run, and the docs call it a trace).

| Claim | Source | Result |
|---|---|---|
| Dev frozen run 78563a71: R@5 0.611, R@10 0.778, MRR 0.529 | report | pass |
| Test first 8e216c53: 0.685 / 0.704 / 0.628 | report | pass |
| Dev OR fcec8c9e: 0.611 / 0.722 / 0.518 | report | pass |
| Test second 39394f52: 0.759 / 0.778 / 0.634 | report, benchmarks | pass |
| Retrieval latency p50 1.96 s, p95 2.50 s (39394f52: 1955.77 / 2502.07 ms) | report, README, benchmarks | pass |
| Rerank about 96% (1870.69 / 1955.77 = 95.65%), 1.87 s of 1.96 s | report, benchmarks | pass |
| E2E dev dfe4b717: answered 8 of 9, groundedness 13 of 14, citation precision 8 of 12, abstention 1 of 1, p50 2.77 s, p95 3.34 s | report, README, benchmarks | pass |
| Tier A 6eb14833: R@10 0.764, MRR 0.605, dev 0.722 / 0.518, test 0.778 / 0.634 | report, README, benchmarks | pass |
| Tier A groundedness 0.967 (58 of 60), citation precision 0.739, answered 0.889 (32 of 36, 4 wrongly not_disclosed, 0 refused), abstention 4 of 4 | report, README, benchmarks | pass |
| Tier A hard gates 0 (7 kinds: schema, cited id, verbatim, network, unanswerable figure, cassette miss, canary) | report, benchmarks | pass |
| Earlier baseline 8f3ba4d0 has the same metrics | report | pass |
| Tier B summary dde6fba4 and repeats 88a55652, 2a0c24ff, 3e48ac7b exist (tierB-main-762f03e) | report, benchmarks | pass |
| Tier B groundedness mean 0.957, std 0.007, min 0.952, max 0.967; citation precision 0.723 std 0; answered 0.889; retrieval identical std 0; abstention 1.00; hard gates 0 | report, benchmarks | pass |
| Largest gate drop 0.016 citation precision (0.7391 - 0.7234 = 0.0157) | report | pass |
| Earlier Tier B 9ace9af1 exists (old verifier, citation precision 0.710) | report | pass |
| Embedding CPU 70d3c3f8: 233.7 s, 11.5 chunks/s, torch 2.16.0+cpu | report, README, benchmarks | pass |
| Embedding GPU da8391cb: 17.1 s, 157.4 chunks/s, torch 2.14.1+cu130; 13.7x (233.65/17.11 = 13.66) | report, README, benchmarks | pass |
| Cosine to stored CPU vectors min 1.000000 | report, benchmarks | pass (MLflow shows 1.0) |
| No-op gate run e19bf301 exists, no cassette miss, metrics equal baseline family | report | pass |
| Broken RRF weights run 6d7ede8f (w_dense 0, w_lex 0): exists, recall 0.556, cassette_miss 40, registry v2 eval_status failed | report | pass |
| One cassette removed run 744f82a9: cassette_miss 1 | report | pass |
| Gate exit code 2 for the two failed runs | report | unverifiable (command output; metrics are consistent with a failure) |
| GitHub CI run 51829778392 green, commit 762f03e, jobs `checks` and `tier-a`, tier-a 6m9s | report, benchmarks, README | pass |
| tier-a gate exit 0, 0 cassette misses (log: `gate exit code 0`, `cassette_miss: 0`) | report | pass |
| Ubuntu / Python 3.12 for CI | report | unverifiable (not shown in the checked log lines) |
| Nightly Tier B workflow has not run on GitHub | report, README | unverifiable (not queried) |
| Clean clone: ingest 513 s (09026fd) and 488 s earlier (c37f234), 6 filings, 136 sections, 2693 chunks | report, benchmarks | counts pass (main DB: 6 / 136 / 2693, all 6 filings `indexed`); times unverifiable |
| Chunk-hash md5 0cd1bf3f4884c87d8eb16f4e4d8c0bd8 | report | pass (main DB: 2693 chunks, same md5) |
| Clean clone pytest 142 tests, clean-clone Tier A gate 0, run ID deleted | report | unverifiable |
| Commits c37f234, e8c199e, 09026fd, 762f03e exist in order (09026fd after e8c199e) | report, benchmarks | pass |
| Registry: aliases staging and production = v4; v4 config tags eval_run_id 6eb14833, eval_status passed, smoke_status passed, prev_production 1 | report | pass |
| tag-eval refusal for version 2, rollback to v1 and re-promote | report | unverifiable (one-time output; v4 `prev_production` = 1 is consistent) |
| API `/readyz` 200: postgres, redis, portkey, pipeline ok, `retriever: ok v4` | report | pass (live now: ready, ok v4) |
| API latency 0.25 s; query answered in 5.24 s, chunk 113, trace e9ed2c12 | report | unverifiable |
| Cost: main DB 0.0447 USD over 88 calls; fixture DB 0.5600 over 1749 calls; about 0.60 total | report | pass |
| Cassettes: 133 files, 88 KB (90,259 bytes) | report | pass |
| Judge calibration 41 of 42 (0.976), kappa 0.964 | report | unverifiable (not checked in a run) |
| Lexical comparison (AND 0.000, OR 0.722, BM25 0.833), reranker A/B 0.527 vs 0.555 | report | OR 0.722 matches dev run; others unverifiable (no run ID cited) |
| Hardware: 15.2 GB RAM, 3.8 GB Docker, RTX 4050 | benchmarks, report | unverifiable |
| 40 golden questions, 36 answerable, 4 unanswerable | benchmarks | pass (count.questions 40, answerable_scored 36, unanswerable 4) |
| README results table (0.764 / 0.605, 32 of 36, 58 of 60, 4 of 4, 2.5 s / 3.3 s, 234 s / 17 s) | README | pass (3.34 s shown as 3.3 s) |
| Light tests: gate, verify, metrics, golden | repo | pass (46 passed) |

Failures: none. Unverifiable items are one-time command output or have no run ID; none is contradicted by evidence.

## Commands and raw output

```
git -C C:\Dev\Projects\FilingLens log --oneline | select -First 15
dd72459 docs: fix rerank share (96%), drop the deleted clean-clone run ID, explain two ingest times
07c658b docs: benchmarks table, final report with current-main results and run IDs, owner decisions
13450ce feat(bench): log ingest-embedding benchmark to MLflow
762f03e feat(eval): baseline from Tier A run 6eb14833... with the LF dataset hash (R49)
```

```
MlflowClient('http://localhost:5000').get_run(<id>) for every 32-hex string in the three docs
0cd1bf3f... MISSING (chunk-hash md5, not a run)
2a0c24ff... FINISHED tierB-main-762f03e-2  groundedness 0.9516 citation_precision 0.7234 answered_rate 0.8889
39394f52... FINISHED test-or-frozen-second-run  recall_at_5 0.7593 recall_at_10 0.7778 mrr 0.634 latency_rerank_p50_ms 1870.69 latency_total_p50_ms 1955.77 latency_total_p95_ms 2502.07
3e48ac7b... FINISHED tierB-main-762f03e-3  groundedness 0.9516
6d7ede8f... FINISHED degraded-pr-1  recall_at_10 0.5556 hard.cassette_miss 40
6eb14833... FINISHED baseline-lf-hash-1  recall_at_10 0.7639 mrr 0.6049 groundedness 0.9667 citation_precision 0.7391 answered_rate 0.8889 count.claims 60 count.claims_supported 58 count.answered 32 hard.* 0
70d3c3f8... FINISHED ingest-embed-cpu  embed_s 233.65 chunks_per_s 11.5 torch 2.16.0+cpu
744f82a9... FINISHED one-cassette-removed-1  hard.cassette_miss 1
78563a71... FINISHED dev-final-frozen  recall_at_5 0.6111 recall_at_10 0.7778 mrr 0.5287
88a55652... FINISHED tierB-main-762f03e-1  groundedness 0.9672
8e216c53... FINISHED test-final-frozen  recall_at_5 0.6852 recall_at_10 0.7037 mrr 0.6278
8f3ba4d0... FINISHED tierA-after-review-1  same metrics as 6eb14833
9ace9af1... FINISHED tierB-local-summary  citation_precision.mean 0.7103
da8391cb... FINISHED ingest-embed-cuda  embed_s 17.11 chunks_per_s 157.4 torch 2.14.1+cu130
dde6fba4... FINISHED tierB-main-762f03e-summary  groundedness.mean 0.9568 std 0.0074 min 0.9516 max 0.9672 citation_precision.mean 0.7234 std 0
dfe4b717... FINISHED e2e-dev-live-1  answered 8 claims 14 claims_supported 13 citation_precision 0.6667 latency_total_p50_ms 2770.5 p95 3339.0
e19bf301... FINISHED noop-pr-1  hard.cassette_miss 0
e9ed2c12... MISSING (trace ID, not an MLflow run)
fcec8c9e... FINISHED dev-or-frozen  recall_at_10 0.7222 mrr 0.5176
```

```
registry: aliases {'production': '4', 'staging': '4'}
v4 tags: eval_status passed, eval_run_id 6eb14833dd9443df92a44a5b29fa8757, smoke_status passed, prev_production 1
v2 tags: eval_status failed, eval_run_id 6d7ede8f..., w_dense 0.0, w_lex 0.0
```

```
psql -d filinglens: select count(*), md5(string_agg(chunk_hash,'' order by chunk_hash)) from chunks
2693|0cd1bf3f4884c87d8eb16f4e4d8c0bd8
filings/sections/chunks: 6|136|2693 ; filings status: indexed|6
llm_calls (filinglens): 88|0.0447 ; llm_calls (fl_fixture): 1749|0.5600
```

```
api container GET /readyz
{"status":"ready","postgres":"ok","portkey":"ok","redis":"ok","pipeline":"ok","retriever":"ok v4","retriever_version":4}
```

```
gh run view 51829778392 --repo SahilSatyam/FilingLens --json headSha,conclusion,status
{"conclusion":"success","headSha":"762f03eb46ee24fedfc4165bc0c613fe2f310bfd","status":"completed"}
jobs: checks in 2m54s, tier-a in 6m9s (both passed)
gh run view ... --log | Select-String 'gate exit code|cassette_miss'
"cassette_miss": 0,
gate exit code 0
```

```
git show -s --format='%h %cI' c37f234 e8c199e 09026fd 762f03e
c37f234 2026-12-25T21:25:09+05:30
e8c199e 2026-12-25T23:14:26+05:30
09026fd 2026-12-25T23:30:37+05:30
762f03e 2026-12-26T00:02:23+05:30
eval\cassettes: 133 files 90259 bytes
```

```
.venv\Scripts\python.exe -m pytest -q tests/test_gate.py tests/test_verify.py tests/test_metrics.py tests/test_golden.py
46 passed in 45.36s
```

Not checked: no docker build, ingest, eval run or LLM call was made.

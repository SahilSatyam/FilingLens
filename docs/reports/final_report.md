# FilingLens final report (2026-12-25)

SEC 10-K diligence RAG: Celery ingest into Postgres/pgvector, hybrid retrieval with a cross-encoder rerank, DeepSeek generation through Portkey, citations verified in code, FastAPI and a LangChain tool, MLflow tracking and registry, and an offline CI gate. Six filings: AAPL, JNJ, XOM, JPM, and Weyco (WEYS) for two years.

## Read this first: what the numbers do not show
1. **The M2 test split is not clean.** The test split was run once with the frozen config (run `8e216c53d5e04a6e9f26f64cf632d5f7`). The owner then switched the lexical leg to OR matching, and the test split was run a second time (`--force`, run `39394f5f817248a298377c7399808524`). The switch was argued from dev, and on dev OR was slightly worse. Still, the owner saw the first test result before choosing, and every later test number uses that choice. So test Recall@10 0.778 and MRR 0.634 are **tuned on test**. They are not a held-out estimate. The R50 test floors derive from them. A fresh, untouched question set is needed for a clean number.
2. **Judge bias is not removed.** `deepseek-chat` (generator) and `deepseek-reasoner` (judge) both return the model name `deepseek-flash`. The judge grades its own family's output. Calibration was 41 of 42 (0.976) against labels the owner approved without reading the 14 real pairs in full, and with no hard negatives (a right number for the wrong period or entity). Groundedness is gated, but the evidence for it is weak.
3. **Docker and CI checks that were not run.**
   - The GitHub workflows (`ci.yml`, `tier-b.yml`) were written but never run, because nothing was pushed for CI from the build machine. The baseline and cassettes were recorded on Windows with Python 3.12. CI now pins 3.12 on Ubuntu, but CPU float differences in the reranker could still reorder chunks, change prompts and cause cassette misses on first run. This is untested.
   - The clean-clone test passed at commit `c37f234`. The commits after the review were not clean-clone tested.
   - The registry flow ran against the live stack before the review fixes. The new `tag-eval` binding and smoke quality check were not re-run against the live registry.
   - The Tier B run (N=3) ran locally before the review fixes, not in the nightly workflow.
   - The running API container predates the review fixes. A rebuild was started but not checked. The new API code is covered by unit tests only.

## Metrics (all from real runs, MLflow run IDs)
### Retrieval (M2, `filinglens-retrieval`)
| Run | Split | Config | Recall@5 | Recall@10 | MRR | Run ID |
|---|---|---|---|---|---|---|
| dev, frozen | dev (9) | websearch | 0.611 | 0.778 | 0.529 | `78563a711d89425c8c09ec3b172256e3` |
| test, first | test (27) | websearch | 0.685 | 0.704 | 0.628 | `8e216c53d5e04a6e9f26f64cf632d5f7` |
| dev, owner OR | dev (9) | OR | 0.611 | 0.722 | 0.518 | `fcec8c9eaa744dfdb9d21794fb946b07` |
| test, second (tuned, see 1) | test (27) | OR | 0.759 | 0.778 | 0.634 | `39394f5f817248a298377c7399808524` |

Retrieval latency, test split, CPU, warm: p50 1.96 s, p95 2.50 s; the rerank stage is 97% of it. R24 was revised by the owner to the measured value.

Lexical comparison on dev (9 questions, Recall@50): `ts_rank_cd` with AND 0.000 (zero rows for every question), with OR 0.722, BM25 (`pg_search` 0.28.4) 0.833. The owner chose OR. Reranker A/B: bge-reranker-base nDCG@10 0.527 against MiniLM 0.555; not adopted.

### End to end (M3, `filinglens-e2e`)
Dev live run `dfe4b7171907406f9bb29581d0674c53`: answered 8 of 9, groundedness 13 of 14 claims (judge), citation precision 8 of 12, abstention 1 of 1. Latency p50 2.77 s, p95 3.34 s (10 queries; p95 is the maximum). The owner accepted 3.34 s for R25.

Judge calibration: 41 of 42 agreement (0.976), Cohen's kappa 0.964, against owner-approved rule labels. The owner's level is 0.90.

### Full Tier A baseline (M4, `filinglens-tier-a`)
Run `8f3ba4d0217c493fa03cbdd35a0fc3e3`, all 40 questions, replay, exact search:

| Metric | Value |
|---|---|
| Recall@10 / MRR (pooled) | 0.764 / 0.605 |
| dev Recall@10 / MRR | 0.722 / 0.518 |
| test Recall@10 / MRR (tuned on test) | 0.778 / 0.634 |
| Groundedness | 0.967 (58 of 60 claims) |
| Citation precision | 0.739 |
| Answered rate | 0.889 (32 of 36, 4 false `not_disclosed`, 0 refused) |
| Abstention | 1.00 (4 of 4) |
| Hard gates | 0 (schema, citation ID, verbatim quote, network, unanswerable figure, cassette miss, 6 verifier canaries) |

Tier B, N=3, live, summary `9ace9af18432499ebddf20898a1bdb95` (before the review fixes): groundedness 0.968 ± 0.0002, citation precision 0.710 ± 0.003, retrieval identical across repeats.

Gate checks: no-op run `e19bf30107484231b2ee833fa4a03ebf` passed. Broken RRF weights, run `6d7ede8f5d8242d6b48d08d77cecc807`, failed (exit 2). One cassette removed, run `744f82a9934b46c1a02f47cbd7db19ae`, failed (exit 2). Clean clone, run `b5583a1edbf743d3a46ac549b9772fc5`, passed.

### Cost
Owner's price table of 2026-12-25 at Peak rates (upper bound): about 0.29 USD of DeepSeek calls in total across M3 and M4 (main DB 0.0427 USD, fixture DB 0.2467 USD).

## Independent review
A fresh agent reviewed the repo read-only. It found 2 critical, 7 high, 8 medium and 7 low issues.

**Fixed:**
- **C1:** claims whose figures are not in their quotes are now dropped. Summary support uses whole-number tokens.
- **C2:** six verifier canaries are a Tier A hard gate, so a weakened verifier fails CI.
- **H2:** `answered_rate` and separate dev/test metrics are now gated. The 0.02 tolerance is kept per R47.
- **H4:** the baseline rule now also fails when the numbers change but the run ID does not.
- **H5:**
  - `tag-eval` checks that the run evaluated that version's config.
  - Smoke requires dev hit@10 >= 0.60.
  - Prompt aliases follow the version's own prompt hashes, also on rollback.
  - The API refuses an alias whose embedder, reranker or chunker it did not load.
- **M1:** nDCG counts each gold span once.
- **M2:** figure words now count in the unanswerable check.
- **M3:** Tier A refuses non-loopback database or tracking URLs.
- **M6:** compose ports bind to 127.0.0.1.
- **M7:** the secret scan and log redaction catch more key shapes.
- **M8:** the provider swaps one immutable state and writes its cache atomically. Unknown models log a price warning.
- **L3:** the API only runs in live mode.

**Not fixed (open):**
- **H1:** reported honestly above, but not fixed. A new held-out set is needed.
- **H3:** Tier A never exercises the HNSW path or `ef_search`. A nightly HNSW-vs-exact recall check would cover it.
- **H6:** R33's relevance floor is not implemented. Abstention depends on the model, and was 4 of 4 on 4 questions.
- **H7:** the judge has no hard negatives. The false-supported rate is unknown.
- **M5:** the generation floors are baseline minus 0.10, which the owner has not confirmed.
- **R36 gap:** per-call MLflow logging is not done. Calls are logged to `llm_calls` only.
- **R35 gap:** no seed is sent to DeepSeek.
- **Cassette pruning (L1):** 133 cassettes, 88 KB. Some are stale.
- **One-off scripts (L5):** the M1 to M3 check scripts are still in `scripts/`.
- **Pins (L7):** the dependency versions are newer than the reviewer could check offline.

## GPU (RTX 4050) option, not taken
Moving the embedder and the reranker to CUDA would cut the rerank stage from about 1.8 s to tens of milliseconds, and ingest embedding from minutes to under a minute. The cost:
- R66 (CPU only) changes.
- The image needs CUDA torch, several GB larger, plus Docker GPU passthrough through WSL2.
- GPU float results differ from CPU. Reranker order would change, so every cassette and the baseline must be re-recorded.
- CI runners have no GPU, so Tier A would still run on CPU and compare against a CPU baseline.

A cheap middle path: run ingest embedding on the GPU outside compose, and keep serving and CI on CPU.

## Architecture in one paragraph
Six containers: postgres (pgvector), redis, worker, api, mlflow, portkey. Ingest: Celery tasks download (5 rps, cached), split Items, chunk tables and prose, embed with bge-small, and build a partial HNSW index. Query: embed, then one SQL for dense + OR-lexical + RRF, then MiniLM rerank of 30, then DeepSeek in JSON mode through Portkey, then the verifier (chunk ID, verbatim quote, ticker and year, figures in the quote). Answers are `answered`, `not_disclosed` or `refused`. Lifecycle: the retriever config is versioned in the MLflow registry with staging and production aliases. The API reads production every 60 s without blocking. Tier A replays cassettes offline on the frozen corpus and gates PRs; Tier B runs live nightly.


# FilingLens final report (2026-12-25, updated 2026-12-26)

SEC 10-K diligence RAG: Celery ingest into Postgres/pgvector, hybrid retrieval with a cross-encoder rerank, DeepSeek generation through Portkey, citations verified in code, FastAPI and a LangChain tool, MLflow tracking and registry, and an offline CI gate. Six filings: AAPL, JNJ, XOM, JPM, and Weyco (WEYS) for two years.

## Read this first: what the numbers do not show
1. **The M2 test split is not clean.** The test split was run once with the frozen config (run `8e216c53d5e04a6e9f26f64cf632d5f7`). The owner then switched the lexical leg to OR matching, and the test split was run a second time (`--force`, run `39394f5f817248a298377c7399808524`). The switch was argued from dev, and on dev OR was slightly worse. Still, the owner saw the first test result before choosing, and every later test number uses that choice. So test Recall@10 0.778 and MRR 0.634 are **tuned on test**. They are not a held-out estimate. The R50 test floors derive from them. A fresh, untouched question set is needed for a clean number.
2. **Judge bias is not removed.** `deepseek-chat` (generator) and `deepseek-reasoner` (judge) both return the model name `deepseek-flash`. The judge grades its own family's output. Calibration was 41 of 42 (0.976) against labels the owner approved without reading the 14 real pairs in full, and with no hard negatives (a right number for the wrong period or entity). Groundedness is gated, but the evidence for it is weak.
3. **Docker and CI checks.** Status on 2026-12-26, all on current `main`:
   - **GitHub CI:** green in [run 51829778392](https://github.com/SahilSatyam/FilingLens/actions/runs/51829778392), commit `762f03e`. Both jobs passed: `checks` (ruff, mypy, pytest) and `tier-a`. The `tier-a` gate exited 0 with 0 cassette misses and 0 network calls on Ubuntu with Python 3.12. Two fixes were needed:
     - MLflow 3 rejects the `./mlruns` file store, so CI now uses `sqlite:///mlflow.db`.
     - The dataset hash differed between Windows (CRLF) and Linux checkouts, so it now normalizes line endings. The baseline was regenerated from run `6eb14833dd9443df92a44a5b29fa8757`; the metrics are unchanged.
   - **Before pushing:** the Tier A steps ran in a Linux container (the `filinglens-app` image, SQLite tracking). Gate 0, 0 cassette misses.
   - **Tier B on GitHub:** after `DEEPSEEK_API_KEY` was added as a repository secret, run [51950452870](https://github.com/SahilSatyam/FilingLens/actions/runs/51950452870) passed (groundedness 0.962, citation precision 0.737, answered 0.889, abstention 1.000). The workflow now runs on the 1st and 15th of each month at 06:00 IST.
   - **Clean clone** (fresh `git clone` of GitHub `main`, separate compose project):
     - Images built at `e8c199e`, eval code at `09026fd`. The only difference is the dataset-hash fix, which the containers do not use.
     - 6 services healthy. `ingest --all` from SEC took 513 s: 6 filings, 136 sections, 2693 chunks, 2693 vectors, all `indexed`.
     - Chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`, equal to M1. `pytest` passed, 142 tests.
   - **Registry flow, after the review fixes:**
     - Version 4 was registered from the frozen config.
     - `tag-eval --version 2` with run `6eb14833…` was refused ("evaluated r-2846213fd1, not version 2's config").
     - Version 4 was tagged `passed`, went to staging, and passed smoke (8 chunks for 3 queries; dev hit@10 7 of 9, which is at least 0.60). Then it went to production.
     - `rollback` moved production to version 1 (`/readyz`: `ok v1`). Re-promoting moved it back to version 4 (`ok v4`).
   - **API container**, rebuilt at `762f03e`:
     - `/readyz` returned 200 in 0.25 s: postgres, redis, portkey and pipeline ok, `retriever: ok v4`.
     - A real query ("What did Apple declare as dividends per share in fiscal 2026?") came back `answered` in 5.24 s with 1 verified claim citing chunk 113. Trace `e9ed2c124fde40808f17325d23381f84`.
## Metrics (all from real runs, MLflow run IDs)
### Retrieval (M2, `filinglens-retrieval`)
| Run | Split | Config | Recall@5 | Recall@10 | MRR | Run ID |
|---|---|---|---|---|---|---|
| dev, frozen | dev (9) | websearch | 0.611 | 0.778 | 0.529 | `78563a711d89425c8c09ec3b172256e3` |
| test, first | test (27) | websearch | 0.685 | 0.704 | 0.628 | `8e216c53d5e04a6e9f26f64cf632d5f7` |
| dev, owner OR | dev (9) | OR | 0.611 | 0.722 | 0.518 | `fcec8c9eaa744dfdb9d21794fb946b07` |
| test, second (tuned, see 1) | test (27) | OR | 0.759 | 0.778 | 0.634 | `39394f5f817248a298377c7399808524` |

Retrieval latency, test split, CPU, warm: p50 1.96 s, p95 2.50 s; rerank is about 96% of it (p50 rerank 1.87 s of 1.96 s total, run `39394f5f817248a298377c7399808524`). R24 was revised by the owner to the measured value.

Lexical comparison on dev (9 questions, Recall@50): `ts_rank_cd` with AND 0.000 (zero rows for every question), with OR 0.722, BM25 (`pg_search` 0.28.4) 0.833. The owner chose OR. Reranker A/B: bge-reranker-base nDCG@10 0.527 against MiniLM 0.555; not adopted.

### End to end (M3, `filinglens-e2e`)
Dev live run `dfe4b7171907406f9bb29581d0674c53`: answered 8 of 9, groundedness 13 of 14 claims (judge), citation precision 8 of 12, abstention 1 of 1. Latency p50 2.77 s, p95 3.34 s (10 queries; p95 is the maximum). The owner accepted 3.34 s for R25.

Judge calibration: 41 of 42 agreement (0.976), Cohen's kappa 0.964, against owner-approved rule labels. The owner's level is 0.90.

### Full Tier A baseline (M4, `filinglens-tier-a`)
Run `6eb14833dd9443df92a44a5b29fa8757` (commit `09026fd`; same metrics as the earlier `8f3ba4d0217c493fa03cbdd35a0fc3e3`), all 40 questions, replay, exact search:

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

Tier B, N=3, live, on current main: summary `dde6fba4a9a74e8db0e16e2803e8dce8`, repeats `88a556526c364655b15d1fe751a656e3`, `2a0c24ff903f4b3484be0c121dc92b22`, `3e48ac7bb46d444ca85692c7bc275d76`. Groundedness mean 0.957 (std 0.007, min 0.952, max 0.967); citation precision 0.723 (std 0); answered rate 0.889; Recall@10 0.764 and MRR 0.605 (std 0); abstention 1.00. Hard gates all 0. Gate against the baseline: pass (largest drop 0.016, citation precision). The earlier Tier B run, `9ace9af18432499ebddf20898a1bdb95`, used the old verifier.

### Ingest embedding, CPU vs GPU (`filinglens-benchmarks`)
All 2693 chunks, bge-small, batch 8. CPU (torch 2.16.0+cpu): 233.7 s (run `70d3c3f8e76043e9a839be7f03f01b90`). RTX 4050 (torch 2.14.1+cu130, `EMBED_DEVICE=cuda`): 17.1 s (run `da8391cb438743348d0401da35df8882`), 13.7 times faster. Cosine to the stored CPU vectors is 1.000000 at minimum (6 decimals). Owner decision: the GPU is used for ingest embedding only. Rerank, query embedding, cassettes and CI stay on CPU (R66). In Docker (2026-12-27): CPU worker image 303.1 s (run `f2e421bd53634937bf688cbcbc3c99e9`), GPU worker image (`docker-compose.gpu.yml`) 16.98 s (run `3cb3b5ea944c4fdc99081b864ac1160f`), 17.9 times faster, cosine 1.000000; a full GPU ingest from empty embeddings kept chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`. The full table is in `docs/benchmarks.md`.

Gate checks: no-op run `e19bf30107484231b2ee833fa4a03ebf` passed. Broken RRF weights, run `6d7ede8f5d8242d6b48d08d77cecc807`, failed (exit 2). One cassette removed, run `744f82a9934b46c1a02f47cbd7db19ae`, failed (exit 2). Clean clone at `c37f234`: its Tier A run passed (gate 0, command output). That run's ID is not cited: it was logged to the clean project's own MLflow, which was deleted with the clean project. The clean clone on current main is described in section 3 above. That run was ingest and pytest; the Tier A baseline run `6eb14833…` ran on the main stack.

### Cost
Owner's price table of 2026-12-25 at Peak rates (upper bound), from `llm_calls` on 2026-12-26: about 0.60 USD in total (main DB 0.0447 USD over 88 calls; fixture DB 0.5600 USD over 1749 calls, most of them cassette hits that cost 0). Most of the spend is the two Tier B runs.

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

**Closed after the review (2026-12-27):**
- **H1:** a held-out set of 20 draft questions on two filings added later with the refresh API (Microsoft and NVIDIA FY2026 10-Ks), evaluated once with the frozen config and prompts (run `a190836700644db785cdf92d7db1658b`, experiment `filinglens-heldout`): Recall@10 0.765, MRR 0.548, answered 14 of 17, groundedness 19 of 20 claims (0.95), citation precision 0.722, abstention 3 of 3, end-to-end p50 3.1 s, cost 0.024 USD. Labels are draft until the owner approves them. The test-split numbers above stay as they are.
- **H3:** `python -m filinglens.eval hnsw-check` builds the HNSW index if missing and compares the dense leg forced onto the index with an exact scan on the 40 golden questions. Local corpus: recall@10 1.000 and recall@50 1.000 at `ef_search` 100; CI fixture (fresh index): recall@10 mean 0.9975, min 0.9, passed (run 52071984665) (also 1.000 at `ef_search` 1, because `iterative_scan = relaxed_order` keeps scanning). It runs in CI after Tier A, floor 0.95.
- **H6:** R33 relevance floor, 0.0 on the best MiniLM rerank logit. The lowest best score of an answerable golden question is 0.24; the unanswerable ones score 0.80 to 6.54, so the floor changes no golden answer (local Tier A `b3fcc2ef55cc4adc85d3c32655a477c0`: gate 0, same metrics). Off-topic questions score about -9 to -10 and return `not_disclosed` (reason `below_relevance_floor`) without an LLM call. Abstention on the golden set still rests on the model.
- **H7:** 14 judge hard negatives (`eval/judge_hard_negatives.jsonl`, draft labels): claims that reuse the context's words and numbers but are wrong. Live run `1fd46be38df34202af853d84a2168f40`: false-supported 0 of 14; 12 of 14 match the draft label (two `not_in_context` cases judged `contradicted`).
- **R36:** every LLM call of an eval run (Tier A, Tier B, e2e, held-out, hard negatives) is logged to its MLflow run as `llm_calls.json` plus `llm.*` metrics (calls, errors, cassette hits, tokens, cost, p50 latency). Local Tier A `b3fcc2ef`: 100 calls, 100 cassette hits. API calls outside a run go to `llm_calls` only.

**Not fixed (open):**
- **R35 gap:** no seed is sent to DeepSeek.
- **Cassette pruning (L1):** 133 cassettes, 88 KB. Some are stale.
- **One-off scripts (L5):** the M1 to M3 check scripts are still in `scripts/`.
- **Pins (L7):** the dependency versions are newer than the reviewer could check offline.

## Owner decisions (2026-12-26)
- **Generation floors:** baseline minus 0.10, confirmed (finding M5 closed).
- **GPU:** used for ingest embedding only (`EMBED_DEVICE=auto`, in a CUDA venv or the GPU worker image). It measured 13.7 times faster in the venv and 17.9 times in Docker, with the same vectors to 6 decimals. Rerank, query embedding, cassettes and CI stay on CPU (R66).
- **Key:** the owner rotates the DeepSeek key.

## Hardware note
- Rerank on CPU is about 96% of retrieval time (1.87 s of 1.96 s p50).
- RAM is the second limit: 15.2 GB on the host, 3.8 GB for Docker. Containers were killed under pressure (exit 137).
- DeepSeek latency is bound by the network and the API.
- With your OK to change R66 for rerank, the GPU you already have is the biggest gain. It needs new cassettes and a new baseline. The best hardware buy is 32 GB of RAM.
## Architecture in one paragraph
Six containers: postgres (pgvector), redis, worker, api, mlflow, portkey. Ingest: Celery tasks download (5 rps, cached), split Items, chunk tables and prose, embed with bge-small, and build a partial HNSW index. Query: embed, then one SQL for dense + OR-lexical + RRF, then MiniLM rerank of 30, then DeepSeek in JSON mode through Portkey, then the verifier (chunk ID, verbatim quote, ticker and year, figures in the quote). Answers are `answered`, `not_disclosed` or `refused`. Lifecycle: the retriever config is versioned in the MLflow registry with staging and production aliases. The API reads production every 60 s without blocking. Tier A replays cassettes offline on the frozen corpus and gates PRs (green on GitHub). Tier B is the live check: the nightly workflow exists but needs the key as a repository secret; it has been run locally.





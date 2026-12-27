# FilingLens benchmarks

Every number below comes from a real run and its MLflow run ID or command output. Hardware: AMD Ryzen 7 7735HS (8 cores), 15.2 GB RAM, NVIDIA RTX 4050 Laptop GPU (6 GB), Windows 11, Docker Desktop with 3.8 GB for the VM. Corpus: 6 filings, 2693 chunks. Dataset: 40 approved golden questions (36 answerable, 4 unanswerable).

## Final benchmark table
| Benchmark | Result | Source |
|---|---|---|
| Tier A Recall@10 / MRR (pooled, 36 q) | 0.764 / 0.605 | Tier A `6eb14833dd9443df92a44a5b29fa8757` |
| Tier A dev Recall@10 / MRR (9 q) | 0.722 / 0.518 | same |
| Tier A test Recall@10 / MRR (27 q, tuned on test) | 0.778 / 0.634 | same |
| Tier A groundedness | 0.967 (58 of 60 claims) | same |
| Tier A citation precision | 0.739 | same |
| Tier A answered / abstention | 32 of 36 / 4 of 4 | same |
| Tier A hard gates | 0 of 7 kinds | same |
| Tier B groundedness, N=3 live | mean 0.957, std 0.007 | summary `dde6fba4a9a74e8db0e16e2803e8dce8` |
| Tier B citation precision, N=3 | mean 0.723, std 0 | same |
| Tier B retrieval, N=3 | identical to Tier A (std 0) | same |
| Retrieval latency p50 / p95 (test, 27 q) | 1.96 s / 2.50 s | `39394f5f817248a298377c7399808524` |
| Rerank share of retrieval time (p50) | about 96% (1.87 s of 1.96 s) | same |
| End-to-end latency p50 / p95 (dev, 10 q) | 2.77 s / 3.34 s | `dfe4b7171907406f9bb29581d0674c53` |
| Ingest embedding, CPU (2693 chunks) | 233.7 s, 11.5 chunks/s | `70d3c3f8e76043e9a839be7f03f01b90` |
| Ingest embedding, GPU RTX 4050 | 17.1 s, 157.4 chunks/s (13.7x) | `da8391cb438743348d0401da35df8882` |
| GPU vs stored CPU vectors | cosine 1.000000 (min, 6 decimals) | same two runs |
| Ingest embedding, CPU worker image in Docker | 303.1 s, 8.9 chunks/s | `f2e421bd53634937bf688cbcbc3c99e9` |
| Ingest embedding, GPU worker image in Docker (RTX 4050) | 16.98 s, 158.6 chunks/s (17.9x); repeat 15.79 s | `3cb3b5ea944c4fdc99081b864ac1160f`; repeat `fd18beb94ec440b0b603904ff14bd739` |
| Docker GPU vs stored CPU vectors | cosine min 1.000000, mean 1.000000 | `3cb3b5ea944c4fdc99081b864ac1160f` |
| Full GPU ingest in Docker, embeddings emptied first | 85.9 s wall (embed tasks 25.4 s); md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8` | command output, 2026-12-27 |
| CPU re-embed vs GPU-ingested vectors (400 random chunks) | cosine min 1.000000, max abs diff 5.1e-7 | command output, 2026-12-27 |
| Full ingest from SEC, clean clone, CPU | 513 s (at `09026fd`); 488 s earlier at `c37f234` | command output, two clean-clone tests |
| Held-out set (20 draft q, MSFT and NVDA FY2026), Recall@10 / MRR | 0.765 / 0.548 | `filinglens-heldout` `a190836700644db785cdf92d7db1658b` |
| Held-out answered / groundedness / citation precision / abstention | 14 of 17 / 19 of 20 claims / 0.722 / 3 of 3 | same |
| Held-out end-to-end p50 / p95, cost | 3.11 s / 3.42 s, 0.024 USD for 40 LLM calls | same |
| Judge hard negatives, false-supported | 0 of 14 (12 of 14 exact label) | `filinglens-judge` `1fd46be38df34202af853d84a2168f40` |
| HNSW vs exact, dense recall@10 and @50 (40 q) | local corpus 1.000 / 1.000; CI fixture recall@10 mean 0.9975, min 0.9 (one question lost one of 10) at `ef_search` 100 | `hnsw-check`, local 2026-12-27; [CI run 52071984665](https://github.com/SahilSatyam/FilingLens/actions/runs/52071984665) |
| Relevance floor (R33) on the golden set | no golden answer changed; Tier A gate 0 | local Tier A `b3fcc2ef55cc4adc85d3c32655a477c0` |
| `gpu_check.sh` on Linux (Ubuntu 22.04 container, Compose 2.32.4, WSL2 kernel), GPU embedding of 3286 chunks | 21.13 s, 155.5 chunks/s, cosine 1.000000 | `94360f7e30484f478dfd6182f9d26fe8` |
| Tier A run time, CI (Ubuntu) | 6m09s job | [CI run 51829778392](https://github.com/SahilSatyam/FilingLens/actions/runs/51829778392) |

## Notes
- Test-split numbers were tuned on test (the lexical switch came after the first test run). They are not a held-out estimate.
- The judge and the generator are the same model (`deepseek-flash`), so groundedness carries that bias.
- Latency is on CPU and moves with machine load. The rerank stage dominates; see the hardware note in `final_report.md`.
- GPU numbers use `.venv-gpu` (torch 2.14.1+cu130, `EMBED_DEVICE=cuda`) and cover ingest embedding only. Rerank, query embedding, cassettes and CI stay on CPU (R66).
- Docker numbers (2026-12-27) use the worker images: `filinglens-app` (torch 2.16.0+cpu) and `filinglens-worker-gpu` (torch 2.14.1+cu130, `docker-compose.gpu.yml`), run as one-off containers with only Postgres, Redis and MLflow up. The Docker CPU run is slower than the venv CPU run (303 s vs 234 s) because Docker Desktop gives the VM 4 CPUs.
- The full GPU ingest wall time includes container start, model load and re-chunking all six filings. `ingest --force` does not re-embed chunks that already have a vector, so for that run the `embeddings` table was emptied first.
- Do not `exec` into the running Celery worker for benchmarks on a 4 GB Docker VM: its two prefork children each load the model, and with MLflow and the API the VM ran out of memory and Docker stopped responding.
- Reproduce embedding: `EMBED_DEVICE=cpu|cuda python scripts/bench_embed.py` with `DATABASE_URL` on an indexed corpus, or in Docker: `Get-Content scripts\bench_embed.py | docker compose -f docker-compose.yml -f docker-compose.gpu.yml run --rm --no-deps -T worker python -`. `scripts/gpu_check.ps1` runs the whole check.


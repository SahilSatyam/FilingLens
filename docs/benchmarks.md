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
| Full ingest from SEC, clean clone, CPU | 513 s (at `09026fd`); 488 s earlier at `c37f234` | command output, two clean-clone tests |
| Tier A run time, CI (Ubuntu) | 6m09s job | [CI run 51829778392](https://github.com/SahilSatyam/FilingLens/actions/runs/51829778392) |

## Notes
- Test-split numbers were tuned on test (the lexical switch came after the first test run). They are not a held-out estimate.
- The judge and the generator are the same model (`deepseek-flash`), so groundedness carries that bias.
- Latency is on CPU and moves with machine load. The rerank stage dominates; see the hardware note in `final_report.md`.
- GPU numbers use `.venv-gpu` (torch 2.14.1+cu130, `EMBED_DEVICE=cuda`) and cover ingest embedding only. Rerank, query embedding, cassettes and CI stay on CPU (R66).
- Reproduce embedding: `EMBED_DEVICE=cpu|cuda python scripts/bench_embed.py` with `DATABASE_URL` on an indexed corpus.


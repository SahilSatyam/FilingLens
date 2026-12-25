# M2 reranker A/B (T2.10, optional)

Dev split, 9 answerable questions, frozen dev config (`rerank_n=30`), offline. Script: `scripts/rerank_ab.py`.

| Reranker | Recall@5 | Recall@10 | MRR | nDCG@10 | hit@5 | hit@10 |
|---|---|---|---|---|---|---|
| `cross-encoder/ms-marco-MiniLM-L-6-v2` (current) | 0.611 | 0.778 | 0.529 | 0.555 | 6 | 8 |
| `BAAI/bge-reranker-base` | 0.778 | 0.778 | 0.467 | 0.527 | 8 | 8 |

nDCG@10 gain: -0.028 (none). bge has more hits at 5 (+2 questions) but a lower MRR.

Latency: bge-reranker-base was 3 to 8 times slower than MiniLM on CPU in two runs. Both runs overlapped with other work on this machine, so the absolute times are not reliable and are not reported as a measurement. Clean retrieval latency is in `m2_summary.md`.

Decision: not adopted. No quality gain on dev and a large latency cost. Owner approval is not needed to keep the current reranker.

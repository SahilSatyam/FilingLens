# M2 summary (2026-12-25)

Host: Windows 11 laptop, CPU only, bge-small + MiniLM-L6, Postgres 16 + pgvector 0.8 in Docker. Corpus: 6 filings, 2693 chunks. Dataset: `eval/golden/v1.jsonl`, 40 questions, all approved by the owner (T2.6). 36 are answerable and scored here; 4 are unanswerable (abstention is M3).

## Frozen config (`eval/retrieval_config.json`)
`ef_search=100, candidates=50, w_dense=1.0, w_lex=0.7, lexical_mode=websearch, rerank=true (MiniLM-L6), rerank_n=30, top_k=10`. Chosen on dev only, by the rule written before the run (highest MRR, then Recall@10, then the earlier grid row). The winner beat `base` by 0.002 MRR, which is a rank change on one question: treat it as a tie. Grid: `docs/reports/m2_tuning.md`.

## Results (real runs, MLflow experiment `filinglens-retrieval`, also in `eval_runs`)
| Split | Questions | Recall@5 | Recall@10 | MRR | nDCG@10 | hit@5 | hit@10 | MLflow run |
|---|---|---|---|---|---|---|---|---|
| dev | 9 | 0.611 | 0.778 | 0.529 | 0.555 | 6 | 8 | `78563a711d89425c8c09ec3b172256e3` |
| test (run once) | 27 | 0.685 | 0.704 | 0.628 | 0.635 | 20 | 20 | `8e216c53d5e04a6e9f26f64cf632d5f7` |

One test question is 3.7 points; one dev question is 11.1 points. Differences under about 10 points are noise at this size.

## Latency (R24), this machine, test split, 27 queries, model warm
| Stage | p50 ms | p95 ms |
|---|---|---|
| embed | 33 | 42 |
| SQL | 15 | 23 |
| rerank | 1802 | 2334 |
| total | 1847 | 2376 |

R24 target: total p95 <= 1.5 s, rerank <= 300 ms. **Missed.** Rerank is 97% of the time (30 pairs, up to 512 tokens, CPU). Without rerank the total is about 55 ms but MRR drops from 0.527 to 0.500 and Recall@10 from 0.778 to 0.667 on dev.

## Verification checks
1. Full `top_k` with every filter combination: pass (`tests/test_retrieval_corpus.py`, 21 filter x query cases, plus 3 iterative-scan modes).
2. `EXPLAIN` uses the partial HNSW index: pass (also without forcing it).
3. 40 questions approved, offset validator passes: pass (`tests/test_golden.py`).
4. Metric tests with hand-computed values: pass.
5. Dev and test Recall@5/@10 and MRR in MLflow with counts: pass (run IDs above).
6. p50/p95 measured: done. **Owner must confirm or revise R24.**
7. `docs/reports/m2_lexical.md`: pass. The lexical leg returns zero rows for all 9 dev questions (AND matching), so it is off in practice.
8. Replace R50 retrieval floors with "measured minus owner-approved band": **needs owner approval of the band.** The guessed floors fail: Recall@10 floor 0.85 against 0.704 measured. Proposal: band 0.10 at this sample size, giving Recall@10 >= 0.60 and MRR >= 0.53 (test). `requirements.md` is not changed yet.

## Decisions for the owner
1. R24: (a) revise to the measured p95 2.4 s with rerank; (b) cut rerank cost (`rerank_n=15`, token limit 256) and re-tune on dev; (c) drop rerank for the fast path. Option (b) is cheap to try.
2. R50 band: approve 0.10 or give another.
3. Lexical leg (see `m2_lexical.md`): keep, switch to OR, or add BM25.
4. 7 of 27 test questions have no hit in the top 10. Failure analysis of those is the next lever for quality.

Reranker A/B: `docs/reports/m2_rerank_ab.md`. bge-reranker-base not adopted.

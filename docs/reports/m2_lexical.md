# M2 lexical comparison (T2.9, R27)

Question: is `ts_rank_cd` clearly worse than true BM25 for the lexical leg?

Setup. Dev split only, 9 answerable questions (one question = 11 points). Non-TOC chunks, same `embed_text` for all three. BM25 is `pg_search` 0.28.4 (`paradedb/paradedb:0.28.4-pg17`) in a throwaway container with an English stemmer, not in compose. Script: `scripts/lexical_compare.py`. Metric: Recall@50 of gold spans covered by the top 50 chunks (50% overlap rule).

| Lexical method | Recall@50 | Recall@10 | Questions with hit@50 | Questions with zero rows | p50 ms |
|---|---|---|---|---|---|
| `ts_rank_cd`, `websearch_to_tsquery` (current) | 0.000 | 0.000 | 0 of 9 | 9 | 1.3 |
| `ts_rank_cd`, OR of all words | 0.722 | 0.444 | 7 of 9 | 0 | 30.5 |
| BM25 (`pg_search`) | 0.833 | 0.778 | 8 of 9 | 0 | 5.0 |

## Findings
1. The current lexical leg is empty. `websearch_to_tsquery` joins all words with AND. A full question never matches one chunk, so all 9 queries return zero rows. Today's hybrid search is dense search plus rerank. This is also why `w_lex` had no effect in the tuning grid (`m2_tuning.md`).
2. With OR matching, `ts_rank_cd` works (0.722 at 50).
3. BM25 is better than the OR version: +0.11 at Recall@50 (1 question) and +0.33 at Recall@10 (3 questions). With n=9 this is a direction, not proof.
4. In the full pipeline on dev, the OR lexical mode did not help: MRR 0.516 and Recall@10 0.722, against 0.527 and 0.778 for the current setting. Without the reranker, OR gave MRR 0.380 against 0.500 for dense-only plus fusion. The reranker hides lexical differences.

## Decision
R27 says switch only if `ts_rank_cd` is clearly worse. It is worse on its own, but not clearly worse in the full pipeline, and BM25 needs a second Postgres image (pg_search is not in the pgvector image). That adds a service. **Keep `ts_rank_cd`. Do not add BM25.** The frozen config keeps `lexical_mode=websearch`, chosen by the pre-set rule on dev.

Owner decision needed: the lexical leg is effectively off. Options: (a) accept it and remove the lexical leg later to keep the design simple; (b) switch the leg to the OR query in M3 and re-tune; (c) adopt BM25 and its image. With 9 dev questions none of these can be separated by data.


## Update (2026-12-25)
The owner later chose (b): the lexical leg uses OR matching (`lexical_mode=or`), no BM25. The frozen config is now OR. That choice was made after the first test run; see `m2_summary.md`.


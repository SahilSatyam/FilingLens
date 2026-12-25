# M3 summary (2026-12-25)

Pipeline: `retrieve -> generate -> verify` (LangGraph), DeepSeek `deepseek-chat` through Portkey, citations verified in code. REST `POST /v1/diligence/query`, `/healthz`, `/readyz`; LangChain tool `query_10k_diligence` over the same function. Retrieval uses the frozen M2 config (OR lexical, MiniLM rerank_n 30).

## Dev end-to-end run (live, T3.9)
MLflow run `dfe4b7171907406f9bb29581d0674c53`, experiment `filinglens-e2e`, 10 dev questions (9 answerable, 1 unanswerable). Cassettes recorded in `eval/cassettes/`.

| Metric | Value | Count |
|---|---|---|
| Answered (answerable) | 8 of 9 | 1 wrongly `not_disclosed` (q13) |
| Refused | 0 | |
| Groundedness (judge, informational) | 0.929 | 13 of 14 claims supported |
| Citation precision (cited chunks that overlap gold) | 0.667 | 8 of 12 cited chunks |
| Abstention on unanswerable | 1.00 | 1 of 1, no figures |
| Judge quotes that failed verification | 0 | |
| End-to-end latency p50 / p95 | 2.77 s / 3.34 s | 10 queries, live, this machine, judge calls excluded |

Notes. Dev has 9 answerable questions, so one question is 11 points. Groundedness does not gate (judge calibration is not approved). Citation precision is low because the model also cites chunks that are related but not the gold span; this is a metric of retrieval-plus-citation, not of quote validity (every quote is verbatim by construction).

## Verification checks
1. Five sample questions through the API: schema-valid, every quote a verbatim substring of its chunk read from the database (`scripts/m3_check_answers.py`): **pass**, 5 of 5 plus 4 unanswerable. One answerable sample (q15) came back `not_disclosed`: a false abstention, not a wrong answer.
2. All 4 unanswerable questions (q37 to q40) return `not_disclosed` with no figures: **pass**.
3. Verifier unit tests for missing chunk ID, non-verbatim quote, wrong year or ticker, all claims dropped, empty retrieval: **pass** (`tests/test_verify.py`).
4. `llm_calls` has one row per call (one API request added exactly one `generate` row with tokens and latency). Search for the DeepSeek key in repo files, git history, container logs, both Postgres databases, MLflow artifacts: **0 matches**. 54 cassette files (at the time; 133 after M4) hold no key: **pass**.
5. Judge calibration agreement recorded: 41 of 42, kappa 0.964 against **draft** labels (`m3_judge_calibration.md`). **Owner must approve the labels and the agreement level.** Until then the judge does not gate.
6. End-to-end p50 2.77 s, p95 3.34 s on dev (R25 target p95 15 s): measured. **Owner must confirm or revise R25.**
7. Agent-style tool call (`scripts/langchain_smoke.py`): same output fields as REST: **pass**. The script calls the tool with a tool-call message; it does not run an LLM agent loop.
8. `/readyz` returns 503 with Portkey stopped and 200 after start: **pass**.

## Open items for the owner
1. Approve or correct the 42 judge-calibration labels and give an agreement level (for example kappa >= 0.8 on the genuine pairs).
2. Confirm R25 (measured p95 3.34 s).
3. False abstentions: 1 of 9 answerable on dev and 1 in the 5-question API sample. Retrieval misses cause most of them (7 of 27 test questions had no hit in the top 10).
4. DeepSeek prices are not configured, so `llm_calls.cost_usd` is NULL. Give the price table if cost is needed.


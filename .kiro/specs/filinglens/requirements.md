# FilingLens Requirements

Status: draft for owner review. Inputs: `.kiro/steering/standards.md`, `docs/research/market_and_stack.md` (owner-approved picks), research notes 01 to 04.

Format: EARS. "The system" is FilingLens. Each requirement has an ID (R1..) that `tasks.md` cites.

Approved scope: corpus is 5 filings plus 1 prior-year filing (Apple, J&J, Exxon, JPMorgan, Weyco FY2025, Weyco FY2024). XBRL `companyfacts` is out of v1. Hosting is local only (`docker compose up`). Generator and judge LLM is DeepSeek, called through the Portkey OSS gateway, with the key in env `DEEPSEEK_API_KEY`.

Latency and throughput numbers below are **targets to be verified on the owner's machine in M2/M3**. They are not measurements. Where a number is a guess it says so.

## A. Ingestion

**R1** (ubiquitous) The system shall ingest SEC 10-K filings from EDGAR iXBRL HTML, not PDF.

**R2** (ubiquitous) The system shall send a declared `User-Agent` (name and email from env `SEC_USER_AGENT`) and `Accept-Encoding: gzip` on every EDGAR request.

**R3** (ubiquitous) The system shall limit EDGAR traffic to at most 5 requests/second through one shared throttle, below the SEC limit of 10.

**R4** (event) When a filing is downloaded, the system shall cache the raw HTML on disk by accession number, and re-parsing shall not call SEC.

**R5** (ubiquitous) The system shall split each filing into Items, and a chunk shall never cross an Item boundary.

**R6** (ubiquitous) The system shall store, per chunk: ticker, CIK, accession, fiscal year, Item, heading path, character offsets into the normalized filing text, and a `chunker_version`.

**R7** (ubiquitous) The system shall keep one table as one chunk when it fits the embedder limit, with caption, units, period headers and footnotes attached.

**R8** (state) While a table exceeds the embedder limit, the system shall split it by row groups and repeat header and units in every piece.

**R9** (ubiquitous) The system shall prepend a breadcrumb ("AAPL 10-K FY2026 > Item 7 > Liquidity") to each chunk text before embedding, and store the original text separately for quoting.

**R10** (ubiquitous) The system shall use prose chunks of about 400 tokens with a small overlap, under the 512-token cap of bge-small-en-v1.5.

**R11** (event) When Item parsing yields an empty Item or one under a minimum length, the system shall log a structured warning with ticker, year and Item, and mark the filing `needs_review`. It shall not drop the filing silently.

**R12** (ubiquitous) The system shall make ingestion idempotent: running the same filing twice shall produce no new rows and no changed rows. Chunk identity is `chunk_hash = sha256(accession + section + normalized_text + chunker_version)`.

**R13** (ubiquitous) The system shall key every embedding by `(chunk_id, model_id)`, and shall never mix two embedding models in one index.

**R14** (event) When a Celery task fails with a transient error (network, 429, 5xx), the system shall retry with exponential backoff and jitter, at most 5 times.

**R15** (event) When a Celery task fails with a parse error, the system shall not retry. It shall write the filing and error to the `dead_letters` table and set `filings.status = 'failed'`.

**R16** (ubiquitous) The system shall hold pipeline state in Postgres (`filings.status`: `pending`, `downloaded`, `chunked`, `embedded`, `indexed`, `failed`, `needs_review`). Celery shall only move work.

**R17** (performance, target) The system shall ingest the 6-filing corpus end to end (download excluded, cache warm) in 15 minutes or less on the owner's CPU-only machine. Guess; set from the M1 measurement.

**R18** (performance, target) The embedding step shall batch chunks and shall load the model once per worker process.

## B. Retrieval

**R19** (ubiquitous) The system shall run hybrid retrieval: dense (pgvector HNSW, cosine, `m=16`, `ef_construction=64`) and lexical (`tsvector` + GIN, `ts_rank_cd`, query terms joined with OR because AND matching returned zero rows for full questions, see `docs/reports/m2_lexical.md`), each top 50.

**R20** (ubiquitous) The system shall fuse the two lists with Reciprocal Rank Fusion, `k=60`, in one SQL query, with starting weights 1.0 dense and 0.7 lexical.

**R21** (ubiquitous) The system shall rerank the top 30 to 50 fused candidates with `cross-encoder/ms-marco-MiniLM-L-6-v2` and return the top `k` (default 8).

**R22** (event) When a query carries filters (ticker, fiscal year, Item), the system shall apply them in both retrieval legs, and shall return the full requested count when enough rows exist (use `hnsw.iterative_scan` or a pre-filter; verify in M2).

**R23** (ubiquitous) The system shall set `hnsw.ef_search` to at least the candidate count (default 100). Tune on the dev split only.

**R24** (performance, target) Retrieval (embed query, hybrid SQL, rerank) shall have p95 latency of 2.5 s or less on the 6-filing corpus on a CPU-only laptop, with rerank (`rerank_n=30`) at 2.4 s or less. Measured in M2 (test split, 27 queries, OR config): total p50 1.96 s, p95 2.50 s; rerank p50 1.87 s, p95 2.38 s. Owner accepted these values (2026-12-25); no retune.

**R25** (performance, target) The end-to-end `query_10k_diligence` call shall have p95 latency of 3.4 s or less with DeepSeek generation (network bound). Measured in M3 on the dev split, 10 live queries, judge calls excluded: p50 2.77 s, p95 3.34 s. Owner accepted 3.34 s on 2026-12-25 and is not optimising timings.

**R26** (ubiquitous) The system shall exclude table-of-contents and cross-reference-only chunks from results (flagged at ingest, filtered at query).

**R27** (ubiquitous) The system shall include a measured comparison of `ts_rank_cd` against true BM25 (pg_search, pinned) on lexical Recall@50, run offline in M2. The system shall switch only if `ts_rank_cd` is clearly worse.

## C. Generation and citation grounding

**R28** (ubiquitous) The system shall send generation calls to DeepSeek through the Portkey gateway only. No component shall call a provider directly.

**R29** (ubiquitous) The system shall answer only from retrieved chunks. The prompt shall carry chunk IDs, and the model shall return structured output matching the `DiligenceAnswer` schema.

**R30** (ubiquitous) Every claim in an answer shall carry at least one citation with `ticker`, `filing_year`, `section`, `chunk_id` and `quote`.

**R31** (ubiquitous) The system shall verify, in code, that each cited `chunk_id` exists in the retrieved set, and that each `quote` is a verbatim substring of that chunk's original text (after whitespace normalization).

**R32** (event) When any citation fails R31, the system shall drop that claim. If no claim remains, the system shall return `status = "refused"`.

**R33** (event) [Met 2026-12-27: floor 0.0 on the best rerank logit (`RELEVANCE_FLOOR`); below it the answer is `not_disclosed` with reason `below_relevance_floor` and no LLM call. It changes no golden answer; see `docs/reports/final_report.md`.] When retrieval returns no chunk above the relevance floor, or the model returns no supported claim, the system shall return `status = "not_disclosed"` with no figures in the answer text.

**R34** (ubiquitous) The system shall report numbers with their units and period as written in the cited chunk. It shall not compute derived figures unless every input is cited.

**R35** (ubiquitous) The system shall call DeepSeek at temperature 0 and a fixed seed where the API accepts one.

**R36** (ubiquitous) [Met 2026-12-27 for eval runs: `llm_calls.json` and `llm.*` metrics per MLflow run; API calls outside a run go to `llm_calls` only.] The system shall log each LLM call (model, prompt hash, tokens in/out, latency, status, cache hit, cost estimate) to the `llm_calls` table and to MLflow.

## D. Evaluation and CI gate

**R37** (ubiquitous) The system shall keep a golden set of 40 questions: 10 dev, 30 test, at least 4 unanswerable, covering lookup, table, multi-section and cross-year types across 4 to 6 filings.

**R38** (ubiquitous) Gold evidence shall be a quote plus character offsets into a frozen, hashed, normalized filing. It shall not use chunk IDs.

**R39** (ubiquitous) Workers may draft golden questions and gold quotes from the raw filings. The owner shall review and approve every question before it counts (`status = approved` in the dataset file). Unapproved questions shall be excluded from gates.

**R40** (ubiquitous) A retrieval hit shall mean the retrieved chunk overlaps the gold span by at least 50% of the gold span.

**R41** (ubiquitous) The system shall report Recall@5, Recall@10, MRR (gate), Precision@K (informational), abstention rate on unanswerable questions, groundedness, and citation precision. Counts shall be reported next to rates, because one question is 2.5 points at n=40.

**R42** (ubiquitous) The system shall judge groundedness per claim with enum verdicts (`supported`, `contradicted`, `not_in_context`) and a verbatim evidence quote that code verifies. Scores are computed in code, not by the LLM.

**R43** (ubiquitous) The judge shall run at temperature 0, with results cached by input hash. Judge calibration against 30 to 50 hand-labeled pairs shall be recorded before the judge score gates anything. The owner set the agreement level at 0.90 (accuracy against the approved labels); the judge may gate at agreement >= 0.90. Measured: 0.976 on 42 pairs (see docs/reports/m3_judge_calibration.md for the limits of this evidence).

**R44** (ubiquitous) The system shall make the dataset hash and version part of every eval run record. No tuning shall use the test split.

**R45** (CI hard gates) The CI shall fail on any of: invalid schema, a cited ID not in the retrieved set, a quote not verbatim, any live network call in Tier A, a figure in an answer to an unanswerable question.

**R46** (CI Tier A) On every PR, the CI shall run offline: the real local retriever on frozen fixtures, flat exact search, fixed seeds. Generation and judge calls shall be replayed from recorded cassettes. A cassette miss shall fail the run.

**R47** (CI Tier A threshold) Tier A shall compare metrics with the committed `metrics.baseline.json` and fail when a metric drops by more than 0.02 absolute.

**R48** (CI Tier B) A nightly or manual job shall run live (real DeepSeek) with N=3 repeats and report the mean and spread. It shall alert on drift and shall not block PRs.

**R49** (ubiquitous) The baseline shall change only through an explicit PR that updates `metrics.baseline.json` with the run ID that produced it.

**R50** (ubiquitous) Retrieval floors on the test split shall be Recall@10 >= 0.60 and MRR >= 0.53: the M2 measured values (websearch config: 0.704 and 0.628) minus a band of 0.10 approved by the owner on 2026-12-25. Floors for the other gated metrics (groundedness, citation precision, abstention, answered rate, pooled and split recall and MRR) are the Tier A baseline (run 6eb14833dd9443df92a44a5b29fa8757) minus 0.10, recorded in metrics.baseline.json. The owner confirmed that band on 2026-12-26. Note: the test-split numbers were tuned on test (see docs/reports/final_report.md).

**R51** (ubiquitous) Every reported metric shall come from a real run recorded in MLflow. No fabricated or hand-typed benchmark numbers.

## E. Model and prompt lifecycle (MLflow)

**R52** (ubiquitous) The system shall use MLflow 3.x (pinned) with a Postgres backend store.

**R53** (ubiquitous) The system shall register `filinglens-retriever` in the MLflow registry. Its artifact is a config (embed model, reranker, chunker version, RRF params, `ef_search`, top-k values).

**R54** (event) When a retriever version passes Tier A and the owner-approved floors, the system shall tag it `eval_status=passed` and allow alias `staging`. Alias `production` shall move only after a staging smoke test passes.

**R55** (ubiquitous) The serving API shall load the retriever and prompt config by alias (`models:/filinglens-retriever@production`), with a local cached copy.

**R56** (event) When a promotion causes a regression, the operator shall roll back by moving the alias to the previous version. No data migration shall be needed for a config-only rollback.

**R57** (ubiquitous) Prompts shall live in the MLflow Prompt Registry (immutable versions, mutable aliases). If the pinned MLflow version lacks it, prompts shall be registered as config artifacts of the same model.

## F. API and agent tool

**R58** (ubiquitous) The system shall expose `POST /v1/diligence/query` (FastAPI) and the LangChain tool `query_10k_diligence` with the same Pydantic request and response schemas.

**R59** (ubiquitous) The system shall validate all inputs and outputs with Pydantic v2 and shall reject unknown fields.

**R60** (ubiquitous) The system shall expose `GET /healthz` (process up) and `GET /readyz` (Postgres, Redis, Portkey reachable, retriever alias loaded).

## G. Non-functional

**R61** (ubiquitous) The full local stack (Postgres+pgvector, Redis, Celery worker, MLflow, Portkey gateway, API) shall start with `docker compose up`. No other service shall exist.

**R62** (ubiquitous) The system shall read secrets (`DEEPSEEK_API_KEY`, `SEC_USER_AGENT`, DB passwords) from env only. `.env.example` shall list every variable without values. The key shall never appear in git, logs, MLflow params, cassettes or `llm_calls`.

**R63** (ubiquitous) The system shall emit structured JSON logs with a request or task ID. Library code shall not use `print`.

**R64** (ubiquitous) The system shall set explicit seeds for any random step and record them in the MLflow run.

**R65** (ubiquitous) Core modules shall pass `mypy --strict`, `ruff check` and `ruff format --check`. New logic shall ship with unit tests. Pipeline behavior shall have integration tests against a real Postgres container.

**R66** (ubiquitous) The system shall run query embedding and reranking on CPU with no paid key, whatever `EMBED_DEVICE` says. Ingest embedding uses `EMBED_DEVICE` (`auto` by default: CUDA when an NVIDIA GPU is available, else CPU); stored vectors and `model_id` do not depend on the device. Only generation and judge calls use DeepSeek.

**R67** (ubiquitous) Workers shall commit locally and shall never `git push`.

**R68** (ubiquitous) Schema changes shall ship as versioned migrations (Alembic) that can be applied on an empty database to reach the current schema.

## Open risks

1. **Judge and generator share a model family (DeepSeek).** The research standard asks for a different family to limit self-preference bias. Mitigation: different model ids (chat vs reasoner), verbatim-quote verification in code, hand-labeled calibration (R43). The bias stays a known limit; report it with the metrics.
2. **No dated model pin.** DeepSeek aliases may change behind the same name. Cassettes (R46) pin Tier A, but Tier B can drift. Record the response `model` field in `llm_calls`.
3. **Latency numbers (R17, R25) are guesses** until measured. R24 was measured in M2.
4. **Generation floors (R50) are guesses** until the first M3 baseline run. Retrieval floors were set in M2.
5. **Item parsing quality of edgartools** on these 6 filings is untested. JPMorgan Items are mostly cross-references and may need a fallback.
6. **Worker-drafted questions** can leak from the indexed text. R38 and R39 limit this (paraphrase, owner review), but the owner review is the real control.
7. **`hnsw.iterative_scan`** is unverified at the pinned pgvector image.
8. **Data egress:** chunk text goes to DeepSeek (a third party, outside the box). Filings are public, so low impact, but the owner should confirm.
9. **Cassette staleness:** any prompt or chunker change invalidates cassettes and needs a live re-record (costs DeepSeek tokens).





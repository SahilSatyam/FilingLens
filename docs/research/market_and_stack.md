# FilingLens: market and stack research (Gate 1)

Status: for owner approval. Date: 2026-12-25.
Inputs: `FilingLens-research/01..04` notes and `.kiro/steering/standards.md`.

Tags kept from the notes: **[V]/[F]** = read from a source in the research session. **[K]** = from background knowledge, not fetched. Treat [K] as unverified. Section 8 lists every [K] claim a design decision depends on.

## 1. Summary

- FilingLens answers private-equity diligence questions over SEC 10-K filings, with cited evidence.
- General LLM+RAG is weak on filings. FinanceBench: GPT-4-Turbo with a vector store was wrong or refused 81% of a 150-question sample [F].
- Naive chunking is a main cause. Tables split from headers and units, and Item boundaries get ignored. So chunking is structure-first and table-aware.
- Corpus: 5 filings from EDGAR (live accession numbers), plus one prior-year filing for year-over-year questions.
- Stack: Postgres + pgvector HNSW and `tsvector`, fused with RRF, then a small cross-encoder rerank. Celery + Redis for ingest. MLflow 3.x aliases for promotion. Portkey open-source gateway for LLM calls.
- Evaluation: 40-question golden set with evidence as quotes + character offsets (survives re-chunking). Offline replay CI gate against a committed baseline.
- Everything runs on CPU and stock Postgres. No paid key is needed for the core path.

## 2. PE diligence needs

PE users read a 10-K to screen a target, test earnings quality, size leverage, and find hidden liabilities. Where the answers live:

| Need | 10-K location |
|---|---|
| Business model, customers, suppliers | Item 1 |
| Risk delta year over year | Item 1A (diff two filings) |
| Earnings drivers, liquidity, non-GAAP | Item 7 (MD&A) |
| Debt, leases, contingencies, segments, tax | Item 8 notes |
| Legal exposure | Item 3, Item 8 contingencies |
| Material weakness | Item 9A |
| Cyber | Item 1C, 1A |
| Credit agreements, contracts | Item 15 exhibits |

Workflow [K]: screen business, check earnings quality, size leverage, find hidden liabilities, diff risks, check concentration, check controls.

Chunking failure modes that drive requirements (engineering judgment, consistent with arXiv 2402.05131 [F]):
- Table header, units ("in thousands") or period columns separated from the numbers.
- Wrong-year column cited.
- Footnotes detached from their table.
- Chunks crossing Item boundaries.
- Table-of-contents hits outranking real content.
- Exact terms ("SOFR + 3.25%", "Term Loan B") missed by dense-only search.

Requirements that follow:
1. Parse HTML/iXBRL, not PDF.
2. Store Item, heading path, fiscal year, CIK, accession and offsets per chunk.
3. One table is one chunk where it fits, with caption, units and footnotes.
4. Hybrid dense + lexical retrieval with metadata filters.
5. Every answer cites chunk, Item and location.
6. Refuse when the filing does not say ("not disclosed").

Golden-set question types: 25 candidate questions are drafted in note 01 section 5 (numeric/table, text, multi-hop, cross-year). At least 3 must be unanswerable cases.

## 3. EDGAR ingestion and chosen corpus

### Access rules [per note 02; rate-limit block duration is [K]]
- Declare a `User-Agent` (name + email). Requests without one get 403.
- Maximum 10 requests/second per user. Plan 5 req/s with one shared throttle.
- Send `Accept-Encoding: gzip`. No API key. Do not scrape browse-edgar pages.
- Cache raw HTML on disk by accession so re-parsing never re-hits SEC.

Endpoints: `data.sec.gov/submissions/CIK##########.json` (filing list), `www.sec.gov/files/company_tickers.json`, `www.sec.gov/Archives/edgar/data/{cik}/{accession-no-dashes}/{primaryDocument}`, `data.sec.gov/api/xbrl/companyfacts/CIK##########.json`.

Verified [V]: the Apple main document returned 200 and contains `ix:nonNumeric`, so modern 10-Ks are iXBRL HTML.

### Parsing
| Option | Verdict |
|---|---|
| sec-edgar-downloader | Download only. No Item parsing. |
| edgartools | Fetch + Item split + tables to DataFrames. **Pick.** |
| Hand-written lxml/regex | Fallback only. Skip the table-of-contents hit, take the last heading match before the next Item. |

Tables: keep each as markdown/CSV with caption and heading. Drop layout tables. Strip iXBRL wrappers but keep text. Drop `ix:hidden`. Use `companyfacts` XBRL JSON for exact numbers.

### Chosen corpus (accessions read live from data.sec.gov, 2026-12-25) [V]
| Company | Sector | CIK | Accession | Period |
|---|---|---|---|---|
| Apple Inc. | Tech hardware | 0000320193 | 0000320193-26-000026 | 2026-09-26 |
| Johnson & Johnson | Pharma/health | 0000200406 | 0000200406-26-000016 | 2025-12-28 |
| Exxon Mobil | Energy | 0000034088 | 0000034088-26-000045 | 2025-12-31 |
| JPMorgan Chase | Banking | 0000019617 | 0001628280-26-008131 | 2025-12-31 |
| Weyco Group | Small-cap apparel | 0000106532 | 0001104659-26-027690 | 2025-12-31 |
| Weyco Group (prior year, for YoY) | | 0000106532 | 0001558370-25-002984 | FY2024 |

Why: five different sectors, one small filer, and a bank whose Items are mostly cross-references (stress test for Item parsing). Submission sizes are 11-65 MB with exhibits; the main HTML is smaller (measure at download).

Not checked: edgartools Item quality on these filings was never run. The Weyco FY2024 accession was listed but its period was not re-read.

## 4. Stack patterns

### pgvector + Postgres lexical [V unless noted]
- HNSW, cosine ops, `m=16`, `ef_construction=64`. Build the index after bulk load.
- `hnsw.ef_search` default 40. Must be at least the candidate K. Tune 80-200 on the eval set.
- `vector` indexes up to 2,000 dims. 384-dim bge-small fits.
- A `WHERE` filter (ticker, year, Item) is applied after the ANN scan and can return fewer than K rows. Fix: `hnsw.iterative_scan` (pgvector 0.8+) [K], or partitioning by filing year, or a btree pre-filter.
- `ts_rank`/`ts_rank_cd` are not BM25: no corpus IDF, no k1/b saturation [K].

### Celery + Redis ingest [K]
- Idempotency: `chunk_hash = sha256(accession + section + normalized_text + chunker_version)`. Upsert `ON CONFLICT DO NOTHING`. Key vectors by `model_id`.
- One task per filing. Retry with backoff + jitter, max 5. Parse errors go to a dead-letter table, not retried.
- `acks_late=True`, `reject_on_worker_lost=True`, `worker_prefetch_multiplier=1`. Safe only because tasks are idempotent.
- Redis visibility timeout (default 1 h) must exceed the longest task.
- Postgres holds state (`filings.status`: pending, chunked, embedded). Celery only moves work. Skip the result backend.
- Load the embedding model once per worker process.

### Embeddings and rerankers [K]
| Model | Dim | Max tok | Note |
|---|---|---|---|
| bge-small-en-v1.5 | 384 | 512 | Local, CPU, query prefix for queries only |
| all-MiniLM-L6-v2 | 384 | 256 | Cap too tight for 10-K chunks |
| bge-base-en-v1.5 | 768 | 512 | About 3x slower |
| OpenAI text-embedding-3-small | 1536 | 8191 | API, key needed, data leaves the box |

| Reranker | Params | Note |
|---|---|---|
| ms-marco-MiniLM-L-6-v2 | ~22M | Fast on CPU. Trained on web QA. |
| bge-reranker-base | ~278M | Stronger, about 10x slower |

Latency figures are order-of-magnitude only. Measure on target hardware.

### MLflow [V unless noted]
- Registry aliases (`models:/<name>@<alias>`) replace legacy stages. Prompt Registry has immutable versions + mutable aliases; alias loads cache 60 s.
- `mlflow.genai.*` prompt APIs need MLflow 3.x [K]. Pin the version.
- Registry needs a database-backed store, so use Postgres [K].

### Portkey [V for OSS features; K for the OSS vs hosted split]
- OSS gateway runs in Docker, OpenAI-compatible, config-driven retry, fallback, load balance, timeout. Local console logs at `:8787/public/`.
- Works with no Portkey key: provider key only, config via `x-portkey-config` header.
- Persistent cost/latency analytics, virtual keys, budgets and semantic cache are hosted/paid [K].

## 5. Eval standards

- **Golden set:** 40 questions, 10 dev (tuning) and 30 held-out test. Mix: lookups, tables, multi-section, cross-year, 4 unanswerable. Spread over 4-6 filings. One question = 2.5 points at n=40, so report counts.
- **Gold evidence:** quote + char offsets into a frozen, hashed, normalized filing. No chunk IDs, so re-chunking does not break it. Hit = chunk overlaps gold span by at least 50% of the gold span. Pin accession numbers.
- **Leakage controls:** paraphrase questions. No LLM-drafted questions from indexed chunks. Dataset is hashed and versioned. Never tune on the test split. Add closed-book checks for memorization.
- **Metrics:** Recall@5, Recall@10, MRR gate. Precision@K informational only (capped by gold count). Unanswerable questions scored separately as abstention rate.
- **Judge:** per-claim enum verdicts (`supported | contradicted | not_in_context`) with a verbatim evidence quote that code verifies. Score computed in code. Pinned dated model, temperature 0, cached by hash, different family from the generator. Calibrate on 30-50 hand-labeled pairs.
- **Hard gates (zero tolerance):** schema valid, cited IDs exist, quoted spans verbatim, no live network in CI, unanswerable questions get no figure.
- **CI:**
  - Tier A (every PR): offline. Real local retriever on frozen fixtures, flat exact search, fixed seeds. Generation and judge replayed from recorded cassettes. A cache miss fails the test. Tolerance 0.02.
  - Tier B (nightly/manual): live, N=3 repeats. Alert on drift. Baseline refresh only by an explicit PR.
  - Gate against a committed `metrics.baseline.json`, not an absolute number. Ratchet up, never lower silently.
- Starting floors (guesses, replace with measured baseline minus band): Recall@10 >= 0.85, MRR >= 0.55, groundedness >= 0.90, citation precision >= 0.90.

## 6. Recommended design decisions

| Decision | Options and trade-off | **Pick** |
|---|---|---|
| Chunking | Fixed-size: simple, splits tables, mixes Items. Section-aware + table-preserving: more parser work, fixes the main failure modes. | **Section-aware, table-preserving.** Never cross an Item. About 400 tokens for prose (under the 512 embedder cap), small overlap, breadcrumb prefix ("AAPL 10-K FY2026 > Item 7 > Liquidity"). One table = one chunk, big tables split by row groups with header + units repeated. Metadata: item, heading path, offsets, units. |
| Embedding model | bge-small: free, private, CPU, 384 dims. OpenAI small: fast, costs money, needs key, data leaves. bge-base: better, 3x slower. | **bge-small-en-v1.5** (384, local). OpenAI small kept as an A/B variant behind the gateway, logged in MLflow. Never mix models in one index. Deterministic local embeddings also make Tier A CI real. |
| Reranker | MiniLM-L6: fast, web-QA trained. bge-reranker-base: stronger, about 10x slower. | **ms-marco-MiniLM-L-6-v2** on top 30-50 fused candidates (target under ~300 ms). Test bge-reranker-base offline. Adopt only if nDCG gain justifies latency. |
| Hybrid fusion | RRF: rank-only, no score normalization, no tuning. Weighted sum: needs per-query normalization, fragile without labels. | **RRF in one SQL query**, k=60, top-50 per side, per-side weights starting at 1.0 dense / 0.7 lexical. Weights are a starting guess. Tune on the dev split only. Weighted sum only if eval shows a gain. |
| Lexical search | `ts_rank_cd`: stock Postgres, no extension, not BM25. pg_search / VectorChord-BM25: true BM25, custom image, young or AGPL [K], breaks managed Postgres. | **`tsvector` + GIN + `ts_rank_cd`** (normalization flag 32 or 1) for top-50. Include a measured comparison against true BM25 (pg_search, pinned) in the eval. Switch only if lexical Recall@50 is clearly worse. |
| Portkey mode | OSS Docker gateway: no Portkey key, retry/fallback/timeout, no persistent analytics. Hosted: dashboards, semantic cache, needs key and may cost. | **OSS gateway in Docker** as a compose service, for LLM and API-embedding calls only. Own cost/latency logging (MLflow metrics + `llm_calls` table). Core path with local bge needs no key. Hosted is optional, off by default. |
| MLflow registry | Legacy stages: deprecated. Aliases + tags: current. Plain file store: no registry. | **MLflow 3.x, Postgres backend, aliases.** Register `filinglens-retriever` (config artifact: embed model, reranker, params). Flow: register, eval, tag `eval_status=passed`, alias `staging`, smoke test, move `production`. Rollback = move alias. Prompts use the same aliases. |
| CI gate | Live eval in CI: flaky, costs money. Offline replay: deterministic, needs cassettes. | **Two tiers (section 5).** PR gate is offline replay vs committed baseline, tolerance 0.02, plus zero-tolerance hard gates. Nightly live run with N=3 for drift, no PR block. |

Fixed by the standards file, not up for choice: Python 3.11+, strict typing, Pydantic v2, ruff, pytest, JSON logs, idempotent Celery tasks, `docker compose up`, no mocked metrics, no `git push`.

## 7. Open questions for the owner

1. Generator and judge LLM: which provider and model? A provider key is needed for generation, and Tier B and judge cassettes need one run. Which key can we use?
2. Corpus: approve the 5 + 1 filings above? Any must-have company (for example a PE-style leveraged target)?
3. Hosted Portkey: stay OSS-only, or is a hosted key acceptable later?
4. Is the CPU latency budget (rerank under ~300 ms, query end-to-end target) acceptable? What is the target hardware?
5. Golden set authorship: the owner hand-verifies every question and gold quote? Or should workers draft from raw filings for owner review?
6. Eval floors in section 5 are guesses. Accept them as the initial floors, replaced after the first measured baseline?
7. XBRL `companyfacts` as a structured numeric lookup: in scope for v1, or text/table RAG only?
8. Hosting target (local only, or RDS/managed Postgres)? This decides whether extension-based BM25 is ever possible.

## 8. Unverified [K] claims needing a check

| Claim | Why it matters | How to check |
|---|---|---|
| pgvector `hnsw.iterative_scan` exists in 0.8+ | Filtered queries return full K | pgvector README/changelog; test with image used |
| ts_rank_cd has no IDF/length saturation | Basis for lexical pick | Postgres docs textsearch-controls |
| ParadeDB license, syntax stability; VectorChord/pg_textsearch maturity | BM25 fallback option | Docs and repos at pinned versions |
| Celery redelivery, Redis 1 h visibility timeout | Idempotency design | Celery/Redis docs |
| bge/MiniLM dims, max tokens, MTEB ranking | Model picks | HF model cards; own eval is the real decider |
| Reranker latency numbers | 300 ms budget | Benchmark on target CPU |
| Stages deprecated since MLflow 2.9; `mlflow.genai.*` needs 3.x | Registry plan | MLflow release notes, pin and test |
| Registry needs DB-backed store | Compose setup | MLflow docs |
| Portkey OSS vs hosted feature split, semantic cache paid, `/v1/embeddings` supported | Gateway mode | Portkey docs and pricing page |
| SEC rate-limit block duration (~10 min) | Throttle design | SEC "accessing EDGAR data" page |
| Item-level SEC/ASC citations (Reg S-K, ASC 280/470/450/842/460) | Question design | SEC form instructions; do not quote ASC numbers in user-facing text until checked |
| companyfacts API behavior | Optional numeric lookup | SEC API docs |
| edgartools Item split quality on the 6 filings | Ingestion reliability | Run it in M1, log empty or short Items |
| Weyco FY2024 accession period | YoY set | Re-read submissions JSON |

Also: note 04 refers to a "known MRR=11/18 example above" that is not in the note. Write the metric unit tests from scratch in M2.

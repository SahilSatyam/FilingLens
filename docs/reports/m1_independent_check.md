verdict: pass

# M1 independent check

Checker did not write the M1 code. Run 2026-12-25 on the no-Docker host: Postgres 16 + pgvector (pgserver wheel), Redis (source build), one Celery worker (`--concurrency=1`), cached real EDGAR filings in `data/raw`, real bge-small. Nothing was edited in `src/` or `tests/`. Nothing was pushed.

| # | Check | Result |
|---|---|---|
| 1 | ruff check, ruff format --check, mypy --strict, pytest | PASS (21 passed) |
| 2 | clean `ingest --all`: 6 indexed, chunks = embeddings = 2693, no NULL vec, tsv populated + GIN, HNSW present | PASS |
| 3 | rerun ingest: zero row change (fingerprint) | PASS (plain rerun only; see notes) |
| 4 | no chunk spans two Items; table chunks with NULL units | PASS; 415 of 1236 = 33.6% NULL |
| 5 | 5 random chunks vs raw filing at stored offsets | PASS with one explained difference (a `table_part`; see notes) |
| 6 | secret hygiene | PASS |
| 7 | compose / Dockerfile read | no blocking error found; NOT VERIFIED by running; risks below |

## Notes and findings

- Check 5. Offsets index into the parsed text (`parse_filing(raw html).text`), not into the HTML bytes. I re-parsed `data/raw/<acc>.html.gz` and confirmed its sha256 equals `filings.text_sha256` for each sampled filing. 4 of 5 samples match exactly. The 5th (chunk 24337, `table_part`) differs because `table_part` chunks get the table caption + header rows prepended (chunker.py line 333 `prefix`), so `text` is longer than the raw span (1132 vs 728 chars); the raw rows are in the chunk. Over all 2693 chunks: prose 1457/1457 and table 668/668 equal the raw slice exactly; all 568 `table_part` differ by that prepended header (285 of them are exact `endswith`; the rest also differ by blank-line normalisation). I checked this on a sample, not by a full row-level proof for all 568.
- Check 3. I ran the plain second `ingest --all` (0 s, every filing skipped as already indexed). I did NOT rerun `--force` (the stronger test the M1 report cites); NOT VERIFIED by me. I did not compare vector values before and after.
- Check 2. `embeddings.vec` is `NOT NULL` and `vector(384)` in the schema; the query confirms 0 NULL and all 2693 have 384 dims. Fresh ingest took 306 s here (M1 report says 151 s); still inside the 15 min target.
- Fresh-run fingerprint: `chunk_hash_md5=0cd1bf3f...` equals the M1 report's value. `filings_rowstate_md5` and `chunk_rows_md5` differ from the M1 report as expected (timestamps, serial ids after TRUNCATE).
- Not checked: dead_letters content beyond count=0; retrieval quality (M2); Portkey; kill-mid-embed test (relied on M1 report and pytest only).
- Warnings seen in the parser during my run: "Item 11 short (51 chars)", "Item 14 short (67 chars)" (JPM/XOM style incorporate-by-reference Items), no filing went to needs_review.

## Check 7: Docker files (read only, NOT VERIFIED by running)

Looks right on read: 6 services; healthchecks; `depends_on` with `service_healthy`; `${POSTGRES_PASSWORD:?}` guards; init SQL creates the `mlflow` DB; the api module has `/healthz`. Risks for the Docker machine:

1. Dockerfile `pip install --extra-index-url https://download.pytorch.org/whl/cpu .` with `torch==2.16.0` pinned. pip treats both indexes as equal and may pick the PyPI CUDA wheel (multi-GB nvidia deps). Check the image size. Safer: install torch from `--index-url .../cpu` first.
2. Versions differ from what was tested: compose uses pgvector 0.8.0 and Redis 7.4; tested was pgvector 0.6.2 and Redis 7.2.5. HNSW build and `hnsw.iterative_scan` are untested on 0.8.0.
3. Worker runs `--concurrency=2` in compose; tested at 1. Each process loads bge-small; watch memory.
4. Worker healthcheck `celery inspect ping -d celery@$$HOSTNAME` may be slow or flaky; `start_period` is 90 s. The worker runs `alembic upgrade head` on start; the `api` waits only for `worker: service_started`, so it can start before the schema exists.
5. Portkey healthcheck uses `wget`; the image may not have it (the M1 doc already flags this). Image tag `portkeyai/gateway:1.15.2` was not pulled.
6. `HF_HUB_OFFLINE=1` relies on the build-time `snapshot_download` landing in `HF_HOME=/opt/hf`; the model revision is not pinned in the Dockerfile (DB stores the revision hash `5c38ec7c...`; a different revision gives a different model_id and a second HNSW index).
7. The container runs as root; `postgres` and `redis` publish ports 5432/6379 to the host.
8. `mlflow==3.19.0` and `psycopg2-binary` versions were not checked against PyPI.

# Raw commands and output

## Check 1
```
$ ruff check .
All checks passed!
exit=0
$ ruff format --check .
29 files already formatted
exit=0
$ mypy --strict (files=src/filinglens)
Success: no issues found in 19 source files
exit=0
$ pytest -q
.....................                                                    [100%]
21 passed in 10.90s
```

## Check 2 (clean state)
```
$ scripts/local_stack.sh reset-db
OK
$ scripts/m1_checks.sh fingerprint (empty)
filings=0 sections=0 chunks=0 embeddings=0 dead_letters=0



$ scripts/local_stack.sh worker-start
$ scripts/local_stack.sh ingest-timed
{"ts": "2026-12-25T13:24:19", "level": "INFO", "logger": "__main__", "msg": "ingest finished", "seconds": 305.8}
ingest_seconds=306
$ m1_checks.sh status
 ticker | fiscal_year |      accession       | status  | review_reason 
--------+-------------+----------------------+---------+---------------
 AAPL   |        2026 | 0000320193-26-000026 | indexed | 
 JNJ    |        2025 | 0000200406-26-000016 | indexed | 
 JPM    |        2025 | 0001628280-26-008131 | indexed | 
 WEYS   |        2024 | 0001558370-25-002984 | indexed | 
 WEYS   |        2025 | 0001104659-26-027690 | indexed | 
 XOM    |        2025 | 0000034088-26-000045 | indexed | 
(6 rows)

$ m1_checks.sh fingerprint
filings=6 sections=136 chunks=2693 embeddings=2693 dead_letters=0
chunk_hash_md5=0cd1bf3f4884c87d8eb16f4e4d8c0bd8
filings_rowstate_md5=da826f2dca17996edc9ec4ac4eac143e
chunk_rows_md5=37dde1e483e2ffffeb9a2c4833187590
$ chunks table columns
                                                     Table "public.chunks"
     Column      |   Type   | Collation | Nullable |                                  Default                                   
-----------------+----------+-----------+----------+----------------------------------------------------------------------------
 chunk_id        | bigint   |           | not null | nextval('chunks_chunk_id_seq'::regclass)
 chunk_hash      | text     |           | not null | 
 filing_id       | bigint   |           | not null | 
 section_id      | bigint   |           | not null | 
 ordinal         | integer  |           | not null | 
 kind            | text     |           | not null | 
 heading_path    | text[]   |           | not null | 
 text            | text     |           | not null | 
 embed_text      | text     |           | not null | 
 start_char      | integer  |           | not null | 
 end_char        | integer  |           | not null | 
 units           | text     |           |          | 
 is_toc          | boolean  |           | not null | false
 chunker_version | text     |           | not null | 
 tsv             | tsvector |           |          | generated always as (to_tsvector('english'::regconfig, embed_text)) stored
Indexes:
    "chunks_pkey" PRIMARY KEY, btree (chunk_id)
    "chunks_chunk_hash_key" UNIQUE CONSTRAINT, btree (chunk_hash)
    "chunks_filing_ix" btree (filing_id, section_id)
    "chunks_tsv_gin" gin (tsv)
Check constraints:
    "chunks_kind_check" CHECK (kind = ANY (ARRAY['prose'::text, 'table'::text, 'table_part'::text]))
Foreign-key constraints:
    "chunks_filing_id_fkey" FOREIGN KEY (filing_id) REFERENCES filings(filing_id) ON DELETE CASCADE
    "chunks_section_id_fkey" FOREIGN KEY (section_id) REFERENCES sections(section_id) ON DELETE CASCADE
Referenced by:
    TABLE "embeddings" CONSTRAINT "embeddings_chunk_id_fkey" FOREIGN KEY (chunk_id) REFERENCES chunks(chunk_id) ON DELETE CASCADE

$ embeddings columns
                Table "public.embeddings"
  Column  |    Type     | Collation | Nullable | Default 
----------+-------------+-----------+----------+---------
 chunk_id | bigint      |           | not null | 
 model_id | text        |           | not null | 
 vec      | vector(384) |           | not null | 
Indexes:
    "embeddings_pkey" PRIMARY KEY, btree (chunk_id, model_id)
    "emb_hnsw_baai_bge_small_en_v1_5_5c38ec7c405ec4b44b94cc5a9bb" hnsw (vec vector_cosine_ops) WITH (m='16', ef_construction='64') WHERE model_id = 'BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a'::text
Foreign-key constraints:
    "embeddings_chunk_id_fkey" FOREIGN KEY (chunk_id) REFERENCES chunks(chunk_id) ON DELETE CASCADE

$ indexes
 tablename  |                          indexname                          |                                                                                                                            indexdef                                                                                                                             
------------+-------------------------------------------------------------+-----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------
 chunks     | chunks_pkey                                                 | CREATE UNIQUE INDEX chunks_pkey ON public.chunks USING btree (chunk_id)
 chunks     | chunks_chunk_hash_key                                       | CREATE UNIQUE INDEX chunks_chunk_hash_key ON public.chunks USING btree (chunk_hash)
 chunks     | chunks_tsv_gin                                              | CREATE INDEX chunks_tsv_gin ON public.chunks USING gin (tsv)
 chunks     | chunks_filing_ix                                            | CREATE INDEX chunks_filing_ix ON public.chunks USING btree (filing_id, section_id)
 embeddings | embeddings_pkey                                             | CREATE UNIQUE INDEX embeddings_pkey ON public.embeddings USING btree (chunk_id, model_id)
 embeddings | emb_hnsw_baai_bge_small_en_v1_5_5c38ec7c405ec4b44b94cc5a9bb | CREATE INDEX emb_hnsw_baai_bge_small_en_v1_5_5c38ec7c405ec4b44b94cc5a9bb ON public.embeddings USING hnsw (vec vector_cosine_ops) WITH (m='16', ef_construction='64') WHERE (model_id = 'BAAI/bge-small-en-v1.5@5c38ec7c405ec4b44b94cc5a9bb96e735b38267a'::text)
(6 rows)

$ SQL null/tsv checks
 chunks | embs | chunks_without_emb | null_vec | null_tsv | empty_tsv | models 
--------+------+--------------------+----------+----------+-----------+--------
   2693 | 2693 |                  0 |        0 |        0 |         0 |      1
(1 row)

 count 
-------
   268
(1 row)

 dims384 | count 
---------+-------
    2693 |  2693
(1 row)

$ EXPLAIN tsv uses GIN (seqscan off)
SET
                                   QUERY PLAN                                   
--------------------------------------------------------------------------------
 Bitmap Heap Scan on chunks  (cost=14.23..453.50 rows=268 width=4)
   Recheck Cond: (tsv @@ '''revenu'''::tsquery)
   ->  Bitmap Index Scan on chunks_tsv_gin  (cost=0.00..14.16 rows=268 width=0)
         Index Cond: (tsv @@ '''revenu'''::tsquery)
(4 rows)

$ filings columns
                                             Table "public.filings"
     Column      |           Type           | Collation | Nullable |                  Default                   
-----------------+--------------------------+-----------+----------+--------------------------------------------
 filing_id       | bigint                   |           | not null | nextval('filings_filing_id_seq'::regclass)
 accession       | text                     |           | not null | 
 cik             | text                     |           | not null | 
 ticker          | text                     |           | not null | 
 company         | text                     |           | not null | 
 fiscal_year     | integer                  |           | not null | 
 period_end      | date                     |           | not null | 
 raw_path        | text                     |           | not null | 
 text_sha256     | text                     |           |          | 
 status          | text                     |           | not null | 'pending'::text
 status_reason   | text                     |           |          | 
 review_reason   | text                     |           |          | 
 chunker_version | text                     |           |          | 
 updated_at      | timestamp with time zone |           | not null | now()
Indexes:
    "filings_pkey" PRIMARY KEY, btree (filing_id)
    "filings_accession_key" UNIQUE CONSTRAINT, btree (accession)
Check constraints:
    "filings_status_check" CHECK (status = ANY (ARRAY['pending'::text, 'downloaded'::text, 'chunked'::text, 'embedded'::text, 'indexed'::text, 'failed'::text, 'needs_review'::text]))
Referenced by:
    TABLE "chunks" CONSTRAINT "chunks_filing_id_fkey" FOREIGN KEY (filing_id) REFERENCES filings(filing_id) ON DELETE CASCADE
    TABLE "dead_letters" CONSTRAINT "dead_letters_filing_id_fkey" FOREIGN KEY (filing_id) REFERENCES filings(filing_id)
    TABLE "sections" CONSTRAINT "sections_filing_id_fkey" FOREIGN KEY (filing_id) REFERENCES filings(filing_id) ON DELETE CASCADE

                                  Table "public.sections"
   Column   |  Type   | Collation | Nullable |                   Default                    
------------+---------+-----------+----------+----------------------------------------------
 section_id | bigint  |           | not null | nextval('sections_section_id_seq'::regclass)
 filing_id  | bigint  |           | not null | 
 item       | text    |           | not null | 
 title      | text    |           |          | 
 start_char | integer |           | not null | 
 end_char   | integer |           | not null | 
Indexes:
    "sections_pkey" PRIMARY KEY, btree (section_id)
    "sections_filing_id_item_key" UNIQUE CONSTRAINT, btree (filing_id, item)
Foreign-key constraints:
    "sections_filing_id_fkey" FOREIGN KEY (filing_id) REFERENCES filings(filing_id) ON DELETE CASCADE
Referenced by:
    TABLE "chunks" CONSTRAINT "chunks_section_id_fkey" FOREIGN KEY (section_id) REFERENCES sections(section_id) ON DELETE CASCADE

```

## Check 3
```
$ scripts/local_stack.sh ingest-timed  # second run
{"ts": "2026-12-25T13:24:56", "level": "INFO", "logger": "__main__", "msg": "ingest finished", "seconds": 0.0}
ingest_seconds=0
$ m1_checks.sh fingerprint
filings=6 sections=136 chunks=2693 embeddings=2693 dead_letters=0
chunk_hash_md5=0cd1bf3f4884c87d8eb16f4e4d8c0bd8
filings_rowstate_md5=da826f2dca17996edc9ec4ac4eac143e
chunk_rows_md5=37dde1e483e2ffffeb9a2c4833187590
$ diff fp1 fp2
IDENTICAL
```

## Checks 4 and 5
```
$ python /tmp/chk/offsets.py
Item 11 short (51 chars) without a none/not-applicable
Item 14 short (67 chars) without a none/not-applicable
chunk_id=24896 JPM FY2025 0001628280-26-008131 kind=table [504018:504087] len=69 sha_matches_db=True slice_equals_chunk_text=True
   text[:90]= 'Management’s discussion and analysis\n\n| OPERATIONAL RISK MANAGEMENT |'
chunk_id=23656 JNJ FY2025 0000200406-26-000016 kind=prose [151214:151540] len=326 sha_matches_db=True slice_equals_chunk_text=True
   text[:90]= 'Johnson & Johnson and certain of its subsidiaries are involved in various lawsuits and cla'
chunk_id=24337 XOM FY2025 0000034088-26-000045 kind=table_part [378616:379344] len=728 sha_matches_db=True slice_equals_chunk_text=False
   text[:90]= 'Table: Crude Oil, Natural Gas Liquids, Bitumen and Synthetic Oil Proved Reserves (continue'
chunk_id=23985 XOM FY2025 0000034088-26-000045 kind=prose [51347:52477] len=1130 sha_matches_db=True slice_equals_chunk_text=True
   text[:90]= 'Additions to ExxonMobil’s proved reserves in 2025 were based on estimates generated throug'
chunk_id=24543 JPM FY2025 0001628280-26-008131 kind=table [163383:163764] len=381 sha_matches_db=True slice_equals_chunk_text=True
   text[:90]= '| December 31, (in dollars) | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 |\n| --- |\n| JPMorgan'

$ m1_checks.sh spans
 chunks_outside_their_item 
---------------------------
                         0
(1 row)

 chunks_whose_section_filing_differs 
-------------------------------------
                                   0
(1 row)

$ m1_checks.sh units
 table_chunks_with_units | table_chunks_units_null | table_chunks 
-------------------------+-------------------------+--------------
                     821 |                     415 |         1236
(1 row)

 ticker | fiscal_year | units_null | table_chunks 
--------+-------------+------------+--------------
 AAPL   |        2026 |         40 |           68
 JNJ    |        2025 |         75 |          172
 JPM    |        2025 |        108 |          590
 WEYS   |        2024 |         26 |           28
 WEYS   |        2025 |         65 |          110
 XOM    |        2025 |        101 |          268
(6 rows)


len(text)= 1132 span= 728
--- CHUNK TEXT
Table: Crude Oil, Natural Gas Liquids, Bitumen and Synthetic Oil Proved Reserves (continued)
| (millions of barrels) | Crude Oil United States | Crude Oil Canada/ Other Americas | Crude Oil Europe | Crude Oil Africa | Crude Oil Asia | Crude Oil Australia/ Oceania | Crude Oil Total | Natural Gas Liquids Worldwide | Bitumen Canada/ Other Americas | Synthetic Oil Canada/ Other Americas | Total |
| --- |
| Proportional interest in proved reserves of equity companies |
| January 1, 2025 | 6 | — | 2 | 7 | 724 | — | 739 | 314 | — | — | 1,053 |
| Revisions | — | — | 3 | — | (2) | — | 1 | 7 | — | — | 8 |
| Improved recovery | — | — | — | — | — | — | — | — | — | — | — |
| Purchases | — | — | — | — | —
--- RAW SLICE
| Proportional interest in proved reserves of equity companies |
| January 1, 2025 | 6 | — | 2 | 7 | 724 | — | 739 | 314 | — | — | 1,053 |
| Revisions | — | — | 3 | — | (2) | — | 1 | 7 | — | — | 8 |
| Improved recovery | — | — | — | — | — | — | — | — | — | — | — |
| Purchases | — | — | — | — | — | — | — | — | — | — | — |
| Sales | — | — | — | — | — | — | — | — | — | — | — |
| Extensions/discoveries | — | — | — | — | — | — | — | — | — | — | — |
| Production | (1) | — | — | — | (97) | — | (98) | (23) | — | — | (121) |
| December 31, 2025 | 5 | — | 5 | 7 | 625 | — | 642 | 298 | — | — | 940 |
| Total liquids proved reserves at December 31, 2025 | 3,115 | 1,195 | 8 | 224 | 3,585 | 60 | 8,187 | 2,

total {'prose': 1457, 'table_part': 568, 'table': 668}
mismatch {'table_part': 568}
$ all.py (with endswith check)
total {'prose': 1457, 'table_part': 568, 'table': 668}
mismatch {'table_part': 568, 'mismatch_but_text_ends_with_raw_slice': 285}
23378 '| Open market and privately negotiated purchases | 21,065 | $329.22 | 21,065 |\n| Total | 81,767 | $114,004 |\n\n(1) On May 1, 2025, the Company announced a program to repurchase up to $100 billion of the Company’s common stock. As of September 26, 2026, remaining availability under the May 2025 progra' 
----
 '| Periods June 28, 2026 to August 1, 2026: | Total Number of Shares Purchased | Average Price Paid Per Share | Total Number of Shares Purchased as Part of Publicly Announced Plans or Programs | Approximate Dollar Value of Shares That May Yet Be Purchased Under the Plans or Programs (1) |\n| --- |\n| Open market and privately negotiated purchases | 21,065 | $329.22 | 21,065 |\n| Total | 81,767 | $114,004 |\n(1) On May 1, 2025, the Company announced a program to repurchase up to $100 billion of the Co'
```

## Check 6
```
$ git ls-files .env  (expect empty)
$ git check-ignore -v .env
.gitignore:5:.env	.env
$ git log -p --all | grep -c <actual key>
0
$ git grep -c <actual key> (tracked files)
exit=1
$ git log -p --all | grep -nE "sk-[A-Za-z0-9]{8,}"
exit=1
$ git grep -nE "sk-[A-Za-z0-9]{8,}"
exit=1
$ git grep -niE "(api_key|password|secret)\s*[=:]\s*[\"'][^\"']{6,}" -- . ":!docs/research"
scripts/portkey_smoke.sh:6:KEY=$(grep -E '^DEEPSEEK_API_KEY=' .env | head -1 | cut -d= -f2- | tr -d '"')
exit=0
$ git status --short
```

Check scripts used: /tmp/chk/offsets.py (random 5, seed 20261225), mm.py, all.py, all3.py (not committed).

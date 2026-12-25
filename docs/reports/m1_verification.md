# M1 verification

Run on 2026-12-25 on a host with no Docker: Postgres 16.2 + pgvector 0.6.2 (`pgserver` wheel), Redis 7.2.5 (source build), one Celery worker (`--concurrency=1`, embedding batch 8), real EDGAR filings (cached on disk), real bge-small (`BAAI/bge-small-en-v1.5`), no mocks. Helper scripts: `scripts/local_stack.sh`, `scripts/m1_checks.sh`, `scripts/m1_check4_kill.sh`. Raw logs came from `.local/final.log` (not committed).

| # | Check | Result |
|---|---|---|
| 1 | `docker compose up`, 6 services healthy | **NOT VERIFIED** (no Docker) |
| 2 | `ingest --all`, every filing `indexed`/`needs_review` | PASS |
| 3 | second `ingest --all` changes zero rows | PASS |
| 4 | kill worker mid-embed, restart, rerun, equals clean run | PARTIAL: `kill -9` of the Celery worker PASS; the `docker kill` half **NOT VERIFIED** |
| 5 | no chunk spans two Items; table chunks have units or are flagged | PASS (415 of 1,236 table chunks have `units IS NULL`, listed below) |
| 6 | Item-length report committed | PASS (`docs/reports/m1_items.md`) |
| 7 | ingest time recorded | PASS: 151 s; R17 target (15 min) met, owner to confirm |
| 8 | ruff, mypy --strict, pytest | PASS |
| T1.10 | Portkey gateway with DeepSeek | PASS via npm package; Docker image **NOT VERIFIED** |

Docker steps for the owner: `docs/reports/docker_followup.md`.

## Check 1: NOT VERIFIED

Command that was not run: `docker compose up -d --build`. `docker-compose.yml`, `Dockerfile`, `docker/mlflow.Dockerfile` and `docker/initdb/01-mlflow.sql` were written but never executed; `yaml.safe_load` parses the compose file and lists the 6 services (`postgres, redis, worker, api, mlflow, portkey`). The API (`/healthz`) was not started either.

## Check 2: PASS

```
$ scripts/local_stack.sh reset-db && scripts/local_stack.sh worker-start
$ scripts/local_stack.sh ingest-timed        # = python -m filinglens.cli ingest --all
ingest_seconds=151
$ scripts/m1_checks.sh status
 ticker | fiscal_year |      accession      | status  | review_reason
 AAPL   |        2026 | 0000320193-26-000026 | indexed |
 JNJ    |        2025 | 0000200406-26-000016 | indexed |
 JPM    |        2025 | 0001628280-26-008131 | indexed |
 WEYS   |        2024 | 0001558370-25-002984 | indexed |
 WEYS   |        2025 | 0001104659-26-027690 | indexed |
 XOM    |        2025 | 0000034088-26-000045 | indexed |
```

No filing needed review; `dead_letters=0`. Item warnings (short Items) are in the worker log and in `m1_items.md`.

## Check 3: PASS

```
$ scripts/m1_checks.sh fingerprint            # after the clean run
filings=6 sections=136 chunks=2693 embeddings=2693 dead_letters=0
chunk_hash_md5=0cd1bf3f4884c87d8eb16f4e4d8c0bd8
filings_rowstate_md5=738c45ba0fca1e55b44f0b8ef051e065     # accession, status, text hash, version, updated_at
chunk_rows_md5=52886b7993f014543dc754483a8479f6           # chunk_id, hash, offsets
$ scripts/local_stack.sh ingest-timed         # second ingest --all
$ scripts/m1_checks.sh fingerprint | diff .local/fp_clean.txt -   -> IDENTICAL
$ python -m filinglens.cli ingest --all --force --eager     # re-parse, re-chunk, re-embed pass
$ scripts/m1_checks.sh fingerprint | diff ...                    -> IDENTICAL (updated_at unchanged too)
```

The second plain run is skipped per filing (already `indexed`, same `chunker_version`, chunks = vectors). The forced run executes every stage and every write is an upsert, so it is the stronger test. The fixture-filing pytest `test_ingest_twice_changes_nothing` repeats this on a fresh database.

## Check 4: PARTIAL

`docker kill` half: **NOT VERIFIED**. Equivalent run (`scripts/m1_check4_kill.sh`): reset DB, start worker, `ingest --all --no-wait`, `kill -9` the Celery worker when `embeddings` reached 640.

```
KILLED worker with embeddings=640 (partial, total is 2693)
after kill, still embeddings=640
ingest_seconds=71                                  # restart worker, rerun ingest --all
filings=6 sections=136 chunks=2693 embeddings=2693 dead_letters=0
chunk_hash_md5=0cd1bf3f4884c87d8eb16f4e4d8c0bd8    # equals the clean run
EQUAL counts + chunk_hash_md5 (killed vs clean)
```

`filings_rowstate_md5` and `chunk_rows_md5` differ from the clean run by design (timestamps, serial `chunk_id`s after `TRUNCATE`); counts and `chunk_hash` values are equal. Vector values are not compared bit for bit: batch grouping can change the last decimals. pytest `test_crash_mid_embed_then_rerun_equals_clean_run` compares vectors rounded to 4 decimals.

## Check 5: PASS, with a units report

```
$ scripts/m1_checks.sh spans
 chunks_outside_their_item = 0
 chunks_whose_section_filing_differs = 0
$ scripts/m1_checks.sh units
 table_chunks_with_units | table_chunks_units_null | table_chunks
                     821 |                     415 |         1236
 ticker | fiscal_year | units_null | table_chunks
 AAPL   |        2026 |         40 |           68
 JNJ    |        2025 |         75 |          172
 JPM    |        2025 |        108 |          590
 WEYS   |        2024 |         26 |           28
 WEYS   |        2025 |         65 |          110
 XOM    |        2025 |        101 |          268
```

`units IS NULL` is the flag. Not every table has units (counts, ratios, text tables), and the detector only reads the caption, header and first three rows. A sample of 8 NULL-unit chunks earlier in the run showed page-footer tables from JPM (now dropped by the parser, which is why JPM went from 865 to 590 table chunks) and unit-less tables. I did not hand-review the remaining 415.

## Check 6: PASS

`docs/reports/m1_items.md`, generated from the database by `scripts/make_items_report.py`.

## Check 7: PASS (owner confirms R17)

`ingest_seconds=151` for all 6 filings, download excluded (disk cache warm), one worker process, batch 8, on a loaded laptop. Includes edgartools parse, chunking, embedding of 2,693 chunks and the HNSW build. R17 target: 15 minutes or less.

## Check 8: PASS

```
$ pytest -q                    -> 21 passed
$ ruff check .                 -> All checks passed!
$ ruff format --check .        -> 29 files already formatted
$ mypy                         -> Success: no issues found in 19 source files   (strict = true, src/filinglens)
```

Secret scan: `git grep -nE 'sk-[A-Za-z0-9]{20,}'` finds nothing; `.env` is not tracked.

## T1.10: PASS via npm package, Docker image NOT VERIFIED

`npx -y @portkey-ai/gateway` on `:8787`, then `scripts/portkey_smoke.sh`:

```
HTTP 200 {"model":"deepseek-flash","provider":"deepseek","choices":[{"message":{"content":"pong"}}], ...}
```

Header names that worked and the config findings are in `docs/runbook.md` section 7. The design's `targets` config is rejected (HTTP 400); top-level `retry` and `request_timeout` work. The Docker image `portkeyai/gateway:1.15.2` was not run.

## Deviations from the spec and design

- `filings` gained `status_reason` and `review_reason`; `chunks` gained `chunker_version` (needed for R11 and prune). Table `chunks.units` is NULL when no phrase is found.
- The Weyco ticker is `WEYS` (the runbook said `WEYC`; fixed).
- Dependencies trimmed to what M1 uses; mlflow, langchain, langgraph, rank-bm25 and portkey-ai were removed from `pyproject.toml` and come back with the milestones that use them.
- Chunk dedup: identical text twice in one Item keeps the first chunk (the hash formula in R12 cannot tell them apart).
- Local pgvector is 0.6.2, compose pins 0.8.0. `hnsw.iterative_scan` is untested (M2).
- 21 chunks (0.8%) exceed 512 tokens with their breadcrumb and are truncated by the embedder (see `m1_items.md`).

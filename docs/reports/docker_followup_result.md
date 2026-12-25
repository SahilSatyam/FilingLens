# Docker follow-up result (2026-12-25)

Host: Windows 11, Docker Desktop 29.9.2, Compose v2.

| Check | Result |
|---|---|
| 1. All 6 services healthy | Pass, after one fix (below) |
| 2. Worker killed mid-embed, rerun equals clean run | Pass |
| 3. Portkey image 1.15.2 with DeepSeek (200, 200, 408) | Pass from inside the compose network |

## Fix
`mlflow` exited: `No module named 'psycopg'`. SQLAlchemy 2.1 maps `postgresql://` to psycopg v3. `docker/mlflow.Dockerfile` now installs `psycopg[binary]==3.3.11` instead of `psycopg2-binary`.

## Check 2 numbers
Query: filings, sections, chunks, embeddings, md5 of sorted chunk_hash, statuses.

- After kill (embeddings were 1001 at kill time), then rerun: `6|136|2693|2693|0cd1bf3f4884c87d8eb16f4e4d8c0bd8|indexed`
- Clean run after `down -v`: `6|136|2693|2693|0cd1bf3f4884c87d8eb16f4e4d8c0bd8|indexed`

Identical. Resumed run took 342.7 s; clean run took 468.2 s (CPU, includes download).

## Check 3 detail
Run from the `api` container to `http://portkey:8787`: 200 `deepseek` `pong`; 200 with retry config; 408 `timeout_error` with `request_timeout: 1`.
From the Windows host, `curl.exe` to `localhost:8787` POST got "connection reset" (GET works). Host-side POST through Docker Desktop port forward is not used by the stack; the API talks over the compose network.

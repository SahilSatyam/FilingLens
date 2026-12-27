# FilingLens runbook

Every local command here was run once during M4 (2026-12-25) on a Windows 11 laptop with Docker Desktop, PowerShell, Python 3.12. The GitHub workflows were not run (section 10). Commands that were planned but never built are listed in section 9, so nobody tries them. Run Python commands from the repo root with `.venv` active (`uv venv .venv --python 3.12`, then the install line in section 1).

## 1. Setup from a clean clone

1. Clone, then create `.env` (git-ignored). Variables, no values committed in `.env.example`:
   ```
   SEC_USER_AGENT=FilingLens research you@example.com
   POSTGRES_PASSWORD=<letters and digits only>
   DEEPSEEK_API_KEY=<your key>
   LOG_LEVEL=INFO
   ```
2. `mkdir data/raw` (PowerShell: `New-Item -ItemType Directory data/raw`).
3. `docker compose up -d --build`. First build takes about 10 minutes (CPU torch, two models baked in).
4. `docker compose ps` must show six services `healthy`: postgres, redis, worker, api, mlflow, portkey.
5. Local Python env: `uv venv .venv --python 3.12`, then
   `uv pip install --python .venv\Scripts\python.exe --index-strategy unsafe-best-match --extra-index-url https://download.pytorch.org/whl/cpu -e ".[dev]"`.
6. Ingest the 6 filings (about 8 minutes on CPU): `docker compose exec worker python -m filinglens.cli ingest --all`. Expect 6 filings, 136 sections, 2693 chunks, and chunk-hash md5 `0cd1bf3f4884c87d8eb16f4e4d8c0bd8`:
   `docker compose exec -T postgres psql -U filinglens -d filinglens -Atc "select count(*), md5(string_agg(chunk_hash,'' order by chunk_hash)) from chunks"`.
7. Tests: set `DATABASE_URL` and `TEST_DATABASE_ADMIN_URL` (user `filinglens`, port 5432, databases `filinglens` and `postgres`), then `python -m pytest -q`.

### Host ports
Compose publishes every port on `127.0.0.1` only. Use `127.0.0.1` or `localhost` from the host. (Before that change, `127.0.0.1:5432` sometimes timed out while `wslrelay.exe` also listened on it.) If another published port stops answering, `docker compose restart <service>` fixed it. Inside the compose network there is no problem. Python clients worked when `curl.exe` did not.

## 2. Ask a question
```
$q = @{question="How did consolidated net sales change between fiscal 2024 and fiscal 2025?"; tickers=@("WEYS")} | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://localhost:8000/v1/diligence/query -ContentType application/json -Body $q
```
Health: `http://localhost:8000/healthz`. Readiness: `http://localhost:8000/readyz` returns 200 with Postgres, Redis, Portkey, pipeline and the retriever line, or 503 naming the failing part. Stop Portkey (`docker compose stop portkey`) and it returns 503; `docker compose start portkey` and it returns 200 again (checked).

The retriever line is `ok vN` (config loaded by registry alias), `degraded vN (cached)` (MLflow unreachable, last good copy), or `file-default` (no alias set; uses `eval/retrieval_config.json`). Only the last two keep serving; neither fails readiness.

Answer statuses: `answered` (every claim has a verified verbatim citation), `not_disclosed` (no figures), `refused` (bad JSON twice, provider failure, or no claim survived the verifier; see `reason`).

## 3. Worker triage
Status table: `docker compose exec -T postgres psql -U filinglens -d filinglens -c "SELECT ticker, fiscal_year, status, status_reason FROM filings ORDER BY 1,2"`.

| Symptom | Check | Fix |
|---|---|---|
| Filing stuck `pending` | `docker compose logs worker --tail 100`; `docker compose exec redis redis-cli ping` | `docker compose restart worker`; `docker compose exec worker python -m filinglens.cli ingest --accession <acc>` (safe to repeat) |
| `failed` | `SELECT * FROM dead_letters ORDER BY id DESC LIMIT 5` | fix the cause, then `ingest --accession <acc> --force` |
| `needs_review` | `docker compose exec worker python -m filinglens.cli report items` | read the warning, inspect the raw HTML in `data/raw` |
| EDGAR 403 | `SEC_USER_AGENT` empty or malformed | set it in `.env`, `docker compose up -d` |
| Killed worker mid-embed | none | rerun `ingest --all`; counts and hashes end equal to a clean run (checked 2026-12-25) |

## 4. Evaluation
Tier A (offline replay; what CI runs) needs the frozen fixture in an empty, migrated database:
```
docker compose exec -T postgres psql -U filinglens -d postgres -c "CREATE DATABASE fl_fixture"
$env:DATABASE_URL = "postgresql://filinglens:<pw>@127.0.0.2:5432/fl_fixture"
alembic upgrade head
python -m filinglens.eval fixture-load
$env:HF_HUB_OFFLINE = "1"; $env:MLFLOW_TRACKING_URI = "http://localhost:5000"
python -m filinglens.eval run --tier A --name my-run
```
It prints the metrics, the hard-gate counts and the gate result. Exit codes: 0 pass, 1 metric regression or floor failure, 2 hard-gate failure (including a cassette miss or a failed verifier canary), 3 unusable baseline. Six verifier canaries (unknown chunk ID, edited quote, wrong ticker, wrong year, figure not in the quote, and one valid claim) run on every Tier A run, so a weakened verifier fails the gate. A Tier A run takes about 4 to 5 minutes on CPU (retrieval and rerank dominate). Network use is blocked at the Python socket level; Postgres and MLflow on loopback are allowed.

Tier B (live DeepSeek, 3 repeats, mean and spread, then compared with the baseline for drift):
`$env:PORTKEY_URL = "http://127.0.0.1:8787"; python -m filinglens.eval run --tier B --repeats 3 --name nightly`.

Retrieval-only eval and dev tuning: `python -m filinglens.eval.retrieval_eval run --split dev` and `... tune`. The test split needs `--frozen` and refuses a second run without `--force`. Do not tune on test.

Other checks:
- HNSW vs exact (no LLM, CI runs it after Tier A): `python -m filinglens.eval hnsw-check --k 10 --floor 0.95`. Exit 1 when mean recall@k is below the floor or the index is not used.
- Held-out set (live LLM, once per dataset hash): `python -m filinglens.eval.heldout run --include-draft`. Needs the MSFT and NVDA FY2026 filings, added with `POST /v1/filings/refresh`. Rebuild the drafts with `python scripts/heldout_build.py`.
- Judge hard negatives (live judge, no cassettes): `python scripts/judge_hard_negatives.py build` then `... score`. Reports the false-supported rate to MLflow (`filinglens-judge`).
- Relevance floor (R33): `RELEVANCE_FLOOR` (default 0.0, the best MiniLM rerank logit). Below it the answer is `not_disclosed`, reason `below_relevance_floor`, with no LLM call.
- Every eval run logs its LLM calls to MLflow as `llm_calls.json` and `llm.*` metrics (R36).

### Re-record cassettes (when a prompt, chunker, retriever or fixture changes)
Tier A fails with `cassette_miss` after such a change; that is intended. To refresh: start Portkey, set the key in `.env`, then
`python -m filinglens.eval run --tier A --record --no-gate --name rerecord`, review `git diff eval/cassettes` (no keys; responses only), run Tier A again without `--record`, then open a PR that updates `metrics.baseline.json` with the new run ID (section 6).

### Fixture
Rebuild after a re-ingest: `python -m filinglens.eval fixture-export` against the corpus database. It keeps chunk, section and filing IDs because cassette keys contain chunk IDs.

## 5. Registry: promote and roll back
All commands: `python -m filinglens.llmops.registry_cli <command>` with `MLFLOW_TRACKING_URI` and `DATABASE_URL` set.

1. `register [--config path]` creates a new `filinglens-retriever` version (config artifact: embedder, reranker, chunker version, RRF and search parameters, top-k, prompt versions).
2. Run Tier A for that config (`run --tier A --config path --out eval/out/x.json`), then `tag-eval --version N --metrics eval/out/x.json` sets `eval_status=passed|failed` from the gate. It refuses a metrics file from a run of another config.
3. `promote --version N --alias staging` refuses unless `eval_status=passed` and the evaluated dataset hash equals the current one.
4. `smoke --version N` retrieves for 3 fixed queries with that config (full top-k), requires dev hit@10 >= 0.60, and sets `smoke_status`.
5. `promote --version N --alias production` refuses unless N is in staging and smoke passed. It records the replaced version in tag `prev_production`.
6. Rollback: `rollback` moves `production` back to the replaced version, and the prompt aliases back to that version's prompts. No data change. The API picks the alias up within 60 s (refresh runs in the background, so requests never wait for MLflow). `show` lists aliases and tags.

Checked on 2026-12-25: version 2 (broken weights) was tagged `failed` and `staging` was refused; versions 1 and 3 passed; `production` went 1, then 3, then rolled back to 1.

## 6. Baseline rule
`metrics.baseline.json` changes only in a PR whose description contains the run ID written in the file (`python scripts/check_baseline_change.py --base origin/main` with `PR_BODY` set; CI runs it). Create a new baseline from a Tier A run: `python -m filinglens.eval baseline --metrics eval/out/metrics.json --note "..."`. Floors are baseline minus 0.10, plus the owner's test floors (Recall@10 0.60, MRR 0.53).

## 7. Secrets and cost
- Scan: `python scripts/secret_scan.py` (all tracked files) runs in CI and as a pre-commit hook (`.pre-commit-config.yaml`). It prints locations, never the match.
- The key lives only in `.env`. After pasting a key anywhere else, rotate it.
- Spend (upper bound, owner's price table of 2026-12-25 at Peak rates, `config/prices.json`): `SELECT purpose, count(*), sum(cost_usd) FROM llm_calls GROUP BY purpose`. Fill old rows: `python scripts/backfill_costs.py`.

## 8. Portkey and DeepSeek facts (checked)
- Headers per call: `x-portkey-provider: deepseek`, `Authorization: Bearer <key>`, `x-portkey-trace-id`, and `x-portkey-config` with `{"retry":{"attempts":3},"request_timeout":60000}` (one line, no trailing newline, taken from `config/portkey.json`).
- 200 with the retry config, 408 `timeout_error` with `request_timeout: 1`. `targets` without an `api_key` is rejected with 400, so the config stays at top level.
- `deepseek-chat` and `deepseek-reasoner` both accept JSON mode and `temperature=0`, return the model name `deepseek-flash`, and repeat the same output at temperature 0 on a tiny test. The reasoner uses 4 to 5 times more completion tokens. So the judge and the generator are the same model.
- The MLflow server in compose is started with `--allowed-hosts mlflow,mlflow:5000,localhost:*,127.0.0.1:*`; without it the API gets 403 "Invalid Host header".
- MLflow telemetry (`config.mlflow-telemetry.io`) is disabled in the runner (`MLFLOW_DISABLE_TELEMETRY`) because Tier A blocks external calls.

## 9. Planned earlier, never built (do not run)
`cli reindex`, `cli embed`, `cli review`, `cli explain-retrieval`, `python -m filinglens.registry ...`, `configs/candidate.yaml`, `--split` on `filinglens.eval run`. Re-indexing today means: bump `CHUNKER_VERSION`, run `ingest --all --force`, rebuild the fixture, re-record cassettes, update the baseline.

## 10. Known limits
- Tier A replay is deterministic on one machine. On another CPU or Python version the reranker could order two close chunks differently, which changes the prompt and gives a `cassette_miss`. CI was written but not run on GitHub (nothing was pushed from the build machine for that purpose), so this is untested.
- The judge and the generator are the same model. Calibration does not remove that bias.
- Tolerance 0.02 (R47) versus sample size: one answerable question moves Recall@10 by 0.028 pooled and 0.037 on test, so one retrieval flip fails. One claim moves groundedness by about 0.017 (1 of 60), so one bad claim does **not** fail the tolerance. `answered_rate` (1 of 36 = 0.028) catches a lost answer. The gate prints counts so the owner can decide borderline cases.
- Tier A uses exact search on the fixture, so the HNSW index and `ef_search` are not tested there.
- No relevance floor (R33): abstention depends on the model and the verifier.


## GPU for ingest

`EMBED_DEVICE=auto` (default) embeds chunks at ingest on CUDA when torch sees an NVIDIA GPU, else on CPU. The chosen device is logged once ("embedder device resolved"). `cpu` or `cuda` forces one; forced `cuda` without a device fails. The default Docker image has CPU torch, so it always picks CPU. For GPU ingest in Docker, add the override: `docker compose -f docker-compose.yml -f docker-compose.gpu.yml up -d --build` (worker image `filinglens-worker-gpu`, CUDA torch 2.14.1+cu130; host needs the NVIDIA driver, and Docker Desktop on the WSL2 backend on Windows). Check with `scripts/gpu_check.ps1` or `.sh`. If the log line "embedder device resolved" says `cpu`, no GPU was visible to the container: auto falls back silently. The CUDA venv in `STARTUP.md` also works. Query embedding and the reranker always run on CPU (R66), so cassettes, baselines and CI do not change.

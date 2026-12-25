# FilingLens Runbook

Status: written before the code exists. Commands below name the CLI and scripts that `tasks.md` plans. Task T4.8 requires every command to be run once and corrected. Until then, treat each command as a plan, not a tested step. Items marked [K] are unverified.

## 1. Local setup

Needs: Docker with Compose v2, about 8 GB free RAM (guess, measure in M1), Python 3.11 for local tooling.

1. `cp .env.example .env`
2. Edit `.env`:
   - `SEC_USER_AGENT="Your Name your@email"` (required by SEC).
   - `DEEPSEEK_API_KEY=...` (owner supplies). Never commit `.env`. It is git-ignored.
   - `GENERATOR_MODEL=deepseek-chat`, `JUDGE_MODEL=deepseek-reasoner`.
3. `docker compose up -d`
4. Check: `curl localhost:8000/readyz` returns `ready`. MLflow UI: `localhost:5000`. Portkey console: `localhost:8787/public/`.
5. Load the corpus: `docker compose exec worker python -m filinglens.cli ingest --all`
6. Ask a question:
   ```
   curl -s localhost:8000/v1/diligence/query -H 'content-type: application/json' \
     -d '{"question":"What is the maturity of the revolving credit facility?","tickers":["WEYS"]}'
   ```

Without `DEEPSEEK_API_KEY`, ingest and retrieval-only eval still work. Generation, the judge and Tier B do not.

Reset everything (destroys local data, including the Postgres volume and the disk cache of raw filings): `docker compose down -v`. The raw HTML cache is a bind mount at `./data/raw`, so it survives `down -v`. Keep it, so SEC is not hit again.

## 2. Worker triage

Start with the status table:

```
docker compose exec postgres psql -U filinglens -c \
 "SELECT ticker, fiscal_year, status, updated_at FROM filings ORDER BY ticker, fiscal_year;"
```

| Symptom | Check | Fix |
|---|---|---|
| Filing stuck in `pending` | `docker compose logs worker --tail 100`; is Redis up (`redis-cli ping`)? | Restart worker. Re-send: `cli ingest --accession <acc>`. Safe to repeat (R12). |
| Filing `failed` | `SELECT * FROM dead_letters ORDER BY id DESC LIMIT 5;` | Parse error: fix the parser, then `cli ingest --accession <acc> --force`. Network error: wait, rerun. |
| Filing `needs_review` | `cli report items --accession <acc>` shows Item lengths | Check the empty or short Item in the raw HTML. Fix the Item rule or accept it and mark reviewed (`cli review --accession <acc> --accept`). |
| EDGAR 403 | `SEC_USER_AGENT` empty or malformed | Set it, restart worker. |
| EDGAR 429 or timeouts | Throttle log lines | Lower `EDGAR_RPS` in `.env`. SEC may block for some minutes [K]. Wait. |
| Task seen twice | Normal after worker kill (`acks_late`) | Nothing. Counts must not change. |
| Task restarts every hour | Task longer than the Redis visibility timeout | Raise the timeout above the task time (set to 2 h). |
| Worker memory grows | Model loaded per task by mistake | Confirm loading happens once at `worker_process_init`. |

Queue depth: `docker compose exec redis redis-cli llen celery`.

## 3. Re-indexing

Reasons: new `chunker_version`, new embedding model, parser fix.

A. Chunker or parser change (same embedding model):
1. Bump `CHUNKER_VERSION` in code. Commit.
2. `cli reindex --chunker-version <new>`. It creates new chunks beside old ones (new `chunk_hash`) and embeds them. Old chunks stay.
3. Run the eval against the new version: `python -m filinglens.eval run --tier A --split dev`.
4. If the gate passes and the owner approves: register a new retriever version (section 4) that points to `chunker_version=<new>`, promote, then prune: `cli reindex --prune --chunker-version <old>`.
5. If it fails: leave `production` alone, then `cli reindex --prune --chunker-version <new>` to remove the new rows. Undo for prune: re-run the reindex of that version (raw HTML is cached, so it costs only CPU).

B. Embedding model change:
1. Add the new `model_id` to config. Run `cli embed --model <model_id>`. New rows go in `embeddings`. A new partial HNSW index is built after load.
2. Evaluate, then register and promote as a new retriever version. The old vectors remain until pruned. Rollback is an alias move.

Never mix two models in one query. The query always filters `model_id`. (R13)

After bulk loads, run `ANALYZE chunks; ANALYZE embeddings;`.

## 4. MLflow promotion

Registered model: `filinglens-retriever`. Aliases: `staging`, `production`.

1. Evaluate a candidate config: `python -m filinglens.eval run --tier A --split test --config configs/candidate.yaml`. It logs a run and prints the run ID.
2. Register: `python -m filinglens.registry register --run-id <RUN_ID>`. A new model version appears.
3. Gate: `python -m filinglens.eval gate --run-id <RUN_ID>`. On pass it tags `eval_status=passed`. On fail it tags `failed` and stops here.
4. Stage: `python -m filinglens.registry alias --version <N> --alias staging`. The script refuses without `eval_status=passed` or when the dataset hash differs from the current one.
5. Smoke test: `python -m filinglens.registry smoke --alias staging`. It runs 5 fixed questions and checks schema, citations, and one unanswerable case.
6. Owner approves, then: `python -m filinglens.registry alias --version <N> --alias production`.
7. The API picks up the alias within 60 s. Confirm: `curl localhost:8000/readyz` shows `retriever_version: <N>`.

Rollback (one step): `python -m filinglens.registry alias --version <previous N> --alias production`. Confirm with `/readyz`. No data change is needed for config-only versions.

Changing the baseline: edit `metrics.baseline.json` only in a PR, citing the run ID. Never by hand-typing numbers. (R49)

## 5. Debugging retrieval regressions

Order matters. Find the layer before touching a parameter.

1. **Is it real?** Rerun the same eval twice. Tier A is deterministic, so a diff means a code or data change. Compare with `metrics.baseline.json` and the MLflow runs side by side.
2. **What changed?** `git log` since the last good run. Check `retriever_version`, `chunker_version`, `dataset_hash`, and the pgvector/Postgres image tags in the run params.
3. **Which questions?** Open the per-question artifact (`eval_results`). List questions whose `hit_at_10` flipped from true to false. Small n: one flip is 2.5 points at n=40, so look at counts.
4. **Which stage lost the gold?** For one failing question, run:
   `python -m filinglens.cli explain-retrieval --question-id <ID>`
   It prints the rank of the gold chunk in the dense list, the lexical list, the fused list, and after rerank. Where it first falls out is the stage to fix.
5. **By stage:**
   - Gold missing in both lists: chunking. Check the chunk with `SELECT text FROM chunks WHERE start_char <= <gold_start> AND end_char >= <gold_end> AND filing_id = <id>;` Is the table split from its header? Was the Item mis-parsed?
   - Gold in lexical only: embedding or query prefix. Check that the query prefix is used for queries only.
   - Gold in dense only: tokenization, or a table with numbers only. Check `embed_text` and the `tsv`.
   - Filtered query returns too few rows: the HNSW filter issue. Check `hnsw.ef_search` and `iterative_scan`; try an exact scan to compare.
   - Gold in the fused list but dropped by rerank: reranker or candidate count. Compare with the rerank off.
   - TOC chunk in results: check `is_toc` flags.
6. **Index health:** `EXPLAIN (ANALYZE, BUFFERS)` on the retrieval SQL. A sequential scan on `embeddings` means the partial index is not used (the `model_id` literal must match).
7. **Rule out the LLM:** retrieval metrics do not call DeepSeek. If only generation metrics moved, go to step 8.
8. **Generation drift:** compare `llm_calls.model` (as returned by the API) with the baseline run. A different model string means DeepSeek changed the model behind the alias. Tier B spread (N=3) shows whether the change is bigger than noise. Cassettes in Tier A will not show this, because they replay old answers. [R46, R48]
9. **Fix, then prove:** change one thing, rerun dev, then test once. Do not tune on test. (R44)

## 6. Other checks

- Key leak check: `git grep -nE 'sk-[A-Za-z0-9]{20,}'` and `docker compose logs | grep -E 'sk-[A-Za-z0-9]{20,}'` must return nothing.
- LLM spend: `SELECT purpose, count(*), sum(tokens_in), sum(tokens_out), sum(cost_usd) FROM llm_calls GROUP BY purpose;`
- Cassette miss in CI: re-record locally with the live key (`python -m filinglens.eval run --tier A --record`), review the cassette diff for secrets, commit.

## Open risks

1. **Nothing here is tested yet.** Every command is a plan until T4.8.
2. **Portkey header names and OSS behavior** are unverified [K]. T1.10 records the working form.
3. **SEC block duration and rate rules** are from memory [K]. Keep the default throttle low.
4. **`iterative_scan` behavior** is unverified at the pinned pgvector tag.
5. **RAM estimate (8 GB) is a guess.** Measure in M1.
6. **Prune is destructive.** It deletes chunk and embedding rows of a chunker version. Raw HTML is cached, so recovery is a re-ingest, but the eval runs that cite those chunk IDs lose their referents. Keep MLflow artifacts, which store text, not just IDs.
7. **Key handling relies on `.env` hygiene.** The secret scan (T4.9) reduces, not removes, the leak risk.

## 7. Portkey gateway: what was verified (T1.10, M1)

Verified on 2026-12-25 with the npm package `@portkey-ai/gateway` (`npx -y @portkey-ai/gateway`, listens on `:8787`, console at `/public/`). The Docker image `portkeyai/gateway:1.15.2` was NOT run (no Docker on that host); see `docs/reports/docker_followup.md`. Commands: `scripts/portkey_smoke.sh [config-json]` (reads the key from `.env`, never prints it).

Real results against DeepSeek:

| Request | Result |
|---|---|
| `POST /v1/chat/completions`, headers `x-portkey-provider: deepseek`, `Authorization: Bearer <key>`, `x-portkey-trace-id`, body with `model: deepseek-chat`, `temperature: 0` | HTTP 200, `"provider":"deepseek"`, content `pong` |
| plus header `x-portkey-config: {"retry":{"attempts":3},"request_timeout":60000}` | HTTP 200 |
| `x-portkey-config` with `"request_timeout":1` | HTTP 408 `timeout_error` ("exceeded the timeout ... 1ms") |
| `x-portkey-config` as in design section 7 (`strategy` + `targets:[{provider, override_params}]`) | HTTP 400 "Invalid config": a target needs `provider` AND `api_key` |

Consequences for M3:
- Put `retry` and `request_timeout` at the top level of the config. Do not use `targets` without an `api_key` (the key would then sit in the config header). Pass `temperature` in the request body, not in `override_params`.
- The response `model` field read `deepseek-flash` for a request with `deepseek-chat`. DeepSeek maps the alias to another model name. Log the returned `model` in `llm_calls` (already planned, R36) and do not pin on the request name.
- Not checked: `on_status_codes`, retry behaviour under real 429/5xx, `/v1/embeddings`.

### 7.1 Update after M1/M3 (2026-12-25)
- Docker image `portkeyai/gateway:1.15.2` was run in compose: 200 with `x-portkey-provider: deepseek`, 200 with the retry config header, 408 `timeout_error` with `request_timeout: 1`. Same as the npm package.
- The config header value must be one line with no trailing newline. A newline made the HTTP client fail with "Illegal header value". `LLMClient` re-serializes `config/portkey.json` compactly.
- From a Windows host, POSTs to `localhost:8787` and some GETs to the published ports can reset or time out after a container is recreated (Docker Desktop port forwarding). `docker compose restart <service>` fixed it. Inside the compose network there is no problem.
- **T3.10, DeepSeek JSON mode and temperature (real calls through Portkey):** both `deepseek-chat` and `deepseek-reasoner` accept `response_format={"type":"json_object"}` and `temperature=0` together, and returned valid JSON each time. Two identical temperature-0 calls gave identical output on both models. Both requests report the returned model name `deepseek-flash`. The reasoner call used 4 to 5 times more completion tokens (hidden reasoning) for the same answer, and its `reasoning_content` was empty. The prompt must contain the word "json" for JSON mode.
- Consequence: generator and judge are the same underlying model with different modes. The family-bias risk (open risk 6) is at its worst case. State it in the final report.
## 8. Running M1 without Docker (what the M1 host did)

Brew could not install here (its sandbox failed inside the agent sandbox), so: Postgres 16.2 with pgvector 0.6.2 from the `pgserver` wheel (`.venv`), Redis 7.2.5 built from source into `.local/`. Both are bound to localhost. `scripts/local_stack.sh` has the worker start, kill, reset and timed-ingest helpers. Note pgvector 0.6.2 is older than the 0.8 in compose: `hnsw.iterative_scan` does not exist there, so that check stays for M2 on the compose image.


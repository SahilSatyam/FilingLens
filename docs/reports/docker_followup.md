# Docker follow-up for M1

M1 was built and checked on a host with no Docker. Three items could not be run there. Run them on a machine with Docker Compose v2. Each block says what to run and what you should see. If a result differs, copy the output into the issue; do not edit the checks.

Files involved: `docker-compose.yml`, `Dockerfile`, `docker/mlflow.Dockerfile`, `docker/initdb/01-mlflow.sql`. All were written with care and never executed.

## 0. Prepare (once)

```
git clone <repo> filinglens && cd filinglens   # or use the existing checkout
cp .env.example .env
# edit .env: SEC_USER_AGENT="FilingLens research sahil.satyam2000@gmail.com"
#            POSTGRES_PASSWORD=<any string without @ : / # ? characters>
#            DEEPSEEK_API_KEY=<your key>   (needed only for section 3)
mkdir -p data/raw
```

Optional: copy `data/raw/*.html.gz` and `*.meta.json` from the M1 host into `./data/raw` so SEC is not called again.

## 1. M1 check 1: `docker compose up` starts all 6 services healthy [R61]

```
docker compose up -d --build
docker compose ps
```

Expected: after about 2 to 6 minutes (first build downloads torch CPU and the bge-small model), `docker compose ps` lists `postgres`, `redis`, `worker`, `api`, `mlflow`, `portkey`, each with status `running (healthy)` (or `Up ... (healthy)`).

Then:

```
curl -s localhost:8000/healthz          # {"status":"ok"}
curl -s localhost:5000/health           # OK
curl -s localhost:8787/                 # AI Gateway says hey!
docker compose exec postgres psql -U filinglens -c '\l' | grep -E 'filinglens|mlflow'   # both databases
docker compose exec postgres psql -U filinglens -d filinglens -c '\dt'                   # 9 tables (8 plus alembic_version)
```

Pass: all six healthy and the five checks above answer as shown. If `worker` stays `starting`, run `docker compose logs worker --tail 50`. Known risks: the worker healthcheck uses `celery inspect ping`; the `portkey` healthcheck uses `wget` inside the image (if the image has no `wget`, switch it to `node -e` or a `CMD-SHELL` curl).

## 2. M1 check 4, docker-kill half: kill the worker mid-embed, rerun, counts equal a clean run [R12, R14]

```
docker compose exec worker python -m filinglens.cli ingest --all --no-wait
# watch until embedding has started but not finished:
watch -n 3 "docker compose exec -T postgres psql -U filinglens -d filinglens -Atc \
 \"select count(*) from embeddings\""
# when the number is above 0 and still rising (about a few hundred), in another shell:
docker kill $(docker compose ps -q worker)
docker compose up -d worker
docker compose exec worker python -m filinglens.cli ingest --all
```

Record counts and a hash of the chunk hashes:

```
docker compose exec -T postgres psql -U filinglens -d filinglens -Atc \
 "select (select count(*) from filings), (select count(*) from sections), (select count(*) from chunks), (select count(*) from embeddings), (select md5(string_agg(chunk_hash, '' order by chunk_hash)) from chunks)"
```

Then do a clean run for comparison:

```
docker compose down -v        # destroys the DB volume, keeps ./data/raw
docker compose up -d
docker compose exec worker python -m filinglens.cli ingest --all
# run the same psql query again
```

Expected: the two result lines are identical (filings 6, same section, chunk and embedding counts, same md5; on the M1 host the counts were the ones written in `docs/reports/m1_verification.md`). Every filing ends `indexed` or `needs_review`. Vector values may differ in the 6th decimal between runs because batches are grouped differently; counts and hashes must not.

## 3. T1.10: Portkey gateway image with DeepSeek [R28]

On the M1 host the same gateway was run from the npm package (`npx @portkey-ai/gateway`) and worked; see `docs/runbook.md` section 7. The Docker image `portkeyai/gateway:1.15.2` was not run. Test it:

```
docker compose up -d portkey
set -a; . ./.env; set +a
curl -sS localhost:8787/v1/chat/completions \
  -H 'content-type: application/json' \
  -H 'x-portkey-provider: deepseek' \
  -H "Authorization: Bearer $DEEPSEEK_API_KEY" \
  -H 'x-portkey-trace-id: docker-smoke-1' \
  -d '{"model":"deepseek-chat","temperature":0,"max_tokens":16,"messages":[{"role":"user","content":"Reply with the single word: pong"}]}'
```

Expected: HTTP 200 and a JSON body with `"provider":"deepseek"` and `"content":"pong"`. Then test the config header (retry and timeout in the header, not in code):

```
curl -sS localhost:8787/v1/chat/completions <same headers as above> \
  -H 'x-portkey-config: {"retry":{"attempts":3},"request_timeout":60000}' -d '<same body>'      # 200
curl -sS localhost:8787/v1/chat/completions <same headers> \
  -H 'x-portkey-config: {"retry":{"attempts":2},"request_timeout":1}' -d '<same body>'           # 408 timeout_error
```

Pass: the three answers match (200, 200, 408). Do not paste the key into any file or ticket. If the image answers differently from the npm package, record the difference in `docs/runbook.md` section 7.

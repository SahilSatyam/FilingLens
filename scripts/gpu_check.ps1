# GPU check for the Docker worker (Windows PowerShell). Run from the repo root on a stack that
# already holds the ingested corpus. Each step runs even if an earlier one fails.
#
# Step 5 times embedding with scripts/bench_embed.py: `ingest --force` alone does not re-embed,
# because chunks that already have a vector are skipped. Steps 5 and 6 use one-off containers
# (`run --rm --no-deps`), not `exec` into the Celery worker: its two prefork children each load
# the model, and with MLflow and the API this overflowed Docker Desktop's 4 GB WSL limit.
$compose = @('-f', 'docker-compose.yml', '-f', 'docker-compose.gpu.yml')

Write-Host '== 1. host driver'
nvidia-smi

Write-Host '== 2. GPU inside a container'
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi

Write-Host '== 3. build the GPU worker image; start postgres, redis, mlflow'
docker compose @compose build worker
docker compose @compose up -d postgres redis mlflow

Write-Host '== 4. torch inside the GPU worker image'
docker compose @compose run --rm --no-deps -T worker python -c "import torch;print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

Write-Host '== 5. embedding benchmark: all chunks, GPU, compared with the stored vectors, logged to MLflow'
Get-Content scripts\bench_embed.py | docker compose @compose run --rm --no-deps -T -e GIT_PYTHON_REFRESH=quiet worker python -

Write-Host '== 6. ingest --all --force on the GPU worker (re-chunks; embeds only chunks with no vector)'
$sw = [Diagnostics.Stopwatch]::StartNew()
$out = docker compose @compose run --rm --no-deps -T worker python -m filinglens.cli ingest --all --force --eager 2>&1
$sw.Stop()
$out | Select-String 'embedder device resolved|embed_chunks\[' | ForEach-Object { $_.Line }
Write-Host ("ingest seconds: {0:N1}" -f $sw.Elapsed.TotalSeconds)

Write-Host '== 7. corpus check (6-filing corpus: 6|136|2693|2693|0cd1bf3f4884c87d8eb16f4e4d8c0bd8; more after refresh)'
docker compose @compose exec -T postgres psql -U filinglens -d filinglens -Atc "select (select count(*) from filings),(select count(*) from sections),(select count(*) from chunks),(select count(*) from embeddings),(select md5(string_agg(chunk_hash,'' order by chunk_hash)) from chunks)"

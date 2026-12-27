#!/usr/bin/env bash
# GPU check for the Docker worker (Linux). Run from the repo root.
# Each step runs even if an earlier one fails; read the output top to bottom.
C=(-f docker-compose.yml -f docker-compose.gpu.yml)

echo "== 1. host driver"
nvidia-smi

echo "== 2. GPU inside a container"
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi

echo "== 3. build and start with the GPU override"
docker compose "${C[@]}" up -d --build

echo "== 4. torch inside the worker"
docker compose "${C[@]}" exec worker python -c "import torch;print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

echo "== 5. timed ingest (in-process, so the time covers embedding)"
start=$(date +%s)
docker compose "${C[@]}" exec worker python -m filinglens.cli ingest --all --force --eager
echo "ingest seconds: $(( $(date +%s) - start ))"

echo "== 6. resolved device"
docker compose "${C[@]}" logs worker 2>&1 | grep 'embedder device resolved'

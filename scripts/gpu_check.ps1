# GPU check for the Docker worker (Windows PowerShell). Run from the repo root.
# Each step runs even if an earlier one fails; read the output top to bottom.
$compose = @('-f', 'docker-compose.yml', '-f', 'docker-compose.gpu.yml')

Write-Host '== 1. host driver'
nvidia-smi

Write-Host '== 2. GPU inside a container'
docker run --rm --gpus all nvidia/cuda:12.4.1-base-ubuntu22.04 nvidia-smi

Write-Host '== 3. build and start with the GPU override'
docker compose @compose up -d --build

Write-Host '== 4. torch inside the worker'
docker compose @compose exec worker python -c "import torch;print(torch.__version__, torch.cuda.is_available(), torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"

Write-Host '== 5. timed ingest (in-process, so the time covers embedding)'
$t = Measure-Command { docker compose @compose exec worker python -m filinglens.cli ingest --all --force --eager }
Write-Host ("ingest seconds: {0:N1}" -f $t.TotalSeconds)

Write-Host '== 6. resolved device'
docker compose @compose logs worker 2>&1 | Select-String 'embedder device resolved'

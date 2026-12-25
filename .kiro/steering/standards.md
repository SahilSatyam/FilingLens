# FilingLens Engineering Standards

These rules bind every agent working in this repo. Treat each as a hard requirement.

## Language and tooling
- Python 3.11+ only.
- Strict type hints everywhere. `mypy --strict` must pass on core modules.
- Pydantic v2 for all schemas, configs and tool contracts. No untyped dicts at boundaries.
- Lint and format: `ruff check` and `ruff format --check` must pass.
- Tests: pytest, with both unit and integration tests. New logic ships with tests.

## Reliability and operations
- Logging is structured JSON. No bare `print` in library code.
- Seeds are deterministic and set explicitly. Runs must be reproducible.
- Celery tasks are idempotent, with explicit retries and backoff.
- No hardcoded secrets. Use environment variables and keep `.env.example` current.
- The full local stack starts with one command: `docker compose up`.

## Anti-bloat
- Keep the architecture clean and modular. It must be explainable in a 45-minute ML system design interview.
- No unused microservices, services or dependencies.
- No mocked or fake benchmarks. Every reported metric comes from a real run.

## Git
- Never `git push`. Workers commit locally only.

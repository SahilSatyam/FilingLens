"""Shared fixtures. Integration tests use a real Postgres (with pgvector), never a mock.

Point TEST_DATABASE_ADMIN_URL at a server where the user may CREATE DATABASE.
Each test gets its own empty database, migrated with Alembic.
"""

from __future__ import annotations

import os
import uuid
from collections.abc import Iterator

import psycopg
import pytest
from alembic import command
from alembic.config import Config

from filinglens.config import get_settings

ADMIN_URL = os.environ.get(
    "TEST_DATABASE_ADMIN_URL", "postgresql://filinglens:filinglens@127.0.0.1:5432/postgres"
)


def _admin() -> psycopg.Connection:
    return psycopg.connect(ADMIN_URL, autocommit=True, connect_timeout=10)


@pytest.fixture()
def db_url(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    try:
        admin = _admin()
    except psycopg.OperationalError as e:
        pytest.fail(f"Postgres not reachable at TEST_DATABASE_ADMIN_URL: {e}")
    name = f"fl_test_{uuid.uuid4().hex[:10]}"
    admin.execute(f'CREATE DATABASE "{name}"')
    url = ADMIN_URL.rsplit("/", 1)[0] + f"/{name}"
    monkeypatch.setenv("DATABASE_URL", url)
    get_settings.cache_clear()
    command.upgrade(Config("alembic.ini"), "head")
    try:
        yield url
    finally:
        get_settings.cache_clear()
        admin.execute(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)')
        admin.close()


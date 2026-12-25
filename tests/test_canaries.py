"""Verifier canaries on the fixture: the real verifier must reject each known-bad answer. [C2]"""

from __future__ import annotations

from typing import Any

import pytest

import filinglens.eval.runner as runner
from filinglens.db import connect
from filinglens.eval.fixture import load_fixture


def test_canaries_pass_with_the_real_verifier(db_url: str) -> None:
    conn = connect(db_url)
    load_fixture(conn)
    assert runner.verifier_canaries(conn) == []


def test_canaries_catch_a_verifier_that_accepts_everything(
    db_url: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    conn = connect(db_url)
    load_fixture(conn)
    from filinglens.verify import Verified

    def lax(out: Any, chunks: Any) -> Verified:
        return Verified(status="answered", summary=None, claims=[], dropped=[], reason=None)

    monkeypatch.setattr(runner, "verify", lax)
    wrong = runner.verifier_canaries(conn)
    assert set(wrong) == {
        "unknown_chunk_id", "edited_quote", "wrong_ticker", "wrong_year", "figure_not_in_quote",
    }  # fmt: skip

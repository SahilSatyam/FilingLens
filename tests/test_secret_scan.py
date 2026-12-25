"""Secret scan and baseline-change rule. [R49, R62]"""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path


def load(name: str):  # type: ignore[no-untyped-def]
    spec = importlib.util.spec_from_file_location(name, Path("scripts") / f"{name}.py")
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


scan = load("secret_scan")
base = load("check_baseline_change")


def test_scan_finds_key_shapes_and_skips_names_only() -> None:
    fake = "sk-" + "a1B2c3D4e5F6g7H8i9J0k1L2"
    assert scan.scan_text(f"x = '{fake}'", "f.py")
    assert scan.scan_text("Authorization: Bearer " + "A" * 30, "f.py")
    assert scan.scan_text("DEEPSEEK_API_KEY=" + "k9" + "z" * 18, "f.env")
    assert not scan.scan_text("DEEPSEEK_API_KEY=", ".env.example")
    assert not scan.scan_text("api_key = get_secret_value()", "f.py")
    assert scan.scan_text("k = " + "sk-proj-" + "Ab12" * 6, "f.py")  # hyphenated key
    assert scan.scan_text("t = " + "ghp_" + "x" * 36, "f.py")
    assert scan.scan_text("-----BEGIN RSA " + "PRIVATE KEY-----", "id_rsa")
    assert not scan.scan_text(f"x = '{fake}'  # secret-scan: allow", "f.py")


def test_scan_never_prints_the_match() -> None:
    fake = "sk-" + "Q" * 24
    hit = scan.scan_text(fake, "f.txt")[0]
    assert "QQQQ" not in hit


def test_repo_is_clean() -> None:
    import subprocess

    files = subprocess.run(
        ["git", "ls-files"], capture_output=True, text=True, check=True
    ).stdout.splitlines()
    assert scan.scan_files([Path(f) for f in files]) == []


def test_baseline_rule() -> None:
    assert base.check(False, "r1", "")[0]
    assert base.check(True, "r1", "Updates baseline from run r1")[0]
    assert not base.check(True, "r1", "no id here")[0]
    assert not base.check(True, None, "anything")[0]


def test_baseline_rule_needs_a_new_run_id_for_new_numbers() -> None:
    old = {"run_id": "r1", "metrics": {"mrr": 0.6}, "floors": {}, "counts": {}}
    edited = {**old, "metrics": {"mrr": 0.9}}
    assert not base.check(True, "r1", "cites r1", old, edited)[0]
    assert base.check(True, "r2", "cites r2", old, {**edited, "run_id": "r2"})[0]
    assert base.check(True, "r1", "cites r1", old, {**old, "notes": {"x": "y"}})[0]

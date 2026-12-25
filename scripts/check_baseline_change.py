# ruff: noqa: T201
"""R49: metrics.baseline.json may change only in a PR whose description cites the run ID.

python scripts/check_baseline_change.py [--base origin/main]   (PR text in env PR_BODY)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path

BASELINE = "metrics.baseline.json"


def check(
    changed: bool, run_id: str | None, body: str, old: dict[str, object] | None = None,
    new: dict[str, object] | None = None,
) -> tuple[bool, str]:  # fmt: skip
    if not changed:
        return True, "baseline unchanged"
    if not run_id:
        return False, "baseline changed but it has no run_id"
    if old is not None and new is not None and old.get("run_id") == run_id:
        same = all(old.get(k) == new.get(k) for k in ("metrics", "floors", "counts"))
        if not same:
            return False, "metrics or floors changed but run_id did not: cite the new run"
    if run_id not in body:
        return False, f"baseline changed: the PR description must cite run ID {run_id}"
    return True, f"baseline changed and the PR cites run ID {run_id}"


def main(argv: list[str]) -> int:
    base = argv[argv.index("--base") + 1] if "--base" in argv else "origin/main"
    diff = subprocess.run(
        ["git", "diff", "--name-only", f"{base}...HEAD"], capture_output=True, text=True
    )
    changed = BASELINE in diff.stdout.split()
    run_id = None
    new = old = None
    if changed and Path(BASELINE).exists():
        new = json.loads(Path(BASELINE).read_text(encoding="utf-8"))
        run_id = new.get("run_id")
        prev = subprocess.run(["git", "show", f"{base}:{BASELINE}"], capture_output=True, text=True)
        old = json.loads(prev.stdout) if prev.returncode == 0 else None
    ok, msg = check(changed, run_id, os.environ.get("PR_BODY", ""), old, new)
    print(msg)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

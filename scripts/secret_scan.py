# ruff: noqa: T201
"""Secret scan for pre-commit and CI. Fails on key-shaped strings. [R62]

  python scripts/secret_scan.py [FILES...]     (no files: every tracked file)

Patterns: DeepSeek/OpenAI style `sk-...`, `Bearer <long token>`, and `*_API_KEY=<value>` lines.
`.env.example` may list names without values. Add `secret-scan: allow` on a line to skip it.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

PATTERNS = {
    "sk- key": re.compile(r"sk-[A-Za-z0-9_\-]{20,}"),
    "github token": re.compile(r"\bgh[pousr]_[A-Za-z0-9]{30,}"),
    "aws access key": re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    "private key": re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
    "bearer token": re.compile(r"Bearer\s+[A-Za-z0-9._\-]{24,}"),
    "api key assignment": re.compile(
        r"(?i)\b[A-Z0-9_]*API_KEY\s*[=:]\s*[\"']?(?=[A-Za-z_\-]*\d)[A-Za-z0-9_\-]{16,}"
    ),
}
SKIP_SUFFIX = {".gz", ".npz", ".png", ".jpg", ".pdf", ".whl"}
ALLOW = "secret-scan: allow"


def scan_text(text: str, name: str = "") -> list[str]:
    hits: list[str] = []
    for n, line in enumerate(text.splitlines(), start=1):
        if ALLOW in line:
            continue
        for label, rx in PATTERNS.items():
            if rx.search(line):
                hits.append(f"{name}:{n}: {label}")
    return hits


def scan_files(files: list[Path]) -> list[str]:
    out: list[str] = []
    for f in files:
        if f.suffix in SKIP_SUFFIX or not f.is_file():
            continue
        try:
            out += scan_text(f.read_text(encoding="utf-8"), str(f))
        except (UnicodeDecodeError, OSError):
            continue
    return out


def main(argv: list[str]) -> int:
    if argv:
        files = [Path(a) for a in argv]
    else:
        listed = subprocess.run(["git", "ls-files"], capture_output=True, text=True, check=True)
        files = [Path(p) for p in listed.stdout.splitlines()]
    hits = scan_files(files)
    for h in hits:  # location only: the matched text is never printed
        print("SECRET?", h)
    print(f"secret scan: {len(hits)} finding(s) in {len(files)} file(s)")
    return 1 if hits else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

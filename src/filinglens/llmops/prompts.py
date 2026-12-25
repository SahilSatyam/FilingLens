"""Prompt files, their versions, and registration in the MLflow Prompt Registry. [R34, R57]"""

from __future__ import annotations

import hashlib
from pathlib import Path

PROMPT_DIR = Path("prompts")
ANSWER = "filinglens-answer"
JUDGE = "filinglens-judge"


def load_prompt(name: str, base: Path | None = None) -> tuple[str, str]:
    """Return (text, version). Version is `<name>@<first 8 hex of sha256>` of the file."""
    text = ((base or PROMPT_DIR) / f"{name}.md").read_text(encoding="utf-8")
    return text, f"{name}@{hashlib.sha256(text.encode()).hexdigest()[:8]}"


def register_all(tracking_uri: str) -> dict[str, str]:
    """Register each prompt file as a new registry version when its text changed."""
    import mlflow
    from mlflow.genai import load_prompt as ml_load
    from mlflow.genai import register_prompt

    mlflow.set_tracking_uri(tracking_uri)
    out: dict[str, str] = {}
    for name in (ANSWER, JUDGE):
        text, version = load_prompt(name)
        try:
            cur = ml_load(f"prompts:/{name}@latest")
            same = cur.template == text
        except Exception:  # noqa: BLE001 - not registered yet
            same = False
        if not same:
            p = register_prompt(name=name, template=text, commit_message=f"file {version}")
            out[name] = f"{version} -> registry v{p.version}"
        else:
            out[name] = f"{version} (unchanged)"
    return out

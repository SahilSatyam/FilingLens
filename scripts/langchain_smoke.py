# ruff: noqa: T201
"""M3 check 7: call `query_10k_diligence` the way a LangChain agent runtime does (a tool-call
message through the tool's invoke) and compare the output with the REST route's schema.

  python scripts/langchain_smoke.py [--url http://127.0.0.1:8000]
"""

from __future__ import annotations

import sys

import httpx

from filinglens.agents.graph import Pipeline
from filinglens.agents.tool import make_tool
from filinglens.embedding import get_embedder
from filinglens.llmops.client import LLMClient
from filinglens.retrieval.rerank import get_reranker
from filinglens.schemas import DiligenceAnswer

URL = sys.argv[sys.argv.index("--url") + 1] if "--url" in sys.argv else "http://127.0.0.1:8000"
Q = "How many full-time equivalent employees did Weyco Group have?"


def main() -> int:
    tool = make_tool(Pipeline(LLMClient(mode="record"), get_embedder(), get_reranker()))
    call = {"name": tool.name, "args": {"question": Q, "tickers": ["WEYS"]}, "id": "c1",
            "type": "tool_call"}  # fmt: skip
    msg = tool.invoke(call)  # a ToolMessage, as an agent receives it
    out = msg.content if not isinstance(msg.content, str) else msg.content
    print("tool message type:", type(msg).__name__, "| content type:", type(out).__name__)
    tool_ans = DiligenceAnswer.model_validate_json(out) if out.strip().startswith("{") else None
    rest = DiligenceAnswer.model_validate(
        httpx.post(f"{URL}/v1/diligence/query", json={"question": Q, "tickers": ["WEYS"]},
                   timeout=120).json()
    )  # fmt: skip
    print("REST   :", rest.status, len(rest.claims), "claims, fields", sorted(rest.model_dump()))
    if tool_ans is None:
        print("tool output was not JSON; raw head:", str(out)[:200])
        return 1
    same_fields = sorted(tool_ans.model_dump()) == sorted(rest.model_dump())
    print(
        "TOOL   :",
        tool_ans.status,
        len(tool_ans.claims),
        "claims, fields",
        sorted(tool_ans.model_dump()),
    )
    print("same schema:", same_fields, "| same status:", tool_ans.status == rest.status)
    return 0 if same_fields else 1


if __name__ == "__main__":
    sys.exit(main())

"""LangChain tool over the same pipeline function as the REST route. [R58]"""

from __future__ import annotations

from typing import Any

from langchain_core.tools import StructuredTool

from filinglens.agents.graph import Pipeline
from filinglens.schemas import DiligenceQuery

DESCRIPTION = (
    "Answer a private-equity diligence question from the indexed 10-K filings. Returns cited "
    "claims or `not_disclosed`. Use filters for company or year."
)


def make_tool(pipeline: Pipeline) -> StructuredTool:
    def query_10k_diligence(
        question: str,
        tickers: list[str] | None = None,
        filing_years: list[int] | None = None,
        items: list[str] | None = None,
        top_k: int = 8,
    ) -> dict[str, Any]:
        q = DiligenceQuery(
            question=question, tickers=tickers, filing_years=filing_years, items=items, top_k=top_k
        )
        # JSON-ready dict: an agent runtime serializes it as the tool message content
        return pipeline.run(q).model_dump(mode="json")

    return StructuredTool.from_function(
        func=query_10k_diligence,
        name="query_10k_diligence",
        description=DESCRIPTION,
        args_schema=DiligenceQuery,
    )

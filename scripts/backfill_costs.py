# ruff: noqa: T201
"""Fill llm_calls.cost_usd for old rows from the owner's price table (upper bound, peak rates).

Rows with status `ok` get tokens x peak rates, all input billed as cache miss unless the row has
cache_hit_tokens. Cassette hits cost 0. Errors stay NULL. Safe to run twice.
"""

from __future__ import annotations

from filinglens.db import connect
from filinglens.llmops.pricing import estimate_cost

with connect(vector=False) as c:
    rows = c.execute(
        "SELECT call_id, model, tokens_in, tokens_out, cache_hit_tokens, status FROM llm_calls "
        "WHERE cost_usd IS NULL AND status IN ('ok', 'cassette_hit')"
    ).fetchall()
    for cid, model, tin, tout, hit, status in rows:
        cost = 0.0 if status == "cassette_hit" else estimate_cost(model, tin, tout, hit)
        if cost is not None:
            c.execute("UPDATE llm_calls SET cost_usd = %s WHERE call_id = %s", [cost, cid])
    tot = c.execute(
        "SELECT count(*), coalesce(sum(cost_usd), 0), count(*) FILTER (WHERE cost_usd IS NULL) "
        "FROM llm_calls"
    ).fetchone()
    print(
        f"rows {tot[0]}, total upper-bound cost USD {float(tot[1]):.6f}, rows without cost {tot[2]}"
    )

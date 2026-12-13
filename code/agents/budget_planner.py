"""Budget Planner: Constraint-safe allocation optimizer across eligible ad/scope pairs."""

from __future__ import annotations

import math
from typing import Any, Dict, List, Tuple


class BudgetPlanner:
    """Allocates budget across bookable, limit-passing (ad_variant_id, scope_id) pairs."""

    @staticmethod
    def plan(
        request: Dict[str, Any],
        candidates: List[Dict[str, Any]],
    ) -> Tuple[List[Dict[str, Any]], float]:
        budget = float(request.get("budget_usd") or 0.0)
        objective = request["objective"].strip()

        if budget <= 0:
            return [], 0.0

        # Filter strictly to eligible, non-peer, confirmed, limit-passing candidates
        bookable: List[Dict[str, Any]] = []
        scope_remaining: Dict[str, float] = {}
        for c in candidates:
            if not c["is_eligible_scope"] or c["is_peer"]:
                continue
            if c["primary_status"] != "confirmed" or c["primary_value"] is None:
                continue
            if c["secondary_status"] != "confirmed" or c["meets_limit"] is not True:
                continue
            if objective == "net_value" and float(c["primary_value"]) <= 0:
                continue

            scope_cap = c["scope"].get("max_spend_usd")
            if scope_cap is not None and float(scope_cap) <= 0:
                continue

            ad_lim = c.get("ad_limit")
            if ad_lim:
                if ad_lim.get("remaining_capacity") is not None and int(ad_lim["remaining_capacity"]) <= 0:
                    continue
                if ad_lim.get("max_spend_usd") is not None and float(ad_lim["max_spend_usd"]) <= 0:
                    continue

            sid = c["scope_id"]
            if sid not in scope_remaining:
                scope_remaining[sid] = float(scope_cap) if scope_cap is not None else budget
            bookable.append(c)

        if not bookable:
            return [], _clean_num(budget)

        # Rank all bookable (ad, scope) pairs globally so scope room spills cleanly
        # from an ad-limited top winner to the next-best passing ad in that scope.
        ordered_candidates = sorted(bookable, key=lambda c: _rank_key(c, objective))

        allocations: List[Dict[str, Any]] = []
        remaining = budget

        for c in ordered_candidates:
            if remaining <= 0:
                break
            sid = c["scope_id"]
            rem_scope = scope_remaining.get(sid, 0.0)
            if rem_scope <= 0:
                continue

            cap = rem_scope
            ad_lim = c.get("ad_limit")
            if ad_lim and ad_lim.get("max_spend_usd") is not None:
                cap = min(cap, float(ad_lim["max_spend_usd"]))

            alloc_amt = min(remaining, cap)
            if alloc_amt <= 0:
                continue

            alloc_clean = _clean_num(alloc_amt)
            allocations.append(
                {
                    "ad_variant_id": c["ad_variant_id"],
                    "scope": {"scope_id": sid},
                    "allocation_usd": alloc_clean,
                }
            )
            remaining = round(remaining - float(alloc_clean), 2)
            scope_remaining[sid] = round(rem_scope - float(alloc_clean), 2)

        return allocations, _clean_num(max(0.0, remaining))


def _rank_key(c: Dict[str, Any], objective: str) -> Tuple[float, str, str]:
    val = float(c["primary_value"])
    if objective == "cost_per_outcome":
        score = val
    elif objective == "net_value":
        spend = float(c["spend_usd"]) or 1.0
        # Maximize net contribution per dollar of observed ad spend
        score = -(val / spend)
    elif objective == "max_confirmed_outcomes":
        score = -val
    else:
        score = val
    return (score, c["scope_id"], c["ad_variant_id"])


def _clean_num(v: float) -> float | int:
    rounded = round(float(v), 2)
    if math.isclose(rounded, round(rounded), abs_tol=1e-9):
        return int(round(rounded))
    return rounded

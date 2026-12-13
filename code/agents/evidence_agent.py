"""Evidence Agent: Computes verified primary and secondary metrics per (ad, scope) at as_of."""

from __future__ import annotations

import re
from typing import Any, Dict, List, Optional, Tuple

from tools.creative_tool import CreativeTool


PER_AD_VALUE_RE = re.compile(
    r"\$([0-9]+(?:\.[0-9]+)?)\s*(?:per\s+[\w\s-]+?\s+)?for\s+(ad_\d+)",
    re.IGNORECASE,
)


def parse_per_ad_unit_values(question: str) -> Dict[str, float]:
    out: Dict[str, float] = {}
    for amount, ad_id in PER_AD_VALUE_RE.findall(question or ""):
        out[ad_id] = float(amount)
    return out


class EvidenceAgent:
    """Evaluates deliveries, outcomes, secondary limits, and ad/scope constraints up to as_of."""

    @staticmethod
    def analyze(request: Dict[str, Any], bundle: Dict[str, Any], creative_tool: CreativeTool) -> Dict[str, Any]:
        as_of = request["as_of"]
        objective = request["objective"].strip()
        success_event = request["success_event"].strip()
        sec_metric_name = request["secondary_metric"].strip()
        sec_operator = (request["secondary_operator"] or "<=").strip()
        sec_limit = float(request["secondary_limit_pct"]) if request.get("secondary_limit_pct") not in ("", None) else None

        outcome_val_default = float(request["outcome_value_usd"]) if request.get("outcome_value_usd") not in ("", None) else 0.0
        incentive_cost = float(request["incentive_cost_usd"]) if request.get("incentive_cost_usd") not in ("", None) else 0.0
        per_ad_values = parse_per_ad_unit_values(request.get("question", ""))

        scopes_by_id = {s["scope_id"]: s for s in bundle["scopes"]}
        ads_by_id = {a["ad_id"]: a for a in bundle["ads"]}

        # Index latest outcome & secondary reports up to as_of per delivery_id
        outcomes_by_delivery: Dict[str, Dict[str, Any]] = {}
        for row in bundle["outcomes"]:
            did = row["delivery_id"]
            if row["stage"] == "outcome" and (row["event"] == success_event or not success_event):
                prev = outcomes_by_delivery.get(did)
                if prev is None or row["reported_on"] >= prev["reported_on"]:
                    outcomes_by_delivery[did] = row

        # Fallback if exact success_event string differs slightly
        if not outcomes_by_delivery:
            for row in bundle["outcomes"]:
                if row["stage"] == "outcome":
                    did = row["delivery_id"]
                    prev = outcomes_by_delivery.get(did)
                    if prev is None or row["reported_on"] >= prev["reported_on"]:
                        outcomes_by_delivery[did] = row

        sec_by_delivery: Dict[str, Dict[str, Any]] = {}
        for row in bundle["secondaries"]:
            if sec_metric_name and row["metric"] != sec_metric_name:
                continue
            did = row["delivery_id"]
            prev = sec_by_delivery.get(did)
            if prev is None or row["reported_on"] >= prev["reported_on"]:
                sec_by_delivery[did] = row

        # Index ad limits by (scope_id, ad_id) taking latest effective rule
        limits_map: Dict[Tuple[str, str], Dict[str, Any]] = {}
        for lim in bundle["ad_limits"]:
            limits_map[(lim["scope_id"], lim["ad_id"])] = lim

        # Group deliveries by (ad_id, scope_id) so pooled deliveries aggregate cleanly
        grouped: Dict[Tuple[str, str], List[Dict[str, Any]]] = {}
        for d in bundle["deliveries"]:
            grouped.setdefault((d["ad_id"], d["scope_id"]), []).append(d)

        candidates: List[Dict[str, Any]] = []
        decision_metrics: List[Dict[str, Any]] = []
        evidence_refs: List[Dict[str, str]] = []
        seen_refs: set[str] = set()

        def add_ref(source_id: str, detail: str) -> None:
            if source_id and source_id not in seen_refs:
                seen_refs.add(source_id)
                evidence_refs.append({"source_id": source_id, "detail": detail})

        # Add case & scope refs
        add_ref(
            request["case_id"],
            f"Objective {objective} for {success_event}; budget ${request['budget_usd']}, cutoff {as_of}.",
        )
        for s in bundle["scopes"]:
            cap_str = f"Spend cap ${s['max_spend_usd']:.0f}." if s["max_spend_usd"] is not None else "No spend cap."
            elig_str = "Eligible" if s["eligible"] == 1 else "Ineligible"
            add_ref(s["scope_id"], f"{elig_str} placement in {s.get('region') or s.get('country')} ({s.get('audience')}). {cap_str}")

        for (ad_id, scope_id), delivs in sorted(grouped.items(), key=lambda kv: (kv[0][1], kv[0][0])):
            scope = scopes_by_id.get(scope_id, {})
            ad = ads_by_id.get(ad_id, {})
            is_peer = ad.get("ad_source") == "peer"
            is_eligible_scope = scope.get("eligible") == 1

            total_spend = round(sum(float(d["spend_usd"]) for d in delivs), 2)
            total_impr = sum(int(d["impressions"]) for d in delivs)
            total_clicks = sum(int(d["clicks"]) for d in delivs)

            # Aggregate outcomes
            outcome_counts: List[int] = []
            outcome_pending = False
            outcome_settles_on = None
            for d in delivs:
                add_ref(
                    d["delivery_id"],
                    f"{ad_id} ran in {scope.get('region') or scope.get('country')} on {d['delivery_date']}. ${d['spend_usd']:.0f} spent, {d['impressions']} impressions, {d['clicks']} clicks.",
                )
                o = outcomes_by_delivery.get(d["delivery_id"])
                if o is None:
                    outcome_pending = True
                elif o["count"] is None or (o["settles_on"] and o["settles_on"] > as_of):
                    outcome_pending = True
                    outcome_settles_on = o.get("settles_on")
                    add_ref(o["report_id"], f"Outcome report pending; settles {o.get('settles_on')}.")
                else:
                    outcome_counts.append(int(o["count"]))
                    add_ref(
                        o["report_id"],
                        f"{scope.get('region') or scope.get('country')} qualifying outcome report for {ad_id}: {o['count']} {o['event']}.",
                    )

            total_outcomes = sum(outcome_counts) if outcome_counts and not outcome_pending else None

            # Primary metric calculation
            if outcome_pending or total_outcomes is None:
                p_status = "pending"
                p_val = None
            elif objective == "cost_per_outcome":
                if total_outcomes > 0:
                    p_val = round(total_spend / total_outcomes, 2)
                    p_status = "confirmed"
                else:
                    p_val = None
                    p_status = "unavailable"
            elif objective == "max_confirmed_outcomes":
                p_val = int(total_outcomes)
                p_status = "confirmed"
            elif objective == "net_value":
                unit_val = per_ad_values.get(ad_id, outcome_val_default)
                p_val = round(total_outcomes * (unit_val - incentive_cost) - total_spend, 2)
                p_status = "confirmed"
            else:
                p_val = round(total_spend / total_outcomes, 2) if total_outcomes > 0 else None
                p_status = "confirmed" if p_val is not None else "unavailable"

            primary_unit = "count" if objective == "max_confirmed_outcomes" else "USD"

            # Secondary metric calculation
            sec_num = 0
            sec_den = 0
            sec_pending = False
            sec_missing = False
            sec_settles_on = None
            for d in delivs:
                sr = sec_by_delivery.get(d["delivery_id"])
                if sr is None:
                    sec_missing = True
                elif sr["numerator"] is None or (sr["settles_on"] and sr["settles_on"] > as_of):
                    sec_pending = True
                    sec_settles_on = sr.get("settles_on")
                    add_ref(
                        sr["report_id"],
                        f"{sec_metric_name} is pending. Expected {sr.get('settles_on')}.",
                    )
                else:
                    sec_num += int(sr["numerator"])
                    sec_den += int(sr["denominator"] or 0)
                    add_ref(
                        sr["report_id"],
                        f"{sec_metric_name} was {sr['numerator']} of {sr['denominator']} over {sr['window_days']} days.",
                    )

            if sec_pending:
                s_status = "pending"
                s_val = None
                meets_limit = None
            elif sec_missing or sec_den == 0:
                s_status = "unavailable"
                s_val = None
                meets_limit = None
            else:
                s_val = round((sec_num / sec_den) * 100.0, 2)
                s_status = "confirmed"
                if sec_limit is not None:
                    meets_limit = (s_val <= sec_limit) if sec_operator == "<=" else (s_val >= sec_limit)
                else:
                    meets_limit = True

            lim_row = limits_map.get((scope_id, ad_id))
            if lim_row:
                add_ref(lim_row["limit_id"], f"Ad limit on {ad_id} in {scope_id}: {lim_row['reason']}")

            dm_entry: Dict[str, Any] = {
                "ad_variant_id": ad_id,
                "scope": {"scope_id": scope_id},
                "spend_usd": total_spend,
                "qualifying_outcomes": total_outcomes,
                "primary": {
                    "name": objective,
                    "value": p_val,
                    "unit": primary_unit,
                    "status": p_status,
                },
                "secondary": {
                    "name": sec_metric_name,
                    "value": s_val,
                    "unit": "percent",
                    "status": s_status,
                    "operator": sec_operator,
                    "limit": sec_limit,
                    "meets_limit": meets_limit,
                },
            }
            if is_eligible_scope and not is_peer:
                decision_metrics.append(dm_entry)

            candidates.append(
                {
                    "ad_variant_id": ad_id,
                    "scope_id": scope_id,
                    "scope": scope,
                    "ad": creative_tool.summarize_ad(ad) if ad else {"ad_id": ad_id, "ad_source": "campaign"},
                    "is_peer": is_peer,
                    "is_eligible_scope": is_eligible_scope,
                    "deliveries": delivs,
                    "delivery_ids": [d["delivery_id"] for d in delivs],
                    "spend_usd": total_spend,
                    "impressions": total_impr,
                    "clicks": total_clicks,
                    "qualifying_outcomes": total_outcomes,
                    "primary_value": p_val,
                    "primary_status": p_status,
                    "secondary_value": s_val,
                    "secondary_status": s_status,
                    "secondary_num": sec_num,
                    "secondary_den": sec_den,
                    "secondary_settles_on": sec_settles_on or outcome_settles_on,
                    "meets_limit": meets_limit,
                    "ad_limit": lim_row,
                }
            )

        return {
            "candidates": candidates,
            "decision_metrics": decision_metrics,
            "evidence_refs": evidence_refs,
        }

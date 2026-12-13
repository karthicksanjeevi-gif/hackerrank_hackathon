"""Comparison & Creative Agent: Analyzes A/B tests, video segments, creative assets, and test proposals."""

from __future__ import annotations

import re
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from tools.creative_tool import CreativeTool


ARM_COST_RE = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)\s*(?:per\s+arm|each\s+arm|for\s+each\s+arm)", re.IGNORECASE)
FEE_RE = re.compile(r"\$([0-9]+(?:\.[0-9]+)?)\s*(?:setup|creative|production|one-time)?\s*fee", re.IGNORECASE)
DAYS_RE = re.compile(r"(\d+)\s*days?\s*(?:to\s*run|delivery|plus|\+)", re.IGNORECASE)


class ComparisonAndCreativeAgent:
    """Analyzes completed A/B comparisons, inspects video/image/copy details, and builds creative/test proposals."""

    @staticmethod
    def analyze(
        request: Dict[str, Any],
        bundle: Dict[str, Any],
        evidence_summary: Dict[str, Any],
        allocations: List[Dict[str, Any]],
        unallocated_usd: float | int,
        creative_tool: CreativeTool,
    ) -> Dict[str, Any]:
        candidates = evidence_summary["candidates"]
        cand_by_delivery: Dict[str, Dict[str, Any]] = {}
        for c in candidates:
            for did in c["delivery_ids"]:
                cand_by_delivery[did] = c

        comparisons: List[Dict[str, Any]] = []
        creative_recs: List[Dict[str, Any]] = []
        extra_refs: List[Dict[str, str]] = []

        # 1. Analyze completed A/B tests available at as_of
        by_comp: Dict[str, List[Dict[str, Any]]] = {}
        for row in bundle["ab_tests"]:
            by_comp.setdefault(row["comparison_id"], []).append(row)

        for comp_id, rows in sorted(by_comp.items()):
            arms_ordered = []
            seen_arms = set()
            arm_summaries = []
            varied = []
            held_fixed = []
            for r in rows:
                arm_id = r["arm_id"]
                if arm_id not in seen_arms:
                    seen_arms.add(arm_id)
                    arms_ordered.append(arm_id)
                if r.get("changed_element") and r["changed_element"] not in varied:
                    varied.append(r["changed_element"])
                if r.get("held_fixed") and r["held_fixed"] not in held_fixed:
                    held_fixed.append(r["held_fixed"])

                c = cand_by_delivery.get(r["delivery_id"])
                if c:
                    p_str = f"${c['primary_value']}" if c["primary_value"] is not None else "pending"
                    s_str = f"{c['secondary_value']}%" if c["secondary_value"] is not None else "pending"
                    pass_str = "passed" if c["meets_limit"] is True else ("missed limit" if c["meets_limit"] is False else "pending")
                    arm_summaries.append(
                        f"{arm_id} ({c['ad_variant_id']}, {r['delivery_id']}): primary={p_str}, secondary={s_str} ({pass_str})"
                    )
            extra_refs.append({"source_id": comp_id, "detail": f"Completed comparison with arms {', '.join(arms_ordered)}."})
            comparisons.append(
                {
                    "status": "analyzed",
                    "comparison_id": comp_id,
                    "arms": arms_ordered,
                    "varied": varied[:3],
                    "held_fixed": held_fixed[:3],
                    "finding": "; ".join(arm_summaries) if arm_summaries else "Completed comparison reviewed.",
                }
            )

        # 2. Inspect video segment metrics for late-hook opportunities
        video_segs = CreativeTool.analyze_video_segments(bundle["deliveries"], bundle["video_segments"])
        segs_by_delivery: Dict[str, List[Dict[str, Any]]] = {}
        for seg in video_segs:
            segs_by_delivery.setdefault(seg["delivery_id"], []).append(seg)

        for did, segs in sorted(segs_by_delivery.items()):
            segs_sorted = sorted(segs, key=lambda x: x["start_ms"])
            if len(segs_sorted) < 2:
                continue
            opening = segs_sorted[0]
            best_later = max(segs_sorted[1:], key=lambda x: x["cta_per_100_starts"])
            if best_later["cta_per_100_starts"] > opening["cta_per_100_starts"] and best_later["cta_clicks"] > 0:
                ad_id = best_later["ad_id"]
                extra_refs.append(
                    {
                        "source_id": best_later["segment_report_id"],
                        "detail": (
                            f"Segment {best_later['timestamp_range']} had {best_later['cta_clicks']} CTA clicks "
                            f"across {best_later['playbacks_at_start']} starts ({best_later['cta_per_100_starts']} per 100), "
                            f"vs {opening['cta_per_100_starts']} per 100 in opening {opening['timestamp_range']}."
                        ),
                    }
                )
                creative_recs.append(
                    {
                        "ad_variant_id": ad_id,
                        "element": "video opening",
                        "reference": best_later["timestamp_range"],
                        "proposed_change": (
                            f"Open with the high-intent segment from {best_later['timestamp_range']} "
                            f"({best_later['cta_per_100_starts']} CTA clicks per 100 starts vs {opening['cta_per_100_starts']} at opening)."
                        ),
                        "reason": "Viewer CTA engagement peaked later in the video; moving the hook forward tests higher order completion.",
                        "source_id": best_later["segment_report_id"],
                    }
                )
                proposed_test: Dict[str, Any] = {
                    "status": "proposed",
                    "comparison_id": None,
                    "arms": ["current opening", f"cut opening with {best_later['timestamp_range']}"],
                    "varied": ["opening scene"],
                    "held_fixed": ["audience", "copy", "CTA", "offer", "placement"],
                    "decision_rule": (
                        f"Switch if the cut improves {request['objective']} and keeps "
                        f"{request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']}%."
                    ),
                }
                _attach_test_feasibility(proposed_test, request, unallocated_usd)
                comparisons.append(proposed_test)

        # 3. Inspect question for explicit test request when no video segment triggered a proposal
        q_lower = (request.get("question") or "").lower()
        if ("test" in q_lower or "a/b" in q_lower) and not any(c["status"] == "proposed" for c in comparisons):
            proposed_test = {
                "status": "proposed",
                "comparison_id": None,
                "arms": ["current control", "proposed variant"],
                "varied": ["single isolated creative or placement element"],
                "held_fixed": ["audience", "offer", "budget per arm"],
                "decision_rule": (
                    f"Adopt variant if {request['objective']} improves while keeping "
                    f"{request['secondary_metric']} {request['secondary_operator']} {request['secondary_limit_pct']}%."
                ),
            }
            _attach_test_feasibility(proposed_test, request, unallocated_usd)
            comparisons.append(proposed_test)

        return {
            "creative_recommendations": creative_recs,
            "comparisons": comparisons,
            "extra_refs": extra_refs,
            "video_segments": video_segs,
        }


def _attach_test_feasibility(
    proposed_test: Dict[str, Any],
    request: Dict[str, Any],
    unallocated_usd: float | int,
) -> None:
    question = request.get("question") or ""
    arm_match = ARM_COST_RE.search(question)
    if not arm_match:
        return
    arm_cost = float(arm_match.group(1))
    fee_match = FEE_RE.search(question)
    fee = float(fee_match.group(1)) if fee_match else 0.0
    est_cost = round(2 * arm_cost + fee, 2)
    avail = round(float(unallocated_usd), 2)
    proposed_test["estimated_cost_usd"] = int(est_cost) if est_cost.is_integer() else est_cost
    proposed_test["available_for_test_usd"] = int(avail) if avail.is_integer() else avail
    proposed_test["fits_budget"] = est_cost <= avail

    deadline = request.get("decision_deadline") or ""
    as_of = request.get("as_of") or ""
    days_match = DAYS_RE.search(question)
    if deadline and as_of and days_match:
        try:
            dt_as_of = datetime.strptime(as_of, "%Y-%m-%d")
            dt_deadline = datetime.strptime(deadline, "%Y-%m-%d")
            needed_days = int(days_match.group(1))
            proposed_test["fits_deadline"] = (dt_as_of + timedelta(days=needed_days)) <= dt_deadline
        except ValueError:
            pass

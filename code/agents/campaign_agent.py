"""Main Campaign Agent orchestrating tools, analytics, creative analysis, and optional Gemini reasoning."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List

from config import CampaignConfig
from tools import BriefTool, CreativeTool, EvidenceTool

from .budget_planner import BudgetPlanner
from .comparison_and_creative_agent import ComparisonAndCreativeAgent
from .evidence_agent import EvidenceAgent
from .llm_client import GeminiClient


class CampaignAgent:
    """Multi-step marketing campaign optimization agent."""

    def __init__(self, config: CampaignConfig, use_llm: bool = True) -> None:
        self.config = config
        self.brief_tool = BriefTool(config.campaign_briefs_dir)
        self.evidence_tool = EvidenceTool(config.dataset_dir)
        self.creative_tool = CreativeTool(config.media_dir)
        self.llm = GeminiClient(model=config.gemini_model) if use_llm else None

    def close(self) -> None:
        self.evidence_tool.close()

    def process_request(self, request: Dict[str, Any]) -> Dict[str, Any]:
        case_id = request["case_id"]
        campaign_id = request["campaign_id"]
        as_of = request["as_of"]

        brief = self.brief_tool.get_brief(campaign_id)
        bundle = self.evidence_tool.get_case_bundle(case_id=case_id, campaign_id=campaign_id, as_of=as_of)

        evidence_summary = EvidenceAgent.analyze(request, bundle, self.creative_tool)
        allocations, unallocated_usd = BudgetPlanner.plan(request, evidence_summary["candidates"])
        comp_creative = ComparisonAndCreativeAgent.analyze(
            request=request,
            bundle=bundle,
            evidence_summary=evidence_summary,
            allocations=allocations,
            unallocated_usd=unallocated_usd,
            creative_tool=self.creative_tool,
        )

        # Merge evidence references cleanly
        all_refs = list(evidence_summary["evidence_refs"])
        seen_ids = {r["source_id"] for r in all_refs}
        for ref in comp_creative["extra_refs"]:
            if ref["source_id"] not in seen_ids:
                seen_ids.add(ref["source_id"])
                all_refs.append(ref)

        creative_recs = comp_creative["creative_recommendations"]
        comparisons = comp_creative["comparisons"]
        rationale = _build_deterministic_rationale(
            request=request,
            candidates=evidence_summary["candidates"],
            allocations=allocations,
            unallocated_usd=unallocated_usd,
            comparisons=comparisons,
            creative_recs=creative_recs,
        )

        # Optional Gemini multimodal & qualitative synthesis when GEMINI_API_KEY is configured
        used_llm = False
        if self.llm and self.llm.enabled:
            image_paths = [
                Path(c["ad"]["media_path"])
                for c in evidence_summary["candidates"]
                if c["ad"].get("media_kind") == "image" and c["ad"].get("media_exists")
            ]
            prompt = _build_llm_prompt(
                request=request,
                brief=brief,
                allocations=allocations,
                unallocated_usd=unallocated_usd,
                decision_metrics=evidence_summary["decision_metrics"],
                creative_recs=creative_recs,
                comparisons=comparisons,
            )
            llm_out = self.llm.refine_campaign_plan(prompt, image_paths=image_paths)
            if isinstance(llm_out, dict):
                used_llm = True
                if isinstance(llm_out.get("rationale"), str) and llm_out["rationale"].strip():
                    rationale = llm_out["rationale"].strip()
                if isinstance(llm_out.get("creative_recommendations"), list) and llm_out["creative_recommendations"]:
                    creative_recs = llm_out["creative_recommendations"]

        record = {
            "case_id": case_id,
            "allocations_json": json.dumps(allocations, separators=(",", ":")),
            "unallocated_budget_usd": str(unallocated_usd),
            "decision_metrics_json": json.dumps(evidence_summary["decision_metrics"], separators=(",", ":")),
            "creative_recommendations_json": json.dumps(creative_recs, separators=(",", ":")),
            "comparisons_json": json.dumps(comparisons, separators=(",", ":")),
            "evidence_refs_json": json.dumps(all_refs, separators=(",", ":")),
            "rationale": rationale,
        }

        trace = {
            "case_id": case_id,
            "campaign_id": campaign_id,
            "as_of": as_of,
            "decision_deadline": request.get("decision_deadline", ""),
            "budget_usd": request.get("budget_usd", ""),
            "tools_called": [
                "BriefTool.get_brief",
                "EvidenceTool.get_case_bundle",
                "EvidenceAgent.analyze",
                "BudgetPlanner.plan",
                "ComparisonAndCreativeAgent.analyze",
            ] + (["GeminiClient.refine_campaign_plan"] if used_llm else []),
            "scopes_found": len(bundle["scopes"]),
            "deliveries_found": len(bundle["deliveries"]),
            "allocations": allocations,
            "unallocated_budget_usd": unallocated_usd,
        }
        return {"record": record, "trace": trace}


def _build_deterministic_rationale(
    request: Dict[str, Any],
    candidates: List[Dict[str, Any]],
    allocations: List[Dict[str, Any]],
    unallocated_usd: float | int,
    comparisons: List[Dict[str, Any]],
    creative_recs: List[Dict[str, Any]],
) -> str:
    parts: List[str] = []
    deadline = request.get("decision_deadline", "")

    if allocations:
        funded = ", ".join(f"{a['ad_variant_id']} in {a['scope']['scope_id']} (${a['allocation_usd']})" for a in allocations)
        parts.append(f"Fund {funded}.")
    else:
        parts.append("Hold spend today; no eligible placement has confirmed results meeting the secondary limit.")

    failed = [
        c for c in candidates
        if c["is_eligible_scope"] and not c["is_peer"] and c["meets_limit"] is False
    ]
    if failed:
        f = failed[0]
        parts.append(
            f"{f['ad_variant_id']} in {f['scope_id']} missed the {request['secondary_limit_pct']}% limit at {f['secondary_value']}%."
        )

    pending = [
        c for c in candidates
        if c["is_eligible_scope"] and not c["is_peer"] and c["secondary_status"] == "pending"
    ]
    if pending:
        p = pending[0]
        settle_note = f" (settles {p['secondary_settles_on']})" if p.get("secondary_settles_on") else ""
        if deadline and p.get("secondary_settles_on") and p["secondary_settles_on"] > deadline:
            parts.append(f"{p['ad_variant_id']} in {p['scope_id']} is pending{settle_note}, after the {deadline} deadline.")
        else:
            parts.append(f"Revisit {p['ad_variant_id']} in {p['scope_id']} once its pending report lands{settle_note}.")

    if float(unallocated_usd) > 0 and allocations:
        parts.append(f"Leave ${unallocated_usd} unallocated due to scope/ad limits or unconfirmed placements.")

    if creative_recs:
        cr = creative_recs[0]
        parts.append(f"Next test: update {cr['ad_variant_id']} ({cr.get('reference') or cr['element']}).")

    return " ".join(parts)


def _build_llm_prompt(
    request: Dict[str, Any],
    brief: Dict[str, Any] | None,
    allocations: List[Dict[str, Any]],
    unallocated_usd: float | int,
    decision_metrics: List[Dict[str, Any]],
    creative_recs: List[Dict[str, Any]],
    comparisons: List[Dict[str, Any]],
) -> str:
    return (
        "You are a marketing analytics agent. Produce a concise JSON object with keys "
        "`rationale` (2-4 crisp sentences grounded only in the facts below) and "
        "`creative_recommendations` (keep or refine the creative recommendations list, preserving exact timestamps/IDs).\n"
        f"Question: {request['question']}\n"
        f"Campaign Brief: {(brief or {}).get('title', '')}\n"
        f"Budget: ${request['budget_usd']}, Unallocated: ${unallocated_usd}, Cutoff: {request['as_of']}, Deadline: {request['decision_deadline']}\n"
        f"Allocations: {json.dumps(allocations)}\n"
        f"Decision Metrics: {json.dumps(decision_metrics[:8])}\n"
        f"Creative Recs: {json.dumps(creative_recs)}\n"
        f"Comparisons: {json.dumps(comparisons)}\n"
    )

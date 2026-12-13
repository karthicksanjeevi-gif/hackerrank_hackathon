"""Full evaluator for HackerRank Orchestrate December 2026: Are the Campaigns Working?"""

from __future__ import annotations

import argparse
import csv
import json
import math
import sqlite3
import sys
from pathlib import Path
from typing import Any, Dict, List

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from config import CampaignConfig, OUTPUT_HEADER


def evaluate_run(
    config: CampaignConfig,
    output_path: Path,
    requests_path: Path,
    expected_rows: int = 500,
) -> Dict[str, Any]:
    errors: List[str] = []
    if not output_path.exists():
        return {"valid": False, "errors": [f"Missing output file: {output_path}"], "verdicts": []}

    with open(requests_path, "r", encoding="utf-8-sig", newline="") as f:
        req_rows = list(csv.DictReader(f))
    req_by_id = {r["case_id"]: r for r in req_rows}

    with open(output_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.reader(f)
        header = next(reader, None)
        if header != OUTPUT_HEADER:
            errors.append(f"Invalid CSV header: {header}")
        out_dicts = [dict(zip(OUTPUT_HEADER, row)) for row in reader if len(row) == len(OUTPUT_HEADER)]

    if len(out_dicts) != expected_rows:
        errors.append(f"Expected {expected_rows} rows, found {len(out_dicts)}")

    scopes_conn = sqlite3.connect(f"file:{config.db_path('case_scopes.sqlite')}?mode=ro", uri=True)
    scopes_conn.row_factory = sqlite3.Row

    traces_by_id: Dict[str, Dict[str, Any]] = {}
    if config.traces_path.exists():
        for line in config.traces_path.read_text(encoding="utf-8").splitlines():
            if line.strip():
                tr = json.loads(line)
                traces_by_id[tr["case_id"]] = tr

    verdicts: List[Dict[str, Any]] = []
    passed_cases = 0

    for row in out_dicts:
        cid = row["case_id"]
        req = req_by_id.get(cid)
        if not req:
            errors.append(f"Unexpected case_id in output: {cid}")
            continue

        case_issues: List[str] = []
        try:
            allocs = json.loads(row["allocations_json"])
            dms = json.loads(row["decision_metrics_json"])
            creatives = json.loads(row["creative_recommendations_json"])
            comps = json.loads(row["comparisons_json"])
            refs = json.loads(row["evidence_refs_json"])
        except json.JSONDecodeError as exc:
            case_issues.append(f"Invalid JSON field: {exc}")
            allocs, dms, creatives, comps, refs = [], [], [], [], []

        for label, arr in (
            ("allocations_json", allocs),
            ("decision_metrics_json", dms),
            ("creative_recommendations_json", creatives),
            ("comparisons_json", comps),
            ("evidence_refs_json", refs),
        ):
            if not isinstance(arr, list):
                case_issues.append(f"{label} must be a JSON array")

        # 1. Evidence check
        evidence_ok = len(refs) > 0 and all("source_id" in r and "detail" in r for r in refs)
        if cid in traces_by_id and traces_by_id[cid].get("scopes_found", 0) == 0:
            evidence_ok = False
        if not evidence_ok:
            case_issues.append("Missing evidence citations or retrieved scopes")

        # 2. Reasoning check
        reasoning_ok = bool(row["rationale"].strip()) and isinstance(dms, list)
        dm_lookup = {(d.get("ad_variant_id"), (d.get("scope") or {}).get("scope_id")): d for d in dms if isinstance(d, dict)}
        if not reasoning_ok:
            case_issues.append("Missing rationale or decision_metrics_json")

        # 3. Decision check: budget reconciliation, scope eligibility, secondary limit compliance
        budget = float(req.get("budget_usd") or 0.0)
        unalloc = float(row["unallocated_budget_usd"] or 0.0)
        alloc_sum = sum(float(a.get("allocation_usd") or 0.0) for a in allocs)
        if not math.isclose(alloc_sum + unalloc, budget, abs_tol=0.05):
            case_issues.append(f"Budget mismatch: alloc({alloc_sum}) + unalloc({unalloc}) != {budget}")

        scope_rows = {
            r["scope_id"]: dict(r)
            for r in scopes_conn.execute("SELECT * FROM case_scopes WHERE case_id=?", (cid,)).fetchall()
        }
        scope_spend: Dict[str, float] = {}
        for a in allocs:
            ad_id = a.get("ad_variant_id")
            sid = (a.get("scope") or {}).get("scope_id")
            amt = float(a.get("allocation_usd") or 0.0)
            scope_spend[sid] = scope_spend.get(sid, 0.0) + amt

            srow = scope_rows.get(sid)
            if not srow or srow["eligible"] != 1:
                case_issues.append(f"Ineligible scope allocated: {sid}")
            elif srow["max_spend_usd"] is not None and scope_spend[sid] > float(srow["max_spend_usd"]) + 0.01:
                case_issues.append(f"Scope cap exceeded on {sid}: {scope_spend[sid]} > {srow['max_spend_usd']}")

            dm = dm_lookup.get((ad_id, sid))
            if not dm:
                case_issues.append(f"Funded placement ({ad_id}, {sid}) missing from decision_metrics_json")
            else:
                sec = dm.get("secondary") or {}
                if sec.get("meets_limit") is not True:
                    case_issues.append(f"Funded ({ad_id}, {sid}) does not satisfy secondary limit")

        decision_ok = len(case_issues) == 0
        verdict = "PASS" if (evidence_ok and reasoning_ok and decision_ok) else "FAIL"
        if verdict == "PASS":
            passed_cases += 1
        else:
            errors.extend(f"{cid}: {iss}" for iss in case_issues)

        verdicts.append(
            {
                "case_id": cid,
                "verdict": verdict,
                "evidence_ok": evidence_ok,
                "reasoning_ok": reasoning_ok,
                "decision_ok": decision_ok,
                "alloc_usd": round(alloc_sum, 2),
                "unallocated_usd": round(unalloc, 2),
                "notes": "; ".join(case_issues) if case_issues else "All evidence, constraint, and budget checks passed.",
            }
        )

    scopes_conn.close()
    return {
        "valid": len(errors) == 0 and len(out_dicts) == expected_rows,
        "total_cases": len(out_dicts),
        "passed_cases": passed_cases,
        "pass_rate": round(passed_cases / max(1, len(out_dicts)), 4),
        "errors": errors,
        "verdicts": verdicts,
    }


def compare_sample_allocations(config: CampaignConfig, pred_path: Path) -> Dict[str, Any]:
    if not pred_path.exists() or not config.sample_output_path.exists():
        return {"available": False}

    with open(pred_path, "r", encoding="utf-8-sig", newline="") as f:
        preds = {r["case_id"]: r for r in csv.DictReader(f)}
    with open(config.sample_output_path, "r", encoding="utf-8-sig", newline="") as f:
        truths = {r["case_id"]: r for r in csv.DictReader(f)}

    exact_alloc = 0
    unalloc_match = 0
    mismatches = []
    for cid, t in truths.items():
        p = preds.get(cid)
        if not p:
            mismatches.append({"case_id": cid, "reason": "missing"})
            continue
        t_alloc = sorted(
            [(a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in json.loads(t["allocations_json"])]
        )
        p_alloc = sorted(
            [(a["ad_variant_id"], a["scope"]["scope_id"], round(float(a["allocation_usd"]), 2)) for a in json.loads(p["allocations_json"])]
        )
        if t_alloc == p_alloc:
            exact_alloc += 1
        else:
            mismatches.append({"case_id": cid, "expected": t_alloc, "predicted": p_alloc})
        if math.isclose(float(t["unallocated_budget_usd"]), float(p["unallocated_budget_usd"]), abs_tol=0.05):
            unalloc_match += 1

    total = max(1, len(truths))
    return {
        "available": True,
        "sample_cases": len(truths),
        "allocation_exact_match_rate": round(exact_alloc / total, 4),
        "unallocated_match_rate": round(unalloc_match / total, 4),
        "mismatches": mismatches,
    }


def write_evaluation_md(path: Path, eval_res: Dict[str, Any], sample_cmp: Dict[str, Any]) -> None:
    lines = [
        "# Campaign Optimization Agent – Evaluation Report",
        "",
        "## Summary",
        f"- **Valid Submission Structure**: {eval_res['valid']}",
        f"- **Total Scored Cases**: {eval_res.get('total_cases', 0)}",
        f"- **Cases Passed**: {eval_res.get('passed_cases', 0)} ({eval_res.get('pass_rate', 0.0) * 100:.2f}%)",
        "",
    ]
    if sample_cmp.get("available"):
        lines.extend(
            [
                "## Sample Benchmark (37 Sample Requests)",
                f"- **Allocation Exact Match Rate**: {sample_cmp['allocation_exact_match_rate'] * 100:.2f}%",
                f"- **Unallocated Budget Match Rate**: {sample_cmp['unallocated_match_rate'] * 100:.2f}%",
                "",
            ]
        )

    lines.extend(
        [
            "## Per-Case Verdicts",
            "| case_id | Verdict | Evidence | Reasoning | Decision | Allocated (USD) | Unallocated (USD) | Notes |",
            "|---|---|---|---|---|---:|---:|---|",
        ]
    )
    for v in eval_res.get("verdicts", []):
        lines.append(
            f"| {v['case_id']} | {v['verdict']} | {'PASS' if v['evidence_ok'] else 'FAIL'} | "
            f"{'PASS' if v['reasoning_ok'] else 'FAIL'} | {'PASS' if v['decision_ok'] else 'FAIL'} | "
            f"{v['alloc_usd']} | {v['unallocated_usd']} | {v['notes']} |"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Evaluate Campaign Agent output.csv")
    parser.add_argument("--sample", action="store_true", help="Evaluate sample_predicted.csv (37 cases)")
    parser.add_argument("--json", action="store_true", help="Print JSON report")
    args = parser.parse_args()

    config = CampaignConfig(root_dir=CODE_DIR.parent)
    out_path = config.sample_predicted_path if args.sample else config.output_path
    req_path = config.sample_marketing_requests_path if args.sample else config.marketing_requests_path
    expected = 37 if args.sample else 500

    eval_res = evaluate_run(config, out_path, req_path, expected_rows=expected)
    sample_cmp = compare_sample_allocations(config, config.sample_predicted_path)

    if not args.sample:
        write_evaluation_md(config.evaluation_md_path, eval_res, sample_cmp)

    if args.json:
        # Omit huge verdict list in compact API summary unless needed
        summary = {k: v for k, v in eval_res.items() if k != "verdicts"}
        summary["verdict_count"] = len(eval_res.get("verdicts", []))
        print(json.dumps({"evaluation": summary, "sample_comparison": sample_cmp}, indent=2))
    else:
        print(
            f"Valid: {eval_res['valid']} | Cases: {eval_res.get('total_cases', 0)} | "
            f"Passed: {eval_res.get('passed_cases', 0)} ({eval_res.get('pass_rate', 0)*100:.2f}%)"
        )
        if sample_cmp.get("available"):
            print(
                f"Sample Allocation Exact Match: {sample_cmp['allocation_exact_match_rate']*100:.2f}% | "
                f"Mismatches: {len(sample_cmp['mismatches'])}"
            )
    return 0 if eval_res["valid"] else 1


if __name__ == "__main__":
    raise SystemExit(main())

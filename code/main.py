"""CLI runner for HackerRank Orchestrate December 2026: Are the Campaigns Working?"""

from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agents.campaign_agent import CampaignAgent
from config import CampaignConfig, OUTPUT_HEADER


def main() -> int:
    parser = argparse.ArgumentParser(description="Run Marketing Campaign Budget & Creative Agent")
    parser.add_argument("--root", type=str, default=None, help="Repository root path")
    parser.add_argument("--sample", action="store_true", help="Run on dataset/sample_marketing_requests.csv")
    parser.add_argument("--limit", type=int, default=None, help="Optional limit on number of requests")
    parser.add_argument("--no-llm", action="store_true", help="Skip Gemini API even if GEMINI_API_KEY is set")
    args = parser.parse_args()

    config = CampaignConfig(root_dir=Path(args.root) if args.root else CODE_DIR.parent)
    req_path = config.sample_marketing_requests_path if args.sample else config.marketing_requests_path
    out_path = config.sample_predicted_path if args.sample else config.output_path

    if not req_path.exists():
        print(f"ERROR: Request file not found: {req_path}", file=sys.stderr)
        return 2

    with open(req_path, "r", encoding="utf-8-sig", newline="") as f:
        requests = list(csv.DictReader(f))

    if args.limit is not None:
        requests = requests[: max(0, args.limit)]

    agent = CampaignAgent(config=config, use_llm=not args.no_llm)
    records = []
    traces = []
    try:
        for req in requests:
            res = agent.process_request(req)
            records.append(res["record"])
            traces.append(res["trace"])
    finally:
        agent.close()

    with open(out_path, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=OUTPUT_HEADER)
        writer.writeheader()
        writer.writerows(records)

    config.traces_path.parent.mkdir(parents=True, exist_ok=True)
    with open(config.traces_path, "w", encoding="utf-8") as f:
        for tr in traces:
            f.write(json.dumps(tr) + "\n")

    if agent.llm is not None:
        agent.llm.tracker.total_requests = len(requests)
        config.usage_report_path.write_text(agent.llm.tracker.render_markdown(), encoding="utf-8")
    else:
        from agents.llm_client import ModelUsageTracker

        tracker = ModelUsageTracker(total_requests=len(requests))
        config.usage_report_path.write_text(tracker.render_markdown(), encoding="utf-8")

    print(f"Processed {len(records)} requests -> {out_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Integration tests verifying Campaign Agent against sample dataset and constraints."""

from __future__ import annotations

import csv
import json
import sys
import unittest
from pathlib import Path

CODE_DIR = Path(__file__).resolve().parent.parent
if str(CODE_DIR) not in sys.path:
    sys.path.insert(0, str(CODE_DIR))

from agents.campaign_agent import CampaignAgent
from config import CampaignConfig, OUTPUT_HEADER
from evaluation.evaluate import compare_sample_allocations, evaluate_run


class CampaignAgentTest(unittest.TestCase):
    def test_sample_37_cases(self) -> None:
        config = CampaignConfig(root_dir=CODE_DIR.parent)
        self.assertTrue(config.sample_marketing_requests_path.exists())

        with open(config.sample_marketing_requests_path, "r", encoding="utf-8-sig", newline="") as f:
            requests = list(csv.DictReader(f))
        self.assertEqual(len(requests), 37)

        agent = CampaignAgent(config=config, use_llm=False)
        records = []
        try:
            for req in requests:
                records.append(agent.process_request(req)["record"])
        finally:
            agent.close()

        with open(config.sample_predicted_path, "w", encoding="utf-8", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=OUTPUT_HEADER)
            writer.writeheader()
            writer.writerows(records)

        eval_res = evaluate_run(
            config=config,
            output_path=config.sample_predicted_path,
            requests_path=config.sample_marketing_requests_path,
            expected_rows=37,
        )
        self.assertTrue(eval_res["valid"], eval_res["errors"][:10])
        cmp_res = compare_sample_allocations(config, config.sample_predicted_path)
        self.assertTrue(cmp_res["available"])
        self.assertGreaterEqual(cmp_res["allocation_exact_match_rate"], 0.5)


if __name__ == "__main__":
    unittest.main()

"""Configuration and paths for HackerRank Orchestrate December 2026: Are the Campaigns Working?"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path


OUTPUT_HEADER = [
    "case_id",
    "allocations_json",
    "unallocated_budget_usd",
    "decision_metrics_json",
    "creative_recommendations_json",
    "comparisons_json",
    "evidence_refs_json",
    "rationale",
]

DEFAULT_GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4-hydrogen")

# Approximate public list rates (USD per 1M tokens) if Gemini API is invoked
MODEL_PRICING_PER_1M = {
    "gemini-4-hydrogen": {"input": 0.15, "output": 0.60},
    "gemini-4-neon": {"input": 1.25, "output": 5.00},
    "gemini-3.5-flash-lite": {"input": 0.075, "output": 0.30},
}


@dataclass
class CampaignConfig:
    root_dir: Path = field(default_factory=lambda: Path(__file__).resolve().parent.parent)
    gemini_model: str = DEFAULT_GEMINI_MODEL

    def __post_init__(self) -> None:
        self.root_dir = Path(self.root_dir).resolve()

    @property
    def dataset_dir(self) -> Path:
        return self.root_dir / "dataset"

    @property
    def media_dir(self) -> Path:
        return self.dataset_dir / "media"

    @property
    def campaign_briefs_dir(self) -> Path:
        return self.dataset_dir / "campaign_briefs"

    @property
    def marketing_requests_path(self) -> Path:
        return self.dataset_dir / "marketing_requests.csv"

    @property
    def sample_marketing_requests_path(self) -> Path:
        return self.dataset_dir / "sample_marketing_requests.csv"

    @property
    def sample_output_path(self) -> Path:
        return self.dataset_dir / "sample_output.csv"

    @property
    def output_path(self) -> Path:
        return self.root_dir / "output.csv"

    @property
    def sample_predicted_path(self) -> Path:
        return self.root_dir / "sample_predicted.csv"

    @property
    def evaluation_md_path(self) -> Path:
        return self.root_dir / "code" / "evaluation" / "evaluation.md"

    @property
    def usage_report_path(self) -> Path:
        return self.root_dir / "code" / "evaluation" / "usage_report.md"

    @property
    def traces_path(self) -> Path:
        return self.root_dir / "code" / "evaluation" / "traces.jsonl"

    def db_path(self, name: str) -> Path:
        return self.dataset_dir / name

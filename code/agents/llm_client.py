"""Gemini API client and usage tracker for Campaign Agent (server-side / CLI only)."""

from __future__ import annotations

import base64
import json
import os
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional

from config import DEFAULT_GEMINI_MODEL, MODEL_PRICING_PER_1M


@dataclass
class ModelUsageTracker:
    model_provider: str = "Google Gemini"
    model_name: str = DEFAULT_GEMINI_MODEL
    api_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    errors: int = 0
    total_requests: int = 0
    used_llm: bool = False

    def record(self, usage_meta: Dict[str, Any]) -> None:
        self.used_llm = True
        self.api_calls += 1
        self.input_tokens += int(usage_meta.get("promptTokenCount") or 0)
        self.output_tokens += int(usage_meta.get("candidatesTokenCount") or 0)

    @property
    def total_tokens(self) -> int:
        return self.input_tokens + self.output_tokens

    def estimated_cost_usd(self) -> float:
        rates = MODEL_PRICING_PER_1M.get(self.model_name, {"input": 0.15, "output": 0.60})
        return round(
            (self.input_tokens / 1_000_000.0) * rates["input"]
            + (self.output_tokens / 1_000_000.0) * rates["output"],
            6,
        )

    def render_markdown(self) -> str:
        reqs = max(1, self.total_requests)
        if not self.used_llm:
            return "\n".join(
                [
                    "# Token Usage and Cost Analysis",
                    "",
                    "- **Model Provider**: None (offline deterministic execution — `GEMINI_API_KEY` not configured in environment)",
                    f"- **Configured Model**: `{self.model_name}` (used automatically when `GEMINI_API_KEY` is provided)",
                    "- **Number of Model Calls**: 0",
                    "- **Input Tokens**: 0",
                    "- **Output Tokens**: 0",
                    "- **Total Tokens**: 0",
                    f"- **Requests Processed**: {self.total_requests}",
                    "- **Average Tokens per Request**: 0.00",
                    "- **Estimated Total Cost (USD)**: $0.000000",
                    "- **Estimated Cost per Request (USD)**: $0.000000",
                    "",
                ]
            )

        avg_tokens = self.total_tokens / reqs
        total_cost = self.estimated_cost_usd()
        avg_cost = total_cost / reqs
        return "\n".join(
            [
                "# Token Usage and Cost Analysis",
                "",
                "## Overall Summary",
                f"- **Model Provider**: {self.model_provider}",
                f"- **Model Name**: `{self.model_name}`",
                f"- **Number of Model Calls**: {self.api_calls}",
                f"- **Input Tokens**: {self.input_tokens}",
                f"- **Output Tokens**: {self.output_tokens}",
                f"- **Total Tokens**: {self.total_tokens}",
                f"- **Requests Processed**: {self.total_requests}",
                f"- **Average Tokens per Request**: {avg_tokens:.2f}",
                f"- **Estimated Total Cost (USD)**: ${total_cost:.6f}",
                f"- **Estimated Cost per Request (USD)**: ${avg_cost:.6f}",
                f"- **API Errors**: {self.errors}",
                "",
                "## Per-Model Breakdown",
                "| Provider | Model | Calls | Input Tokens | Output Tokens | Total Tokens | Est. Cost (USD) |",
                "|---|---|---:|---:|---:|---:|---:|",
                f"| {self.model_provider} | `{self.model_name}` | {self.api_calls} | {self.input_tokens} | {self.output_tokens} | {self.total_tokens} | ${total_cost:.6f} |",
                "",
            ]
        )


class GeminiClient:
    """Lightweight Gemini REST client supporting text + multimodal creative inspection."""

    def __init__(self, model: str = DEFAULT_GEMINI_MODEL) -> None:
        self.model = model
        self.api_key = os.getenv("GEMINI_API_KEY", "").strip()
        self.tracker = ModelUsageTracker(model_name=model)

    @property
    def enabled(self) -> bool:
        return bool(self.api_key)

    def refine_campaign_plan(
        self,
        prompt: str,
        image_paths: Optional[List[Path]] = None,
        max_retries: int = 2,
    ) -> Optional[Dict[str, Any]]:
        if not self.enabled:
            return None

        parts: List[Dict[str, Any]] = [{"text": prompt}]
        for img_path in (image_paths or [])[:2]:
            if img_path.exists() and img_path.is_file() and img_path.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}:
                mime = "image/png" if img_path.suffix.lower() == ".png" else "image/jpeg"
                b64 = base64.b64encode(img_path.read_bytes()).decode("ascii")
                parts.append({"inline_data": {"mime_type": mime, "data": b64}})

        url = f"https://generativelanguage.googleapis.com/v1beta/models/{self.model}:generateContent"
        body = json.dumps(
            {
                "contents": [{"parts": parts}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                },
            }
        ).encode("utf-8")

        for attempt in range(max_retries + 1):
            req = urllib.request.Request(
                url,
                data=body,
                method="POST",
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self.api_key,
                    "User-Agent": "aistudio-build",
                },
            )
            try:
                with urllib.request.urlopen(req, timeout=25) as resp:
                    payload = json.loads(resp.read().decode("utf-8"))
                    usage = payload.get("usageMetadata", {})
                    self.tracker.record(usage)
                    candidates = payload.get("candidates") or []
                    if not candidates:
                        return None
                    text = candidates[0].get("content", {}).get("parts", [{}])[0].get("text", "")
                    return json.loads(text) if text else None
            except (urllib.error.HTTPError, urllib.error.URLError, json.JSONDecodeError, TimeoutError):
                self.tracker.errors += 1
                if attempt < max_retries:
                    time.sleep(1.0 * (2**attempt))
                    continue
                return None
        return None

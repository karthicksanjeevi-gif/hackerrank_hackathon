# HackerRank Orchestrate · December 2026 — Are the Campaigns Working?

AI-powered multi-agent campaign budget, A/B comparison, and creative recommendation system for the December 2026 HackerRank Orchestrate challenge.

## Architecture (`code/`)

- **`code/tools/brief_tool.py`**: Loads and indexes client campaign briefs from `dataset/campaign_briefs/`.
- **`code/tools/evidence_tool.py`**: Queries all 8 SQLite databases (`case_scopes.sqlite`, `ad_limits.sqlite`, `ads.sqlite`, `delivery_report.sqlite`, `outcome_reports.sqlite`, `secondary_reports.sqlite`, `ab_tests.sqlite`, `video_segment_metrics.sqlite`) with strict `as_of` cutoff enforcement.
- **`code/tools/creative_tool.py`**: Inspects ad copy, CTA labels, `dataset/media/` image/video assets, and timestamped video segment engagement metrics.
- **`code/agents/evidence_agent.py`**: Computes `confirmed`, `pending`, and `unavailable` primary (`cost_per_outcome`, `max_confirmed_outcomes`, `net_value`) and secondary limit checks.
- **`code/agents/budget_planner.py`**: Allocates remaining budget across eligible, confirmed, secondary-limit-passing `(ad_variant_id, scope_id)` pairs while honoring scope spend caps and `ad_limits` (with multi-ad spillover per scope).
- **`code/agents/comparison_and_creative_agent.py`**: Analyzes completed `ab_tests` and video segment hooks, proposing follow-up A/B tests with budget and deadline feasibility checks.
- **`code/agents/llm_client.py` & `campaign_agent.py`**: Orchestrates tool calls and optional Gemini multimodal/LLM synthesis (`gemini-4-hydrogen` when `GEMINI_API_KEY` is configured), tracking tokens and cost in `code/evaluation/usage_report.md`.
- **`code/evaluation/evaluate.py`**: Validates every scored request across Evidence, Reasoning, and Decision checks, writing per-case verdicts to `code/evaluation/evaluation.md` and benchmarking against `dataset/sample_output.csv`.

## Setup & Reproduction

```bash
# 1. Run unit & 37-sample integration tests
python3 -m unittest discover -s code/tests -v

# 2. Run on 37 sample requests and benchmark against dataset/sample_output.csv
python3 code/main.py --sample
python3 code/evaluation/evaluate.py --sample --json

# 3. Run all 500 scored requests -> output.csv
python3 code/main.py

# 4. Evaluate all 500 scored cases -> code/evaluation/evaluation.md
python3 code/evaluation/evaluate.py --json

# 5. Package submission artifacts (code.zip and chat_transcript.zip)
python3 code/package_submission.py
```

On Windows PowerShell, substitute `python` for `python3`.

## How Comparisons & Determinism Work
- Completed A/B tests (`reported_on <= as_of`) are evaluated by linking `ab_tests.delivery_id` to delivery outcomes and secondary reports, preserving `varied` and `held_fixed` attributes.
- Numeric metrics, secondary limit enforcement, and budget allocations are computed deterministically from SQLite evidence at `as_of`, ensuring reproducible allocations and strict constraint compliance. When `GEMINI_API_KEY` is set, Gemini (`gemini-4-hydrogen`) enriches multimodal creative inspection and executive rationales without violating numeric constraints.

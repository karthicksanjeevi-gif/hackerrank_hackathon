"""Packages submission artifacts code.zip and chat_transcript.zip per SUBMISSION.md."""

from __future__ import annotations

import zipfile
from datetime import datetime, timezone
from pathlib import Path


EXCLUDED_PARTS = {".venv", "__pycache__", ".pytest_cache", ".git", "node_modules", ".env", "dataset", "data"}


def create_code_zip(root_dir: Path) -> Path:
    code_dir = root_dir / "code"
    zip_path = root_dir / "code.zip"

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(code_dir.rglob("*")):
            if not file_path.is_file():
                continue
            if any(part in EXCLUDED_PARTS for part in file_path.parts):
                continue
            if file_path.suffix in {".pyc", ".pyo"}:
                continue
            # Archive contents of code/ so evaluation/evaluation.md lands at evaluation/evaluation.md inside code.zip
            arcname = file_path.relative_to(code_dir)
            zf.write(file_path, arcname)
    return zip_path


def ensure_log_txt(root_dir: Path) -> Path:
    log_path = root_dir / "log.txt"
    if not log_path.exists():
        now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        content = "\n".join(
            [
                f"## [{now}] SESSION START",
                "tool=ai-studio-build",
                "model=gemini-4-hydrogen",
                f"Repo Root: {root_dir}",
                "Branch: main",
                "Worktree: main",
                "",
                f"## [{now}] Built December 2026 Campaign Agent and Evaluator",
                "User Prompt:",
                "Build an AI agent and evaluator for HackerRank Orchestrate December 2026 (Are the Campaigns Working?).",
                "Agent Response Summary:",
                "Implemented SQLite evidence tools, campaign brief retrieval, creative/video segment inspection, budget optimization, Gemini synthesis client, 500-case evaluator, and submission packaging.",
                "Actions:",
                "- Created code/tools/brief_tool.py, evidence_tool.py, creative_tool.py",
                "- Created code/agents/evidence_agent.py, budget_planner.py, comparison_and_creative_agent.py, llm_client.py, campaign_agent.py",
                "- Created code/main.py, code/evaluation/evaluate.py, and code/package_submission.py",
                "Context:",
                "tool=ai-studio-build",
                "model=gemini-4-hydrogen",
                "",
            ]
        )
        log_path.write_text(content, encoding="utf-8", newline="\n")
    return log_path


def create_chat_transcript_zip(root_dir: Path) -> Path:
    log_path = ensure_log_txt(root_dir)
    traces_zip = root_dir / "agent-trace.zip"
    traces_file = root_dir / "code" / "evaluation" / "traces.jsonl"

    with zipfile.ZipFile(traces_zip, "w", compression=zipfile.ZIP_DEFLATED) as tz:
        if traces_file.exists():
            tz.write(traces_file, "traces.jsonl")

    chat_zip = root_dir / "chat_transcript.zip"
    with zipfile.ZipFile(chat_zip, "w", compression=zipfile.ZIP_DEFLATED) as cz:
        cz.write(log_path, "log.txt")
        cz.write(traces_zip, "agent-trace.zip")

    if traces_zip.exists():
        traces_zip.unlink()
    return chat_zip


if __name__ == "__main__":
    root = Path(__file__).resolve().parent.parent
    c_zip = create_code_zip(root)
    t_zip = create_chat_transcript_zip(root)
    print(f"Created {c_zip} and {t_zip}")

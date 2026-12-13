"""Tool: Retrieve and parse client campaign briefs from dataset/campaign_briefs/."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Dict, Optional


class BriefTool:
    """Indexes all 30 campaign brief markdown files by campaign_id."""

    def __init__(self, briefs_dir: Path) -> None:
        self.briefs_dir = Path(briefs_dir)
        self._cache: Dict[str, Dict[str, str]] = {}
        self._load_all()

    def _load_all(self) -> None:
        if not self.briefs_dir.exists():
            return
        for md_path in sorted(self.briefs_dir.glob("*.md")):
            text = md_path.read_text(encoding="utf-8", errors="replace")
            match = re.search(r"Campaign ID\*\*?\s*`?(campaign_\d+)`?", text, re.IGNORECASE)
            if not match:
                match = re.search(r"(campaign_\d+)", text)
            if match:
                cid = match.group(1)
                title_line = text.splitlines()[0].lstrip("# ").strip() if text.splitlines() else md_path.stem
                self._cache[cid] = {
                    "campaign_id": cid,
                    "file": md_path.name,
                    "title": title_line,
                    "raw_text": text,
                }

    def get_brief(self, campaign_id: str) -> Optional[Dict[str, str]]:
        return self._cache.get(campaign_id)

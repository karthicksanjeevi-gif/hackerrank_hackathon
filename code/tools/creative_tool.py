"""Tool: Inspect ad copy, CTA, image/video media files, and video segment engagement."""

from __future__ import annotations

from pathlib import Path
from typing import Any, Dict, List


def format_ms_range(start_ms: int, end_ms: int) -> str:
    def _fmt(ms: int) -> str:
        total_sec = int(round(ms / 1000.0))
        mins, secs = divmod(total_sec, 60)
        return f"{mins:02d}:{secs:02d}"

    return f"{_fmt(start_ms)}–{_fmt(end_ms)}"


class CreativeTool:
    """Inspects ad creative copy, media paths, and video segment performance."""

    def __init__(self, media_dir: Path) -> None:
        self.media_dir = Path(media_dir)

    def summarize_ad(self, ad: Dict[str, Any]) -> Dict[str, Any]:
        rel_media = str(ad.get("media_path") or "").strip()
        media_file = self._resolve_media(rel_media)
        media_kind = "text"
        if media_file is not None:
            ext = media_file.suffix.lower()
            media_kind = "video" if ext == ".mp4" else ("image" if ext in {".jpg", ".jpeg", ".png", ".webp"} else ext.lstrip("."))

        return {
            "ad_id": ad["ad_id"],
            "ad_source": ad.get("ad_source", "campaign"),
            "brand": ad.get("brand", ""),
            "media_kind": media_kind,
            "media_path": str(media_file) if media_file else rel_media,
            "media_exists": media_file is not None,
            "media_size_bytes": media_file.stat().st_size if media_file else 0,
            "ad_copy": ad.get("ad_copy") or "",
            "cta": ad.get("cta") or "",
        }

    def _resolve_media(self, rel_media: str) -> Path | None:
        if not rel_media:
            return None
        p = Path(rel_media)
        candidates = [
            self.media_dir / p,
            self.media_dir.parent / p,
            self.media_dir / p.name,
        ]
        for cand in candidates:
            if cand.exists() and cand.is_file():
                return cand
        return None

    @staticmethod
    def analyze_video_segments(
        deliveries: List[Dict[str, Any]],
        video_segments: List[Dict[str, Any]],
    ) -> List[Dict[str, Any]]:
        deliv_map = {d["delivery_id"]: d for d in deliveries}
        enriched: List[Dict[str, Any]] = []
        for seg in video_segments:
            d = deliv_map.get(seg["delivery_id"], {})
            starts = seg.get("playbacks_at_start") or 0
            ends = seg.get("playbacks_at_end") or 0
            cta_clicks = seg.get("cta_clicks") or 0
            cta_rate_pct = round((cta_clicks / starts) * 100.0, 2) if starts > 0 else 0.0
            retention_pct = round((ends / starts) * 100.0, 2) if starts > 0 else 0.0
            enriched.append(
                {
                    "segment_report_id": seg["segment_report_id"],
                    "delivery_id": seg["delivery_id"],
                    "ad_id": d.get("ad_id", ""),
                    "scope_id": d.get("scope_id", ""),
                    "start_ms": seg["segment_start_ms"],
                    "end_ms": seg["segment_end_ms"],
                    "timestamp_range": format_ms_range(seg["segment_start_ms"], seg["segment_end_ms"]),
                    "playbacks_at_start": starts,
                    "playbacks_at_end": ends,
                    "cta_clicks": cta_clicks,
                    "cta_per_100_starts": cta_rate_pct,
                    "retention_pct": retention_pct,
                    "reported_on": seg.get("reported_on", ""),
                }
            )
        return enriched

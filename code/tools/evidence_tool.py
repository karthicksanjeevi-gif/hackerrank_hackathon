"""Tool: Query all 8 SQLite evidence databases with strict as_of cutoff enforcement."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import Any, Dict, List


class EvidenceTool:
    """Provides read-only SQLite query helpers across scopes, deliveries, outcomes, limits, tests, and video segments."""

    def __init__(self, dataset_dir: Path) -> None:
        self.dataset_dir = Path(dataset_dir)
        self._conns: Dict[str, sqlite3.Connection] = {}

    def _conn(self, db_name: str) -> sqlite3.Connection:
        if db_name not in self._conns:
            path = self.dataset_dir / db_name
            conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
            conn.row_factory = sqlite3.Row
            self._conns[db_name] = conn
        return self._conns[db_name]

    def close(self) -> None:
        for conn in self._conns.values():
            conn.close()
        self._conns.clear()

    def query(self, db_name: str, sql: str, params: tuple = ()) -> List[Dict[str, Any]]:
        rows = self._conn(db_name).execute(sql, params).fetchall()
        return [dict(r) for r in rows]

    def get_case_bundle(self, case_id: str, campaign_id: str, as_of: str) -> Dict[str, Any]:
        scopes = self.query(
            "case_scopes.sqlite",
            "SELECT * FROM case_scopes WHERE case_id = ? ORDER BY scope_id",
            (case_id,),
        )
        scope_ids = [s["scope_id"] for s in scopes]

        deliveries: List[Dict[str, Any]] = []
        ad_limits: List[Dict[str, Any]] = []
        if scope_ids:
            ph = ",".join("?" * len(scope_ids))
            deliveries = self.query(
                "delivery_report.sqlite",
                f"SELECT * FROM delivery_report WHERE scope_id IN ({ph}) AND delivery_date <= ? ORDER BY delivery_id",
                tuple(scope_ids) + (as_of,),
            )
            ad_limits = self.query(
                "ad_limits.sqlite",
                f"SELECT * FROM ad_limits WHERE scope_id IN ({ph}) AND reported_on <= ? AND effective_on <= ? ORDER BY effective_on, reported_on, limit_id",
                tuple(scope_ids) + (as_of, as_of),
            )

        delivery_ids = [d["delivery_id"] for d in deliveries]
        outcomes: List[Dict[str, Any]] = []
        secondaries: List[Dict[str, Any]] = []
        ab_tests: List[Dict[str, Any]] = []
        video_segments: List[Dict[str, Any]] = []

        if delivery_ids:
            dph = ",".join("?" * len(delivery_ids))
            outcomes = self.query(
                "outcome_reports.sqlite",
                f"SELECT * FROM outcome_reports WHERE delivery_id IN ({dph}) AND reported_on <= ? ORDER BY reported_on, report_id",
                tuple(delivery_ids) + (as_of,),
            )
            secondaries = self.query(
                "secondary_reports.sqlite",
                f"SELECT * FROM secondary_reports WHERE delivery_id IN ({dph}) AND reported_on <= ? ORDER BY reported_on, report_id",
                tuple(delivery_ids) + (as_of,),
            )
            ab_tests = self.query(
                "ab_tests.sqlite",
                f"SELECT * FROM ab_tests WHERE delivery_id IN ({dph}) AND reported_on <= ? ORDER BY comparison_id, arm_id, delivery_id",
                tuple(delivery_ids) + (as_of,),
            )
            video_segments = self.query(
                "video_segment_metrics.sqlite",
                f"SELECT * FROM video_segment_metrics WHERE delivery_id IN ({dph}) AND reported_on <= ? ORDER BY delivery_id, segment_start_ms",
                tuple(delivery_ids) + (as_of,),
            )

        ads = self.query(
            "ads.sqlite",
            "SELECT * FROM ads WHERE campaign_id = ? ORDER BY ad_id",
            (campaign_id,),
        )
        # Also include any ad referenced by deliveries (e.g. peer or cross-campaign references)
        delivery_ad_ids = sorted({d["ad_id"] for d in deliveries} - {a["ad_id"] for a in ads})
        if delivery_ad_ids:
            aph = ",".join("?" * len(delivery_ad_ids))
            ads.extend(
                self.query(
                    "ads.sqlite",
                    f"SELECT * FROM ads WHERE ad_id IN ({aph}) ORDER BY ad_id",
                    tuple(delivery_ad_ids),
                )
            )

        # Fetch any peer/extra deliveries for ab_tests sharing a comparison_id
        comp_ids = sorted({a["comparison_id"] for a in ab_tests})
        if comp_ids:
            cph = ",".join("?" * len(comp_ids))
            all_comp_rows = self.query(
                "ab_tests.sqlite",
                f"SELECT * FROM ab_tests WHERE comparison_id IN ({cph}) AND reported_on <= ? ORDER BY comparison_id, arm_id",
                tuple(comp_ids) + (as_of,),
            )
            ab_tests = all_comp_rows

        return {
            "scopes": scopes,
            "deliveries": deliveries,
            "ad_limits": ad_limits,
            "outcomes": outcomes,
            "secondaries": secondaries,
            "ab_tests": ab_tests,
            "video_segments": video_segments,
            "ads": ads,
        }

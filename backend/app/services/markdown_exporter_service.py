"""Render ranked test recommendations as a QA-friendly Markdown test plan
(QA Oracle Phase 3, Task 3.5).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

_SECTIONS = [
    ("direct", "Direct Tests (Changed Functions)"),
    ("transitive", "Transitive Tests (Impacted Functions)"),
    ("regression", "Regression Tests"),
    ("external", "External Integration Tests"),
]


class MarkdownExporter:
    @staticmethod
    def export_to_markdown(
        recommendations: list[dict[str, Any]],
        branch: str,
        summary: dict[str, Any] | None = None,
    ) -> str:
        if not recommendations:
            return "No test recommendations generated"

        summary = summary or {}
        by_type: dict[str, list[dict[str, Any]]] = {key: [] for key, _ in _SECTIONS}
        for rec in recommendations:
            by_type.setdefault(rec.get("test_type", "direct"), []).append(rec)

        total_minutes = sum(r.get("estimated_effort_minutes", 0) for r in recommendations)
        lines: list[str] = [
            f"# QA Test Plan: {branch}",
            "",
            f"**Analysis Date**: {datetime.now(timezone.utc).isoformat(timespec='seconds')}",
            f"**Baseline**: {summary.get('baseline', 'main')}",
            f"**Total Changed Functions**: {summary.get('num_changed', len(by_type.get('direct', [])) + len(by_type.get('external', [])))}",
            f"**Total Impacted Functions**: {summary.get('num_impacted', len(by_type.get('transitive', [])) + len(by_type.get('regression', [])))}",
            "",
            "## Summary",
            f"- **Direct Tests**: {len(by_type.get('direct', []))}",
            f"- **Transitive Tests**: {len(by_type.get('transitive', []))}",
            f"- **Regression Tests**: {len(by_type.get('regression', []))}",
            f"- **External Integration Tests**: {len(by_type.get('external', []))}",
            f"- **Recommended Test Effort**: {round(total_minutes / 60, 1)} hours",
            "",
            "## Test Plan (Sorted by Priority)",
        ]

        for key, title in _SECTIONS:
            rows = by_type.get(key, [])
            if not rows:
                continue
            lines += ["", f"### {title}", ""]
            lines.append("| Function | Type | Dist | Confidence | Priority | Scenarios | Effort |")
            lines.append("|---|---|---|---|---|---|---|")
            for rec in rows:
                scenarios = "; ".join(rec.get("scenarios", [])) or "-"
                effort_h = round(rec.get("estimated_effort_minutes", 0) / 60, 1)
                lines.append(
                    f"| `{rec.get('function_name', '?')}` "
                    f"| {rec.get('test_type', '?')} "
                    f"| {rec.get('distance', 0)} "
                    f"| {round(rec.get('confidence', 0) * 100)}% "
                    f"| {rec.get('priority', '-')} "
                    f"| {scenarios} "
                    f"| {effort_h}h |"
                )

        return "\n".join(lines) + "\n"


__all__ = ["MarkdownExporter"]

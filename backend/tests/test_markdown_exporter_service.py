from __future__ import annotations

from app.services.markdown_exporter_service import MarkdownExporter


def _rec(name, test_type, distance=0, confidence=0.9):
    return {
        "function_name": name,
        "file_path": "m.py",
        "test_type": test_type,
        "distance": distance,
        "confidence": confidence,
        "priority": "high" if confidence >= 0.8 else "medium",
        "scenarios": [f"Test {name}"],
        "estimated_effort_minutes": 120,
    }


def test_empty_recommendations():
    assert MarkdownExporter.export_to_markdown([], "feature/x", {}) == (
        "No test recommendations generated"
    )


def test_small_plan_is_complete_and_readable():
    recs = [
        _rec("pay", "direct"),
        _rec("order", "transitive", distance=1, confidence=0.7),
        _rec("charge", "regression", distance=2, confidence=0.95),
        _rec("notify", "external", confidence=0.6),
    ]
    md = MarkdownExporter.export_to_markdown(
        recs, "feature/checkout", {"baseline": "main"}
    )
    assert md.startswith("# QA Test Plan: feature/checkout")
    assert "## Summary" in md
    assert "### Direct Tests (Changed Functions)" in md
    assert "### Transitive Tests (Impacted Functions)" in md
    assert "### Regression Tests" in md
    assert "### External Integration Tests" in md
    assert "`pay`" in md and "`charge`" in md
    assert "Recommended Test Effort" in md


def test_large_plan_still_formats():
    recs = [_rec(f"fn_{i}", "direct", confidence=0.5 + (i % 5) / 10) for i in range(60)]
    md = MarkdownExporter.export_to_markdown(recs, "big/refactor", {})
    # one header row + one separator + 60 data rows for the direct section
    assert md.count("| `fn_") == 60
    assert md.endswith("\n")

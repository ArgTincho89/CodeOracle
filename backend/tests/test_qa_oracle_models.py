from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from app.models.qa_oracle import (
    BranchImpactAnalysis,
    DefectHistoryPerFunction,
    ImpactNode,
    SymbolChange,
    TestRecommendation,
)


def test_branch_impact_analysis_defaults_and_methods(sqlite_session_factory):
    factory = sqlite_session_factory
    analysis = BranchImpactAnalysis(
        project_id="proj-1",
        branch="feature/checkout-refactor",
        baseline="main",
        status="pending",
    )
    assert analysis.baseline == "main"
    assert analysis.is_cached() is False

    analysis.cached_until = datetime.now(timezone.utc) + timedelta(hours=1)
    assert analysis.is_cached() is True

    analysis.invalidate_cache()
    assert analysis.is_cached() is False

    with factory() as session:
        session.add(analysis)
        session.commit()
        persisted = session.get(BranchImpactAnalysis, analysis.id)
        assert persisted is not None
        assert persisted.project_id == "proj-1"
        assert persisted.to_dict()["branch"] == "feature/checkout-refactor"


def test_symbol_change_signature_detection():
    added = SymbolChange(
        analysis_id=1,
        project_id="proj-1",
        branch="feature/x",
        symbol_name="new_func",
        file_path="a.py",
        change_type="added",
    )
    assert added.is_signature_change() is True

    modified = SymbolChange(
        analysis_id=1,
        project_id="proj-1",
        branch="feature/x",
        symbol_name="changed_func",
        file_path="a.py",
        change_type="modified",
        old_signature="def f(x: int) -> int",
        new_signature="def f(x: int, y: str) -> int",
    )
    assert modified.is_signature_change() is True

    compatible = SymbolChange(
        analysis_id=1,
        project_id="proj-1",
        branch="feature/x",
        symbol_name="same_func",
        file_path="a.py",
        change_type="modified",
        old_signature="def f() -> int",
        new_signature="def f() -> int",
    )
    assert compatible.is_signature_change() is False


def test_impact_node_confidence_formatting():
    node = ImpactNode(
        analysis_id=1,
        project_id="proj-1",
        source_symbol_name="checkout_process",
        target_symbol_name="create_order",
        distance=1,
        confidence=0.85,
    )
    assert node.confidence_str() == "85.0%"
    assert node.to_dict()["distance"] == 1


def test_test_recommendation_markdown_export():
    recommendation = TestRecommendation(
        analysis_id=1,
        project_id="proj-1",
        priority=1,
        test_type="direct",
        function_name="checkout_process",
        file_path="payment/checkout.py",
        confidence=1.0,
        reason="Function directly modified with breaking change",
        distance=0,
        test_scenarios=["Test new 'currency' parameter", "Test backward compat"],
        estimated_effort_minutes=15,
    )
    markdown = recommendation.to_markdown()
    assert "checkout_process" in markdown
    assert "Test new 'currency' parameter" in markdown
    assert "15 min" in markdown
    assert recommendation.confidence_str() == "100.0%"


def test_defect_history_learning_loop(sqlite_session_factory):
    factory = sqlite_session_factory
    history = DefectHistoryPerFunction(
        project_id="proj-1",
        function_name="create_order",
        file_path="order/service.py",
        bug_count=0,
    )
    history.increment_bug_count()
    assert history.bug_count == 1
    assert history.last_bug_date is not None
    assert history.bug_dates is not None and len(history.bug_dates) == 1

    with factory() as session:
        session.add(history)
        session.commit()
        persisted = session.scalar(
            select(DefectHistoryPerFunction).where(
                DefectHistoryPerFunction.project_id == "proj-1",
                DefectHistoryPerFunction.function_name == "create_order",
            )
        )
        assert persisted is not None
        assert persisted.bug_count == 1


def test_cascade_deletes_child_records(sqlite_session_factory):
    factory = sqlite_session_factory
    with factory() as session:
        analysis = BranchImpactAnalysis(
            project_id="proj-1",
            branch="feature/x",
            status="completed",
        )
        session.add(analysis)
        session.flush()

        symbol = SymbolChange(
            analysis_id=analysis.id,
            project_id="proj-1",
            branch="feature/x",
            symbol_name="f",
            file_path="a.py",
            change_type="added",
        )
        node = ImpactNode(
            analysis_id=analysis.id,
            project_id="proj-1",
            source_symbol_name="f",
            target_symbol_name="g",
            distance=1,
            confidence=0.85,
        )
        analysis.symbol_changes.append(symbol)
        analysis.impact_nodes.append(node)
        session.commit()

        session.delete(analysis)
        session.commit()

        assert session.get(SymbolChange, symbol.id) is None
        assert session.get(ImpactNode, node.id) is None


def _as_aware(value: datetime) -> datetime:
    # SQLite has no tz-aware storage; normalize round-tripped values to UTC.
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def test_timestamps_are_generated_per_row_not_frozen_at_import(sqlite_session_factory):
    factory = sqlite_session_factory
    before = datetime.now(timezone.utc)

    with factory() as session:
        analysis = BranchImpactAnalysis(
            project_id="proj-1", branch="feature/x", status="pending"
        )
        session.add(analysis)
        session.flush()

        # A frozen import-time default would predate `before`.
        assert _as_aware(analysis.created_at) >= before
        assert _as_aware(analysis.updated_at) >= before

        analysis.status = "completed"
        session.flush()

        # onupdate must also be a per-write callable, not an import-time constant.
        assert _as_aware(analysis.updated_at) >= before


def test_branch_impact_analysis_from_dict_restores_cache_fields():
    now = datetime.now(timezone.utc)
    source = BranchImpactAnalysis(
        project_id="proj-1", branch="feature/x", baseline="main", status="completed"
    )
    source.computed_at = now
    source.cached_until = now + timedelta(hours=1)
    source.payload = {"changed_symbols": ["f0"], "impacted_nodes": [], "statistics": {}}

    restored = BranchImpactAnalysis.from_dict(source.to_dict())

    assert restored.status == "completed"
    assert restored.computed_at == now
    assert restored.cached_until == now + timedelta(hours=1)
    assert restored.payload == source.payload


def test_symbol_change_removed_vocabulary_is_a_signature_change():
    removed = SymbolChange(
        analysis_id=1,
        project_id="proj-1",
        branch="feature/x",
        symbol_name="gone_func",
        file_path="a.py",
        change_type="removed",
        old_signature="def gone_func() -> int",
    )
    assert removed.is_signature_change() is True

from __future__ import annotations

import pytest

from app.models.qa_oracle import DefectHistoryPerFunction
from app.services.defect_history_service import DefectHistoryService

PROJECT = "proj-3"


@pytest.fixture
def session(sqlite_session_factory):
    with sqlite_session_factory() as s:
        yield s


def test_get_bug_count_for_unknown_function_is_zero(session):
    assert DefectHistoryService(session).get_bug_count(PROJECT, "ghost") == 0


def test_increment_creates_then_bumps(session):
    svc = DefectHistoryService(session)
    svc.increment_bug_count(PROJECT, "checkout")
    assert svc.get_bug_count(PROJECT, "checkout") == 1
    svc.increment_bug_count(PROJECT, "checkout")
    assert svc.get_bug_count(PROJECT, "checkout") == 2

    row = session.query(DefectHistoryPerFunction).filter_by(
        project_id=PROJECT, function_name="checkout"
    ).one()
    assert row.last_bug_date is not None


def test_retroactive_learning_updates_all_changed_functions(session):
    svc = DefectHistoryService(session)
    svc.retroactive_learning(PROJECT, ["a", "b", "a"], is_bug_fix=True)
    assert svc.get_bug_count(PROJECT, "a") == 1  # deduped
    assert svc.get_bug_count(PROJECT, "b") == 1


def test_retroactive_learning_is_a_noop_when_not_a_bug_fix(session):
    svc = DefectHistoryService(session)
    svc.retroactive_learning(PROJECT, ["a"], is_bug_fix=False)
    assert svc.get_bug_count(PROJECT, "a") == 0

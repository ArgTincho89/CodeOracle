"""Per-function historical defect tracking for the learning loop
(QA Oracle Phase 3, Task 3.3).
"""

from __future__ import annotations

from typing import Iterable

from sqlalchemy.orm import Session

from app.models.qa_oracle import DefectHistoryPerFunction


class DefectHistoryService:
    def __init__(self, session: Session) -> None:
        self.session = session

    def get_bug_count(self, project_id: str, function_name: str) -> int:
        row = self._row(project_id, function_name)
        return row.bug_count if row is not None else 0

    def increment_bug_count(self, project_id: str, function_name: str) -> None:
        row = self._row(project_id, function_name)
        if row is None:
            row = DefectHistoryPerFunction(
                project_id=project_id, function_name=function_name, bug_count=0
            )
            self.session.add(row)
        row.increment_bug_count()
        self.session.commit()

    def retroactive_learning(
        self,
        project_id: str,
        changed_functions: Iterable[str],
        is_bug_fix: bool,
    ) -> None:
        if not is_bug_fix:
            return
        for function_name in dict.fromkeys(changed_functions):
            self.increment_bug_count(project_id, function_name)

    # ------------------------------------------------------------------

    def _row(self, project_id: str, function_name: str) -> DefectHistoryPerFunction | None:
        return (
            self.session.query(DefectHistoryPerFunction)
            .filter_by(project_id=project_id, function_name=function_name)
            .one_or_none()
        )


__all__ = ["DefectHistoryService"]

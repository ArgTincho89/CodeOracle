from __future__ import annotations

import pytest
from pydantic import ValidationError

from app.schemas import (
    EnvironmentComparisonRequest,
    ErrorResponse,
    ImpactAnalysisRequest,
    MarkBugFixRequest,
    PaginationSchema,
    TestRecommendationsRequest,
)


def test_impact_analysis_request_defaults_and_validation():
    request = ImpactAnalysisRequest(branch="feature/x")
    assert request.baseline == "main"
    assert request.depth == 5
    assert request.page_size == 100
    assert request.page == 1

    request = ImpactAnalysisRequest(branch="feature/x", depth=3, page_size=50, page=2)
    assert request.depth == 3
    assert request.page_size == 50
    assert request.page == 2


@pytest.mark.parametrize("field,value", [
    ("depth", 0),
    ("depth", 11),
    ("page_size", 5),
    ("page_size", 501),
    ("page", 0),
])
def test_impact_analysis_request_rejects_invalid_values(field, value):
    with pytest.raises(ValidationError):
        ImpactAnalysisRequest(branch="feature/x", **{field: value})


def test_test_recommendations_request_validation():
    request = TestRecommendationsRequest()
    assert request.confidence_threshold == 0.5
    assert request.include_regression is True
    assert request.include_external is True

    request = TestRecommendationsRequest(confidence_threshold=0.9, include_regression=False)
    assert request.confidence_threshold == 0.9
    assert request.include_regression is False


@pytest.mark.parametrize("value", [-0.1, 1.1])
def test_test_recommendations_request_rejects_invalid_threshold(value):
    with pytest.raises(ValidationError):
        TestRecommendationsRequest(confidence_threshold=value)


def test_environment_comparison_request_validation():
    request = EnvironmentComparisonRequest(from_env="INT", to_env="PRE")
    assert request.from_env == "INT"
    assert request.to_env == "PRE"
    assert request.include_test_recs is True

    with pytest.raises(ValidationError):
        EnvironmentComparisonRequest(from_env="", to_env="PRE")


def test_mark_bug_fix_request_validation():
    request = MarkBugFixRequest(is_bug_fix=True, reason="Regression in payment flow")
    assert request.is_bug_fix is True
    assert request.reason == "Regression in payment flow"

    request = MarkBugFixRequest(is_bug_fix=False)
    assert request.reason is None

    with pytest.raises(ValidationError):
        MarkBugFixRequest(is_bug_fix=True, reason="x" * 501)


def test_pagination_schema_serialization():
    pagination = PaginationSchema(page=1, page_size=100, total=250, total_pages=3, has_next=True)
    assert pagination.model_dump()["has_next"] is True
    assert pagination.total_pages == 3


def test_error_response_schema():
    error = ErrorResponse(error_code="branch_not_found", message="branch does not exist")
    assert error.error_code == "branch_not_found"
    assert error.details is None

    error_with_details = ErrorResponse(
        error_code="invalid_depth",
        message="depth must be between 1 and 10",
        details={"provided": 15, "allowed_max": 10},
    )
    assert error_with_details.details["provided"] == 15

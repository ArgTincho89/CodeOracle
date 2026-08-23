from __future__ import annotations

from pathlib import Path
import subprocess

import pytest

from app.services.profile_service import ProfileService, configuration_hash
from app.services.project_registry import ProjectRegistry
from sqlalchemy import func, select
from app.models.analysis import AnalysisArtifact
from app.models.features import FeatureRecord
from app.models.risk import RiskAssessmentRecord


def test_profile_crud_and_hash_is_deterministic(git_repository: Path) -> None:
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project("sample", str(git_repository))
    data = {
        "name": "dev", "domain": "DEV", "scanner_selection": {"bandit": "planned"},
        "analyzer_selection": {"tree_sitter": "v1"}, "analysis_depth": "deep",
        "resource_limits": {"max_seconds": 60}, "retention_policy": "retain", "failure_policy": "fail_fast",
        "ci_mode": True, "non_interactive": True,
    }
    created = registry.save_profile(project["project_id"], data)
    assert created["name"] == "DEV"
    assert created["configuration_hash"] == registry.list_profiles(project["project_id"])[0]["configuration_hash"]
    assert registry.list_profiles(project["project_id"])[0]["ci_mode"] is True
    registry.delete_profile(project["project_id"], "DEV")
    assert registry.list_profiles(project["project_id"]) == []


@pytest.mark.parametrize("domain", ["DEV", "INT", "PRE"])
def test_supported_profile_domains(git_repository: Path, domain: str) -> None:
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    result = registry.save_profile(project["project_id"], {"name": domain, "domain": domain})
    assert result["domain"] == domain


def test_profile_isolation_and_secret_rejection(git_repository: Path, tmp_path: Path) -> None:
    other = tmp_path / "other"
    other.mkdir()
    subprocess.run(["git", "-C", str(other), "init", "-q"], check=True, capture_output=True)
    registry = ProjectRegistry(tmp_path / "data")
    first = registry.register_project("one", str(git_repository))
    second = registry.register_project("two", str(other))
    registry.save_profile(first["project_id"], {"name": "DEV", "domain": "DEV"})
    assert registry.list_profiles(second["project_id"]) == []
    with pytest.raises(ValueError, match="Secret-like"):
        registry.save_profile(first["project_id"], {
            "name": "INT", "domain": "INT", "scanner_selection": {"api_token": "hidden"},
        })


def test_configuration_hash_ignores_mapping_order() -> None:
    assert configuration_hash({"b": 2, "a": {"d": 4, "c": 3}}) == configuration_hash({"a": {"c": 3, "d": 4}, "b": 2})


def test_profiles_are_isolated_for_analysis_features_and_risk(git_repository: Path) -> None:
    source = git_repository / "module.py"
    source.write_text("value = 1\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(git_repository), "add", "."], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(git_repository), "commit", "-m", "profile", "-q"], check=True, capture_output=True)
    sha = subprocess.run(["git", "-C", str(git_repository), "rev-parse", "HEAD"], check=True, capture_output=True, text=True).stdout.strip()
    registry = ProjectRegistry(git_repository.parent / "data")
    project = registry.register_project(None, str(git_repository))
    registry.bootstrap_history(project["project_id"])
    registry.save_profile(project["project_id"], {"name": "DEV", "domain": "DEV"})
    registry.save_profile(project["project_id"], {"name": "INT", "domain": "INT", "analysis_depth": "deep"})

    dev_analysis = registry.analyze_commit(project["project_id"], sha, profile_name="DEV")
    int_analysis = registry.analyze_commit(project["project_id"], sha, profile_name="INT")
    dev_features = registry.calculate_features(project["project_id"], sha, "DEV")
    int_features = registry.calculate_features(project["project_id"], sha, "INT")
    dev_risk = registry.calculate_risk(project["project_id"], sha, "DEV")
    int_risk = registry.calculate_risk(project["project_id"], sha, "INT")

    assert dev_analysis["profile_name"] == "DEV"
    assert int_analysis["profile_name"] == "INT"
    assert dev_features["profile_name"] == "DEV"
    assert int_features["profile_name"] == "INT"
    assert dev_risk["profile_name"] == "DEV"
    assert int_risk["profile_name"] == "INT"
    with registry.session_factory() as session:
        assert session.scalar(select(func.count(AnalysisArtifact.id))) == 2
        assert session.scalar(select(func.count(FeatureRecord.id))) == 2
        assert session.scalar(select(func.count(RiskAssessmentRecord.id))) == 2
    assert registry.feature_status(project["project_id"], sha, "DEV")["profile_name"] == "DEV"
    assert registry.risk_status(project["project_id"], sha, "INT")["profile_name"] == "INT"

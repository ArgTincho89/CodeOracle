from __future__ import annotations

from fastapi import APIRouter, HTTPException, Query

from app.services.graph_builder import GraphBuilder
from app.services.predictor import RiskPredictor
from app.services.project_registry import ProjectRegistry
from app.services.repository_indexer import RepositoryIndexer

router = APIRouter()


@router.get("/projects")
async def list_projects() -> dict[str, list[dict[str, object]]]:
    registry = ProjectRegistry()
    return {"projects": registry.list_projects()}


@router.post("/projects")
async def save_project(payload: dict[str, str] | None = None) -> dict[str, object]:
    if payload is None:
        raise HTTPException(status_code=400, detail="A project payload is required.")

    repo_path = (payload.get("repo_path") or "").strip()
    project_name = (payload.get("name") or "").strip()
    if not repo_path:
        raise HTTPException(status_code=400, detail="repo_path is required.")

    registry = ProjectRegistry()
    try:
        project = registry.register_project(project_name or None, repo_path)
        return {"status": "saved", "project": project}
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/history")
async def project_history(repo_path: str = Query(...), max_commits: int = Query(default=200, ge=1, le=500)) -> dict[str, object]:
    registry = ProjectRegistry()
    try:
        return registry.bootstrap_history(repo_path, max_commits=max_commits)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/risk")
async def get_risk(
    files_touched: int = 5,
    churn: int = 25,
    complexity_delta: float = 12.0,
    historical_defects: int = 1,
    author_experience: float = 0.7,
    external_proximity: float = 0.3,
    dependency_version_change: float = 0.0,
    api_contract_modified: float = 0.0,
    contract_tests_failed: float = 0.0,
    risk_signal: float = 0.5,
) -> dict[str, float | str]:
    predictor = RiskPredictor()
    features = {
        "files_touched": files_touched,
        "churn": churn,
        "complexity_delta": complexity_delta,
        "historical_defects": historical_defects,
        "author_experience": author_experience,
        "external_proximity": external_proximity,
        "dependency_version_change": dependency_version_change,
        "api_contract_modified": api_contract_modified,
        "contract_tests_failed": contract_tests_failed,
        "risk_signal": risk_signal,
    }
    estimation = predictor.estimate(features)
    return {
        "risk_score": estimation["risk_score"],
        "internal_risk": estimation["internal_risk"],
        "external_risk": estimation["external_risk"],
        "summary": estimation["summary"],
    }


@router.post("/risk")
async def get_risk_post(payload: dict[str, float | int] | None = None) -> dict[str, float | str]:
    predictor = RiskPredictor()
    features = payload or {
        "files_touched": 6,
        "churn": 30,
        "complexity_delta": 15,
        "historical_defects": 2,
        "author_experience": 0.7,
        "external_proximity": 0.4,
        "dependency_version_change": 0.0,
        "api_contract_modified": 0.0,
        "contract_tests_failed": 0.0,
        "risk_signal": 0.6,
    }
    estimation = predictor.estimate(features)
    return {
        "risk_score": estimation["risk_score"],
        "internal_risk": estimation["internal_risk"],
        "external_risk": estimation["external_risk"],
        "summary": estimation["summary"],
    }


@router.get("/graph")
async def get_graph(repo_path: str = Query(default=".")) -> dict[str, object]:
    builder = GraphBuilder()
    return builder.build(repo_path)


@router.get("/index")
async def index_repository(repo_path: str = Query(default=".")) -> dict[str, object]:
    indexer = RepositoryIndexer()
    return indexer.index_repository(repo_path)


@router.get("/external-deps")
async def list_external_dependencies(repo_path: str = Query(default=".")) -> dict[str, object]:
    from app.services.external_dependency_detector import ExternalDependencyDetector

    detector = ExternalDependencyDetector()
    deps = detector.detect(repo_path)
    return {
        "repo_path": repo_path,
        "dependencies": [
            {"name": dep.name, "kind": dep.kind, "file": dep.file_path, "line": dep.line}
            for dep in deps
        ],
    }

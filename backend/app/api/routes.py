from __future__ import annotations

import json
import subprocess
from pathlib import Path

from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import JSONResponse, Response

from app.services.graph_builder import GraphBuilder
from app.services.project_registry import ProjectRegistry
from app.services.repository_indexer import RepositoryIndexer
from app.services.service_container import ServiceContainer
from app.schemas import (
    ProjectHistoryResponse,
    ProjectListResponse,
    ProjectRegistrationRequest,
    ProjectRegistrationResponse,
    SyncStartResponse,
    SyncStatusResponse,
    AnalysisRequest,
    AnalysisResponse,
    GraphResponse,
    CommitDetailResponse,
    ComparisonResponse,
    FeatureResponse,
    DefectCreateRequest,
    DefectUpdateRequest,
    DefectResponse,
    DefectListResponse,
    DefectCandidateListResponse,
    RiskAssessmentResponse,
    AnalysisProfileRequest,
    AnalysisProfileResponse,
    ScannerRunRequest,
    ScannerRunResponse,
    ScannerRunListResponse,
    EvaluationRequest,
    EvaluationReportResponse,
    ImpactAnalysisRequest,
    TestRecommendationsRequest,
    MarkBugFixRequest,
    EnvironmentComparisonRequest,
)
from app.services.history_api_service import HistoryApiError
from app.services.impact_analysis_service import ImpactAnalysisError, RefNotFoundError
from app.config import settings


def _authorized_repo_path(repo_path: str) -> str:
    candidate = Path(repo_path).expanduser().resolve()
    if not settings.enforce_repo_allowlist:
        return str(candidate)
    roots = tuple(Path(root).expanduser().resolve() for root in settings.allowed_repository_roots)
    if not any(candidate == root or root in candidate.parents for root in roots):
        raise ValueError("Repository path is outside configured allowed roots. Configure CODEORACLE_ALLOWED_REPOSITORY_ROOTS.")
    return str(candidate)


def require_feature(flag: str):
    """FastAPI dependency: 404 when the named QA Oracle feature flag is off."""

    def _dependency() -> None:
        from app.config import settings as current

        if not getattr(current, flag, True):
            raise HTTPException(status_code=404, detail="feature disabled")

    return _dependency


def get_service_container(request: Request) -> ServiceContainer:
    """Return the QA Oracle DI container stored on the application state.

    The container is created and populated at app startup (see ``app.main``).
    Phase 1-5 endpoints receive it via ``Depends`` to resolve their services.
    """
    return request.app.state.service_container


router = APIRouter()


@router.post("/projects/{project_id}/commits/{commit_sha}/scanner-runs", response_model=ScannerRunResponse)
async def run_scanner(project_id: str, commit_sha: str, payload: ScannerRunRequest | None = None) -> dict[str, object]:
    request = payload or ScannerRunRequest()
    try:
        return ProjectRegistry().run_scanner(project_id, commit_sha, request.tool_name, request.configuration, request.profile_name)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/scanner-runs", response_model=ScannerRunListResponse)
async def list_scanner_runs(project_id: str, commit_sha: str | None = Query(default=None), limit: int = Query(default=100, ge=1, le=500), offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    try:
        return {"project_id": project_id, "runs": ProjectRegistry().list_scanner_runs(project_id, commit_sha, limit, offset)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/commits/{commit_sha}/scanner-runs", response_model=ScannerRunListResponse)
async def list_commit_scanner_runs(project_id: str, commit_sha: str) -> dict[str, object]:
    return await list_scanner_runs(project_id, commit_sha)


@router.get("/projects/{project_id}/scanner-runs/{run_id}", response_model=ScannerRunResponse)
async def get_scanner_run(project_id: str, run_id: int) -> dict[str, object]:
    try:
        return ProjectRegistry().get_scanner_run(project_id, run_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/analysis-profiles", response_model=list[AnalysisProfileResponse])
async def list_analysis_profiles(project_id: str) -> list[dict[str, object]]:
    try:
        return ProjectRegistry().list_profiles(project_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/analysis-profiles/{profile_name}", response_model=AnalysisProfileResponse)
async def get_analysis_profile(project_id: str, profile_name: str) -> dict[str, object]:
    try:
        registry = ProjectRegistry()
        registry._project_by_id(project_id)
        with registry.session_factory() as session:
            from app.services.profile_service import ProfileService
            return ProfileService(session).get(project_id, profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/analysis-profiles", response_model=AnalysisProfileResponse, status_code=201)
async def create_analysis_profile(project_id: str, payload: AnalysisProfileRequest) -> dict[str, object]:
    try:
        return ProjectRegistry().save_profile(project_id, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/projects/{project_id}/analysis-profiles/{profile_name}", response_model=AnalysisProfileResponse)
@router.patch("/projects/{project_id}/analysis-profiles/{profile_name}", response_model=AnalysisProfileResponse)
async def update_analysis_profile(project_id: str, profile_name: str, payload: AnalysisProfileRequest) -> dict[str, object]:
    try:
        data = payload.model_dump()
        data["name"] = profile_name
        return ProjectRegistry().save_profile(project_id, data)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/projects/{project_id}/analysis-profiles/{profile_name}", status_code=200)
async def delete_analysis_profile(project_id: str, profile_name: str) -> None:
    try:
        ProjectRegistry().delete_profile(project_id, profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/defects", response_model=DefectResponse, status_code=201)
async def create_defect(project_id: str, payload: DefectCreateRequest) -> dict[str, object]:
    try:
        return ProjectRegistry().create_defect(project_id, payload.model_dump())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/defects", response_model=DefectListResponse)
async def list_defects(project_id: str) -> dict[str, object]:
    try:
        return {"project_id": project_id, "defects": ProjectRegistry().list_defects(project_id)}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/defects/{defect_id}", response_model=DefectResponse)
async def retrieve_defect(project_id: str, defect_id: int) -> dict[str, object]:
    try:
        return ProjectRegistry().retrieve_defect(project_id, defect_id)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.patch("/projects/{project_id}/defects/{defect_id}", response_model=DefectResponse)
async def update_defect(project_id: str, defect_id: int, payload: DefectUpdateRequest) -> dict[str, object]:
    try:
        return ProjectRegistry().update_defect(project_id, defect_id, payload.model_dump(exclude_unset=True))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/{project_id}/defect-candidates", response_model=DefectCandidateListResponse)
async def generate_defect_candidates(project_id: str, defect_id: int | None = Query(default=None, ge=1)) -> dict[str, object]:
    try:
        return ProjectRegistry().generate_defect_candidates(project_id, defect_id)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/defect-candidates", response_model=DefectCandidateListResponse)
async def list_defect_candidates(project_id: str, defect_id: int | None = Query(default=None, ge=1)) -> dict[str, object]:
    try:
        return {"project_id": project_id, "candidates": ProjectRegistry().list_defect_candidates(project_id, defect_id), "diagnostics": []}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/defects/{defect_id}/candidates", response_model=DefectCandidateListResponse)
async def list_defect_candidates_for_defect(project_id: str, defect_id: int) -> dict[str, object]:
    try:
        return {"project_id": project_id, "candidates": ProjectRegistry().list_defect_candidates(project_id, defect_id), "diagnostics": []}
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/defects/{defect_id}/candidates", response_model=DefectCandidateListResponse)
async def generate_defect_candidates_for_defect(project_id: str, defect_id: int) -> dict[str, object]:
    try:
        return ProjectRegistry().generate_defect_candidates(project_id, defect_id)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects", response_model=ProjectListResponse)
async def list_projects() -> dict[str, list[dict[str, object]]]:
    registry = ProjectRegistry()
    return {"projects": registry.list_projects()}


@router.post("/projects", response_model=ProjectRegistrationResponse)
async def save_project(payload: ProjectRegistrationRequest | None = None) -> dict[str, object]:
    if payload is None:
        raise HTTPException(status_code=400, detail="A project payload is required.")

    repo_path = payload.repo_path.strip()
    project_name = (payload.name or "").strip()

    registry = ProjectRegistry()
    try:
        project = registry.register_project(project_name or None, repo_path)
        return {"status": "saved", "project": project}
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/history", response_model=ProjectHistoryResponse)
async def project_history(project_id: str = Query(...), limit: int = Query(default=200, ge=1, le=500), offset: int = Query(default=0, ge=0), file_limit: int = Query(default=200, ge=1, le=500)) -> dict[str, object]:
    registry = ProjectRegistry()
    try:
        return registry.stored_history(project_id, limit=limit, offset=offset, file_limit=file_limit)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/history/ingest", response_model=ProjectHistoryResponse)
async def ingest_project_history(project_id: str = Query(...), max_commits: int = Query(default=200, ge=1, le=500)) -> dict[str, object]:
    registry = ProjectRegistry()
    try:
        return registry.bootstrap_history(project_id, max_commits=max_commits)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/projects/history/sync", response_model=SyncStartResponse)
async def sync_project_history(project_id: str = Query(...), ref: str = Query(default="HEAD"), batch_size: int = Query(default=50, ge=1, le=1000)) -> dict[str, object]:
    registry = ProjectRegistry()
    try:
        return registry.sync_history(project_id, ref=ref, batch_size=batch_size)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/history/sync/status", response_model=SyncStatusResponse)
async def sync_project_status(project_id: str = Query(...), ref: str = Query(default="HEAD")) -> dict[str, object]:
    registry = ProjectRegistry()
    try:
        return registry.sync_status(project_id, ref=ref)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/commits/{commit_sha}/analysis", response_model=AnalysisResponse)
async def analyze_commit(project_id: str, commit_sha: str, payload: AnalysisRequest | None = None) -> dict[str, object]:
    try:
        return ProjectRegistry().analyze_commit(project_id, commit_sha, payload.configuration if payload else {}, payload.profile_name if payload else None)
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/commits/{commit_sha}/analysis", response_model=AnalysisResponse)
async def retrieve_commit_analysis(project_id: str, commit_sha: str, configuration: str | None = Query(default=None),
                                    profile_name: str | None = Query(default=None), file_limit: int = Query(default=200, ge=1, le=5000), file_offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    try:
        return ProjectRegistry().analysis_status(project_id, commit_sha, json.loads(configuration) if configuration else {}, profile_name, file_limit, file_offset)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/commits/{commit_sha}/features", response_model=FeatureResponse)
async def calculate_commit_features(project_id: str, commit_sha: str, profile_name: str | None = Query(default=None)) -> dict[str, object]:
    try:
        return ProjectRegistry().calculate_features(project_id, commit_sha, profile_name)
    except (FileNotFoundError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/commits/{commit_sha}/features", response_model=FeatureResponse)
async def retrieve_commit_features(project_id: str, commit_sha: str, profile_name: str | None = Query(default=None)) -> dict[str, object]:
    try:
        return ProjectRegistry().feature_status(project_id, commit_sha, profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/commits/{commit_sha}/risk", response_model=RiskAssessmentResponse)
async def calculate_commit_risk(project_id: str, commit_sha: str, profile_name: str | None = Query(default=None)) -> dict[str, object]:
    try:
        return ProjectRegistry().calculate_risk(project_id, commit_sha, profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/commits/{commit_sha}/risk", response_model=RiskAssessmentResponse)
async def retrieve_commit_risk(project_id: str, commit_sha: str, profile_name: str | None = Query(default=None)) -> dict[str, object]:
    try:
        return ProjectRegistry().risk_status(project_id, commit_sha, profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/evaluations", response_model=EvaluationReportResponse)
async def run_evaluation(project_id: str, payload: EvaluationRequest | None = None) -> dict[str, object]:
    request = payload or EvaluationRequest()
    try:
        return ProjectRegistry().run_evaluation(project_id, request.configuration, request.profile_name)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/evaluations", response_model=EvaluationReportResponse)
async def retrieve_evaluation(project_id: str, configuration: str | None = Query(default=None),
                              profile_name: str | None = Query(default=None)) -> dict[str, object]:
    try:
        config = json.loads(configuration) if configuration else {}
        return ProjectRegistry().evaluation_status(project_id, config, profile_name)
    except (ValueError, TypeError, json.JSONDecodeError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


async def _compare_commits(project_id: str, base_sha: str | None, target_sha: str | None, limit: int, offset: int) -> dict[str, object]:
    if not base_sha or not target_sha:
        raise HTTPException(status_code=422, detail={"code": "missing_commit", "message": "base_sha and target_sha are required."})
    try:
        return ProjectRegistry().compare_commits(project_id, base_sha, target_sha, limit, offset)
    except HistoryApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message, "availability": exc.availability}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/commits/compare", response_model=ComparisonResponse)
async def compare_project_commits(project_id: str, base_sha: str | None = Query(default=None), target_sha: str | None = Query(default=None), from_commit_sha: str | None = Query(default=None), to_commit_sha: str | None = Query(default=None), limit: int = Query(default=200, ge=1, le=500), offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    return await _compare_commits(project_id, base_sha or from_commit_sha, target_sha or to_commit_sha, limit, offset)


@router.get("/projects/{project_id}/compare", response_model=ComparisonResponse)
async def compare_project_history(project_id: str, base_sha: str | None = Query(default=None), target_sha: str | None = Query(default=None), from_commit_sha: str | None = Query(default=None), to_commit_sha: str | None = Query(default=None), limit: int = Query(default=200, ge=1, le=500), offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    return await _compare_commits(project_id, base_sha or from_commit_sha, target_sha or to_commit_sha, limit, offset)


@router.get("/projects/{project_id}/commits/{commit_sha}", response_model=CommitDetailResponse)
async def retrieve_commit(project_id: str, commit_sha: str, file_limit: int = Query(default=200, ge=1, le=500), file_offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    try:
        return ProjectRegistry().commit_detail(project_id, commit_sha, file_limit, file_offset)
    except HistoryApiError as exc:
        raise HTTPException(status_code=exc.status_code, detail={"code": exc.code, "message": exc.message}) from exc
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/projects/{project_id}/commits/{commit_sha}/graph", response_model=GraphResponse)
async def build_commit_graph(project_id: str, commit_sha: str, payload: AnalysisRequest | None = None) -> dict[str, object]:
    try:
        return ProjectRegistry().build_commit_graph(project_id, commit_sha, payload.configuration if payload else {})
    except (FileNotFoundError, ValueError, subprocess.CalledProcessError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/projects/{project_id}/commits/{commit_sha}/graph", response_model=GraphResponse)
async def retrieve_commit_graph(project_id: str, commit_sha: str, node_limit: int = Query(default=500, ge=1, le=5000), node_offset: int = Query(default=0, ge=0), edge_limit: int = Query(default=1000, ge=1, le=10000), edge_offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    try:
        return ProjectRegistry().graph_status(project_id, commit_sha, node_limit=node_limit, node_offset=node_offset, edge_limit=edge_limit, edge_offset=edge_offset)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/projects/{project_id}/graph", response_model=GraphResponse)
async def retrieve_latest_graph(project_id: str, node_limit: int = Query(default=500, ge=1, le=5000), node_offset: int = Query(default=0, ge=0), edge_limit: int = Query(default=1000, ge=1, le=10000), edge_offset: int = Query(default=0, ge=0)) -> dict[str, object]:
    try:
        return ProjectRegistry().latest_graph(project_id, node_limit, node_offset, edge_limit, edge_offset)
    except ValueError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/graph")
async def get_graph(repo_path: str = Query(default="."), project_id: str | None = Query(default=None), commit_sha: str | None = Query(default=None)) -> dict[str, object]:
    builder = GraphBuilder()
    try:
        return builder.build(_authorized_repo_path(repo_path), project_id=project_id, commit_sha=commit_sha)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/index")
async def index_repository(repo_path: str = Query(default=".")) -> dict[str, object]:
    indexer = RepositoryIndexer()
    try:
        return indexer.index_repository(_authorized_repo_path(repo_path))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/external-deps")
async def list_external_dependencies(repo_path: str = Query(default=".")) -> dict[str, object]:
    from app.services.external_dependency_detector import ExternalDependencyDetector

    detector = ExternalDependencyDetector()
    try:
        repo_path = _authorized_repo_path(repo_path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    deps = detector.detect(repo_path)
    return {
        "repo_path": repo_path,
        "dependencies": [
            {"name": dep.name, "kind": dep.kind, "file": dep.file_path, "line": dep.line}
            for dep in deps
        ],
    }


# ---------------------------------------------------------------------------
# QA Oracle — Phase 1: Code Impact Analysis
# ---------------------------------------------------------------------------


@router.post(
    "/v1/projects/{project_id}/impact-analysis",
    dependencies=[Depends(require_feature("feature_qa_oracle_impact_analysis"))],
)
async def analyze_impact(
    project_id: str,
    request: ImpactAnalysisRequest,
    container: ServiceContainer = Depends(get_service_container),
):
    """Compute the transitive impact closure for a branch.

    Returns 200 with the analysis, or 202 + ``polling_url`` when the work was
    dispatched to a background job. 404 for an unknown branch/baseline/project,
    500 for a git backend failure, 422 for invalid request parameters.
    """
    service = container.get_service("ImpactAnalysisService")
    try:
        result = service.analyze_impact(
            project_id,
            request.branch,
            request.baseline,
            request.depth,
            request.page_size,
            request.page,
        )
    except RefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ImpactAnalysisError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    if result.get("status") == "pending":
        return JSONResponse(status_code=202, content=result)
    return result


@router.get(
    "/v1/analyses/{analysis_id}/status",
    dependencies=[Depends(require_feature("feature_qa_oracle_impact_analysis"))],
)
async def get_analysis_status(
    analysis_id: str,
    container: ServiceContainer = Depends(get_service_container),
) -> dict[str, object]:
    """Poll a background impact-analysis job."""
    queue = container.get_service("AsyncJobQueue")
    status = queue.get_job_status(analysis_id)
    if status.status == "unknown":
        raise HTTPException(status_code=404, detail=f"analysis {analysis_id} not found")
    return {
        "id": status.id,
        "status": status.status,
        "result": status.result,
        "error_msg": status.error_msg,
    }


# ---------------------------------------------------------------------------
# QA Oracle — Phase 3: Test Recommendations + Learning Loop
# ---------------------------------------------------------------------------


def _build_test_plan(
    container: ServiceContainer,
    project_id: str,
    branch: str,
    baseline: str,
    *,
    confidence_threshold: float = 0.0,
    include_regression: bool = True,
    include_external: bool = True,
) -> dict[str, object]:
    impact_service = container.get_service("ImpactAnalysisService")
    try:
        impact = impact_service.analyze_impact(project_id, branch, baseline, depth=5)
    except RefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ImpactAnalysisError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

    commit_message = ""
    try:
        commit_message = impact_service.git_differ.head_commit_message(project_id, branch)
    except Exception:  # pragma: no cover - metadata is best-effort
        commit_message = ""

    engine = container.get_service("TestRecommendationService")
    recs = engine.generate_recommendations(
        impact,
        branch,
        {"project_id": project_id, "commit_message": commit_message},
    )

    recs = [r for r in recs if r["confidence"] >= confidence_threshold]
    if not include_regression:
        recs = [r for r in recs if r["test_type"] != "regression"]
    if not include_external:
        recs = [r for r in recs if r["test_type"] != "external"]

    summary = {
        "baseline": baseline,
        "num_changed": len(impact.get("changed_symbols", [])),
        "num_impacted": impact.get("analysis", {})
        .get("statistics", {})
        .get("impacted_symbols_total", 0),
        "by_type": {
            t: sum(1 for r in recs if r["test_type"] == t)
            for t in ("direct", "transitive", "regression", "external")
        },
    }
    markdown = container.get_service("MarkdownExporterService").export_to_markdown(
        recs, branch, summary
    )
    return {"test_plan": recs, "markdown": markdown, "summary": summary}


@router.post(
    "/v1/projects/{project_id}/branches/{branch}/test-recommendations",
    dependencies=[Depends(require_feature("feature_qa_oracle_test_recommendations"))],
)
async def get_test_recommendations(
    project_id: str,
    branch: str,
    request: TestRecommendationsRequest,
    container: ServiceContainer = Depends(get_service_container),
) -> dict[str, object]:
    return _build_test_plan(
        container,
        project_id,
        branch,
        request.baseline,
        confidence_threshold=request.confidence_threshold,
        include_regression=request.include_regression,
        include_external=request.include_external,
    )


@router.get(
    "/v1/projects/{project_id}/branches/{branch}/export-markdown",
    dependencies=[Depends(require_feature("feature_qa_oracle_test_recommendations"))],
)
async def export_test_recommendations_markdown(
    project_id: str,
    branch: str,
    baseline: str = Query(default="main"),
    container: ServiceContainer = Depends(get_service_container),
) -> Response:
    plan = _build_test_plan(container, project_id, branch, baseline)
    date = datetime.now(timezone.utc).strftime("%Y%m%d")
    filename = f"test-plan-{branch.replace('/', '-')}-{date}.md"
    return Response(
        content=plan["markdown"],
        media_type="text/markdown",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post(
    "/v1/projects/{project_id}/branches/{branch}/mark-bugfix",
    dependencies=[Depends(require_feature("feature_qa_oracle_test_recommendations"))],
)
async def mark_branch_as_bugfix(
    project_id: str,
    branch: str,
    request: MarkBugFixRequest,
    container: ServiceContainer = Depends(get_service_container),
) -> dict[str, object]:
    from app.models.qa_oracle import BranchImpactAnalysis, SymbolChange

    session = container.session
    row = (
        session.query(BranchImpactAnalysis)
        .filter_by(project_id=project_id, branch=branch)
        .order_by(BranchImpactAnalysis.id.desc())
        .first()
    )
    if row is None:
        raise HTTPException(
            status_code=404,
            detail=f"no impact analysis found for {project_id}/{branch}",
        )

    row.is_bug_fix = request.is_bug_fix
    row.is_bug_fix_manual = True
    if request.reason:
        row.error_message = None
    session.commit()

    updated_functions: list[str] = []
    if request.is_bug_fix:
        names = [
            name
            for (name,) in session.query(SymbolChange.symbol_name)
            .filter_by(analysis_id=row.id)
            .all()
        ]
        container.get_service("DefectHistoryService").retroactive_learning(
            project_id, names, True
        )
        updated_functions = names

    return {
        "id": str(row.id),
        "project_id": project_id,
        "branch": branch,
        "is_bug_fix": row.is_bug_fix,
        "detected_by": "manual",
        "defect_history_updated": updated_functions,
    }


# ---------------------------------------------------------------------------
# QA Oracle — Phase 4: Multi-Environment Comparison
# ---------------------------------------------------------------------------


@router.post(
    "/v1/projects/{project_id}/environment-comparison",
    dependencies=[Depends(require_feature("feature_qa_oracle_env_comparison"))],
)
async def compare_environments(
    project_id: str,
    request: EnvironmentComparisonRequest,
    container: ServiceContainer = Depends(get_service_container),
) -> dict[str, object]:
    env_service = container.get_service("EnvironmentComparisonService")
    try:
        return env_service.compare_environments(
            project_id,
            request.from_env,
            request.to_env,
            request.baseline or "main",
        )
    except RefNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ImpactAnalysisError as exc:
        raise HTTPException(status_code=500, detail=str(exc)) from exc

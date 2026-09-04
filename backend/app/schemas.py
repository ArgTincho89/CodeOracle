from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, Field
from typing import Literal


class ProjectRegistrationRequest(BaseModel):
    repo_path: str = Field(min_length=1)
    name: str | None = None


class RepositoryState(BaseModel):
    active: bool
    last_analyzed_at: datetime | None = None
    historical_commits: int = 0


class ProjectIdentity(BaseModel):
    project_id: str
    name: str
    repo_path: str


class ProjectResponse(ProjectIdentity):
    state: RepositoryState


class ProjectListResponse(BaseModel):
    projects: list[ProjectResponse]


class ProjectRegistrationResponse(BaseModel):
    status: str
    project: ProjectResponse


class HistoryFile(BaseModel):
    path: str
    old_path: str | None = None
    new_path: str | None = None
    status: str = "M"
    added: int
    deleted: int
    is_binary: bool = False


class HistoryCommit(BaseModel):
    sha: str
    author: str
    date: str
    summary: str
    parents: list[str] = []
    files_changed: list[HistoryFile]


class ProjectHistoryResponse(BaseModel):
    project_id: str
    repo_path: str
    commits_analyzed: int
    total_commits: int
    limit: int
    offset: int
    has_more: bool
    next_offset: int | None = None
    files_truncated: bool = False
    history: list[HistoryCommit]


class SyncStatusResponse(BaseModel):
    project_id: str
    ref: str
    target_head: str
    state: str
    total_commits: int
    processed_commits: int
    batch_size: int
    cursor_sha: str | None = None
    error: str | None = None


class SyncStartResponse(SyncStatusResponse):
    pass


class AnalysisRequest(BaseModel):
    configuration: dict[str, object] = Field(default_factory=dict)
    profile_name: str | None = None


class AnalysisProfileRequest(BaseModel):
    name: str = Field(min_length=2, max_length=64, pattern=r"^[A-Za-z][A-Za-z0-9_-]*$")
    domain: Literal["DEV", "INT", "PRE"]
    scanner_selection: dict[str, object] = Field(default_factory=dict)
    analyzer_selection: dict[str, object] = Field(default_factory=dict)
    analysis_depth: Literal["shallow", "standard", "deep"] = "standard"
    resource_limits: dict[str, object] = Field(default_factory=dict)
    retention_policy: str = "retain"
    failure_policy: str = "partial"
    enabled: bool = True
    ci_mode: bool = False
    non_interactive: bool = True
    configuration_version: int = Field(default=1, ge=1)


class AnalysisProfileResponse(AnalysisProfileRequest):
    id: int
    project_id: str
    configuration_hash: str
    created_at: datetime
    updated_at: datetime


class AnalysisFileResponse(BaseModel):
    path: str
    status: str
    error: str | None = None
    metrics: dict[str, object] | None = None


class AnalysisResponse(BaseModel):
    project_id: str
    commit_sha: str
    analyzer_version: str
    configuration: dict[str, object]
    profile_name: str = "DEFAULT"
    profile_configuration_hash: str = ""
    profile_configuration_version: int = 1
    status: str
    completeness: str
    files_total: int = 0
    files_limit: int = 200
    files_offset: int = 0
    files_has_more: bool = False
    files_next_offset: int | None = None
    files: list[AnalysisFileResponse]


class ScannerRunRequest(BaseModel):
    tool_name: str = Field(default="dependency-manifest", min_length=1, max_length=128)
    profile_name: str | None = None
    configuration: dict[str, object] = Field(default_factory=dict)


class ScannerFindingResponse(BaseModel):
    id: int
    severity: str
    category: str
    location: str | None = None
    message: str
    evidence: str | None = None


class ScannerRunResponse(BaseModel):
    id: int
    project_id: str
    commit_sha: str
    profile_name: str
    profile_configuration_hash: str
    tool_name: str
    tool_version: str
    configuration_hash: str
    configuration: dict[str, object]
    status: Literal["queued", "running", "completed", "partial", "failed", "timeout", "unsupported"]
    exit_code: int | None = None
    stdout: str
    stderr: str
    error: str | None = None
    created_at: datetime
    updated_at: datetime
    findings: list[ScannerFindingResponse]


class ScannerRunListResponse(BaseModel):
    project_id: str
    runs: list[ScannerRunResponse]


class FeatureResponse(BaseModel):
    project_id: str
    commit_sha: str
    feature_version: str
    features: dict[str, object]
    lineage: dict[str, object]
    profile_name: str = "DEFAULT"
    profile_configuration_hash: str = ""
    profile_configuration_version: int = 1


class RiskAssessmentResponse(BaseModel):
    project_id: str
    commit_sha: str
    assessment_version: str
    risk_score: float
    risk_category: str
    score_kind: str
    cold_start: bool
    dimensions: dict[str, object]
    data_completeness: float
    confidence: float
    data_freshness: dict[str, object]
    profile_name: str = "DEFAULT"
    profile_configuration_hash: str = ""
    profile_configuration_version: int = 1


class EvaluationRequest(BaseModel):
    configuration: dict[str, object] = Field(default_factory=dict)
    profile_name: str | None = None


class EvaluationReportResponse(BaseModel):
    project_id: str
    configuration_hash: str
    configuration: dict[str, object]
    predictor_version: str
    profile_name: str
    profile_configuration_hash: str
    status: str
    data_sufficiency: dict[str, object]
    time_split: dict[str, object]
    metrics: dict[str, object]
    baselines: dict[str, object]
    feature_lineage: dict[str, object]
    predictions: list[dict[str, object]]


class GraphNodeResponse(BaseModel):
    id: str
    label: str
    type: str


class GraphEdgeResponse(BaseModel):
    source: str
    target: str
    type: str


class GraphResponse(BaseModel):
    project_id: str
    commit_sha: str
    analyzer_version: str
    configuration: dict[str, object]
    status: str
    completeness: str
    nodes_total: int | None = None
    nodes_limit: int | None = None
    nodes_offset: int | None = None
    nodes_has_more: bool | None = None
    edges_total: int | None = None
    edges_limit: int | None = None
    edges_offset: int | None = None
    edges_has_more: bool | None = None
    nodes: list[GraphNodeResponse]
    edges: list[GraphEdgeResponse]


class ArtifactAvailability(BaseModel):
    available: bool
    status: str | None = None
    completeness: str | None = None


class CommitDetailResponse(BaseModel):
    project_id: str
    commit: HistoryCommit
    analysis: ArtifactAvailability
    graph: ArtifactAvailability


class ComparisonItems(BaseModel):
    added: list[dict[str, object]]
    removed: list[dict[str, object]]
    changed: list[dict[str, object]]


class ComparisonResponse(BaseModel):
    project_id: str
    base_commit_sha: str
    target_commit_sha: str
    availability: dict[str, ArtifactAvailability]
    completeness: str
    files: ComparisonItems
    nodes: ComparisonItems
    edges: ComparisonItems
    truncated: bool


class DefectLabelInput(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    source: str = "manual"
    confirmed: bool = True
    confidence: float | None = Field(default=None, ge=0, le=1)
    evidence: dict[str, object] = Field(default_factory=dict)


class DefectLocationInput(BaseModel):
    path: str = Field(min_length=1)
    symbol: str | None = None
    line: int | None = Field(default=None, ge=1)


class DefectCreateRequest(BaseModel):
    title: str = Field(min_length=1, max_length=512)
    description: str | None = None
    status: str = "open"
    severity: str | None = None
    categories: list[str] = Field(default_factory=list)
    environments: list[str] = Field(default_factory=list)
    root_cause: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    source: str = "manual"
    provenance: dict[str, object] = Field(default_factory=dict)
    labels: list[str | DefectLabelInput] = Field(default_factory=list)
    fixing_commits: list[str] = Field(default_factory=list)
    affected_paths: list[str] = Field(default_factory=list)
    affected_symbols: list[DefectLocationInput] = Field(default_factory=list)


class DefectUpdateRequest(BaseModel):
    title: str | None = Field(default=None, min_length=1, max_length=512)
    description: str | None = None
    status: str | None = None
    severity: str | None = None
    categories: list[str] | None = None
    environments: list[str] | None = None
    root_cause: str | None = None
    confidence: float | None = Field(default=None, ge=0, le=1)
    source: str | None = None
    provenance: dict[str, object] | None = None
    labels: list[str | DefectLabelInput] | None = None
    fixing_commits: list[str] | None = None
    affected_paths: list[str] | None = None
    affected_symbols: list[DefectLocationInput] | None = None


class DefectResponse(BaseModel):
    id: int
    project_id: str
    title: str
    description: str | None
    status: str
    severity: str | None
    categories: list[str]
    environments: list[str]
    root_cause: str | None
    confidence: float | None
    source: str
    provenance: dict[str, object]
    labels: list[DefectLabelInput]
    fixing_commits: list[str]
    affected_paths: list[str]
    affected_symbols: list[DefectLocationInput]
    created_at: datetime
    updated_at: datetime


class DefectListResponse(BaseModel):
    project_id: str
    defects: list[DefectResponse]


class DefectCandidateResponse(BaseModel):
    id: int
    defect_id: int
    fixing_commit_sha: str
    introducing_commit_sha: str | None
    path: str
    line_start: int | None
    line_end: int | None
    confidence: float
    algorithm_version: str
    status: str
    provenance: dict[str, object]


class DefectCandidateListResponse(BaseModel):
    project_id: str
    candidates: list[DefectCandidateResponse]
    diagnostics: list[dict[str, object]] = Field(default_factory=list)


# ---------------------------------------------------------------------------
# QA Oracle schemas (Phases 0-5)
# ---------------------------------------------------------------------------


class ImpactAnalysisRequest(BaseModel):
    branch: str = Field(min_length=1, max_length=255)
    baseline: str = Field(default="main", min_length=1, max_length=255)
    depth: int = Field(default=5, ge=1, le=10)
    page_size: int = Field(default=100, ge=10, le=500)
    page: int = Field(default=1, ge=1)


class TestRecommendationsRequest(BaseModel):
    baseline: str = Field(default="main", min_length=1, max_length=255)
    confidence_threshold: float = Field(default=0.5, ge=0.0, le=1.0)
    include_regression: bool = True
    include_external: bool = True


class EnvironmentComparisonRequest(BaseModel):
    from_env: str = Field(min_length=1, max_length=50)
    to_env: str = Field(min_length=1, max_length=50)
    baseline: str | None = Field(default=None, min_length=1, max_length=255)
    include_test_recs: bool = True


class MarkBugFixRequest(BaseModel):
    is_bug_fix: bool
    reason: str | None = Field(default=None, max_length=500)


class PaginationSchema(BaseModel):
    page: int
    page_size: int
    total: int
    total_pages: int
    has_next: bool


class SymbolChangeResponse(BaseModel):
    id: int
    symbol_name: str
    symbol_type: str | None
    language: str | None
    file_path: str
    change_type: Literal["added", "modified", "removed"]
    old_signature: str | None
    new_signature: str | None


class ImpactNodeResponse(BaseModel):
    source_symbol_name: str
    target_symbol_name: str
    target_file_path: str | None
    distance: int
    confidence: float
    call_frequency: str | None
    call_count: int


class ChangedSymbolDetailResponse(BaseModel):
    symbol: SymbolChangeResponse
    impact: list[ImpactNodeResponse]
    pagination: PaginationSchema


class ImpactAnalysisSummary(BaseModel):
    changed_files: int = 0
    changed_symbols: int = 0
    changed_external_calls: int = 0
    total_impacted_within_depth: int = 0
    depth_breakdown: dict[str, int] = Field(default_factory=dict)


class ImpactAnalysisResponse(BaseModel):
    id: str
    project_id: str
    branch: str
    baseline: str
    status: str
    computed_at: datetime | None
    analysis: ImpactAnalysisSummary
    changed_symbols: list[ChangedSymbolDetailResponse]
    pagination: PaginationSchema
    polling_url: str | None = None


class TestRecommendationResponse(BaseModel):
    priority: int
    test_type: str
    function_name: str
    file_path: str | None
    language: str | None
    confidence: float
    reason: str | None
    distance: int | None
    call_frequency: str | None
    test_scenarios: list[str] = Field(default_factory=list)
    estimated_effort_minutes: int | None
    external_service: str | None


class BugFixDetection(BaseModel):
    auto_detected: bool
    method: str
    keywords_found: list[str] = Field(default_factory=list)
    manual_override: bool = False


class TestRecommendationsSummary(BaseModel):
    total_recommendations: int = 0
    by_type: dict[str, int] = Field(default_factory=dict)
    total_estimated_effort_minutes: int = 0
    critical_path: list[str] = Field(default_factory=list)
    risk_summary: str | None = None


class TestRecommendationsResponse(BaseModel):
    id: str
    project_id: str
    branch: str
    branch_type: str
    is_bug_fix: bool
    bug_fix_detection: BugFixDetection
    analysis_id: str
    test_plan: list[TestRecommendationResponse]
    summary: TestRecommendationsSummary
    markdown: str


class EnvironmentComparisonDelta(BaseModel):
    new_in_target_env: list[dict[str, object]] = Field(default_factory=list)
    removed_in_target_env: list[dict[str, object]] = Field(default_factory=list)
    common: list[dict[str, object]] = Field(default_factory=list)


class EnvironmentComparisonSummary(BaseModel):
    from_environment: str
    to_environment: str
    from_branch: str
    to_branch: str
    delta: dict[str, object]
    risk_assessment: dict[str, object]
    summary: dict[str, object]


class EnvironmentComparisonResponse(BaseModel):
    id: str
    project_id: str
    comparison: EnvironmentComparisonSummary
    merged_test_recommendations: dict[str, object]
    environment_delta: EnvironmentComparisonDelta


class ErrorResponse(BaseModel):
    error_code: str
    message: str
    details: dict[str, object] | None = None

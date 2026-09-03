const API_BASE = 'http://localhost:8000/api';

export type Project = {
  project_id: string;
  name: string;
  repo_path: string;
  state: { active: boolean; historical_commits: number; last_analyzed_at?: string | null };
};

export type HistoryFile = { path: string; old_path?: string | null; new_path?: string | null; status: string; added: number; deleted: number; is_binary?: boolean };
export type Commit = { sha: string; author: string; date: string; summary: string; parents: string[]; files_changed: HistoryFile[] };
export type GraphSnapshot = { project_id: string; commit_sha: string; analyzer_version: string; configuration: Record<string, unknown>; status: string; completeness: string; nodes: Array<{ id: string; label: string; type: string }>; edges: Array<{ source: string; target: string; type: string }> };
export type ArtifactAvailability = { available: boolean; status?: string | null; completeness?: string | null };
export type CommitDetail = { project_id: string; commit: Commit; analysis: ArtifactAvailability; graph: ArtifactAvailability };
export type Analysis = { status: string; completeness: string; files: Array<{ path: string; status: string; error?: string | null }> };
export type Features = { features: Record<string, unknown>; lineage: Record<string, unknown>; feature_version: string };
export type RiskDimension = { score: number | null; category: string; factors: string[]; evidence: Array<Record<string, unknown>>; reason?: string };
export type RiskAssessment = { risk_score: number; risk_category: string; score_kind: string; cold_start: boolean; dimensions: { security_risk: RiskDimension; regression_risk: RiskDimension; test_impact_risk: RiskDimension; dependency_risk: RiskDimension }; data_completeness: number; confidence: number };
export type ScannerRun = { id: number; tool_name: string; status: string; findings: Array<{ severity: string; category: string; message: string }> };
export type Comparison = { base_commit_sha: string; target_commit_sha: string; availability: Record<string, ArtifactAvailability>; completeness: string; files: { added: unknown[]; removed: unknown[]; changed: unknown[] }; nodes: { added: unknown[]; removed: unknown[]; changed: unknown[] }; edges: { added: unknown[]; removed: unknown[]; changed: unknown[] }; truncated: boolean };
export type HistoryResponse = { project_id: string; repo_path: string; commits_analyzed: number; total_commits: number; limit: number; offset: number; has_more: boolean; next_offset?: number | null; history: Commit[] };
export type SyncStatus = { project_id: string; ref: string; target_head: string; state: string; total_commits: number; processed_commits: number; batch_size: number; cursor_sha?: string | null; error?: string | null };
export type ExternalDependency = { name: string; kind: string; file: string; line: number };

async function request<T>(path: string, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, { signal });
  if (!response.ok) throw new Error(`${response.status}: ${await response.text()}`);
  return response.json() as Promise<T>;
}

async function mutate<T>(path: string, body?: unknown, signal?: AbortSignal): Promise<T> {
  const response = await fetch(`${API_BASE}${path}`, {
    method: 'POST',
    headers: body === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: body === undefined ? undefined : JSON.stringify(body),
    signal,
  });
  if (!response.ok) throw new Error(`${response.status}: ${await response.text()}`);
  return response.json() as Promise<T>;
}

const scoped = (projectId: string, suffix: string) => `/projects/${encodeURIComponent(projectId)}${suffix}`;
const commitPath = (projectId: string, sha: string, suffix = '') => scoped(projectId, `/commits/${encodeURIComponent(sha)}${suffix}`);

export const listProjects = (signal?: AbortSignal) => request<{ projects: Project[] }>('/projects', signal);
export const getHistory = (projectId: string, signal?: AbortSignal, limit = 200, offset = 0) => request<HistoryResponse>(`/projects/history?project_id=${encodeURIComponent(projectId)}&limit=${limit}&offset=${offset}`, signal);
export const getExternalDependencies = (repoPath: string, signal?: AbortSignal) => request<{ dependencies: ExternalDependency[] }>(`/external-deps?repo_path=${encodeURIComponent(repoPath)}`, signal);
export const getSyncStatus = (projectId: string, signal?: AbortSignal) => request<SyncStatus>(`/projects/history/sync/status?project_id=${encodeURIComponent(projectId)}`, signal);
export const startSync = (projectId: string, ref = 'HEAD', batchSize = 50, signal?: AbortSignal) => mutate<SyncStatus>(`/projects/history/sync?project_id=${encodeURIComponent(projectId)}&ref=${encodeURIComponent(ref)}&batch_size=${batchSize}`, undefined, signal);
export const getCommitDetail = (projectId: string, sha: string, signal?: AbortSignal) => request<CommitDetail>(commitPath(projectId, sha), signal);
export const getGraphSnapshot = (projectId: string, sha: string, signal?: AbortSignal) => request<GraphSnapshot>(commitPath(projectId, sha, '/graph'), signal);
export const getAnalysis = (projectId: string, sha: string, signal?: AbortSignal) => request<Analysis>(commitPath(projectId, sha, '/analysis'), signal);
export const runAnalysis = (projectId: string, sha: string, profileName?: string, configuration: Record<string, unknown> = {}, signal?: AbortSignal) => mutate<Analysis>(commitPath(projectId, sha, '/analysis'), { profile_name: profileName, configuration }, signal);
export const getFeatures = (projectId: string, sha: string, signal?: AbortSignal) => request<Features>(commitPath(projectId, sha, '/features'), signal);
export const runFeatures = (projectId: string, sha: string, profileName?: string, signal?: AbortSignal) => mutate<Features>(`${commitPath(projectId, sha, '/features')}?profile_name=${encodeURIComponent(profileName ?? '')}`, undefined, signal);
export const getRisk = (projectId: string, sha: string, signal?: AbortSignal) => request<RiskAssessment>(commitPath(projectId, sha, '/risk'), signal);
export const runRisk = (projectId: string, sha: string, profileName?: string, signal?: AbortSignal) => mutate<RiskAssessment>(`${commitPath(projectId, sha, '/risk')}?profile_name=${encodeURIComponent(profileName ?? '')}`, undefined, signal);
export const runGraphSnapshot = (projectId: string, sha: string, configuration: Record<string, unknown> = {}, signal?: AbortSignal) => mutate<GraphSnapshot>(commitPath(projectId, sha, '/graph'), { configuration }, signal);
export const getScannerRuns = (projectId: string, sha: string, signal?: AbortSignal) => request<{ project_id: string; runs: ScannerRun[] }>(scoped(projectId, `/commits/${encodeURIComponent(sha)}/scanner-runs`), signal);
export const runScanner = (projectId: string, sha: string, toolName = 'dependency-manifest', profileName?: string, configuration: Record<string, unknown> = {}, signal?: AbortSignal) => mutate<ScannerRun>(commitPath(projectId, sha, '/scanner-runs'), { tool_name: toolName, profile_name: profileName, configuration }, signal);
export const compareCommits = (projectId: string, baseSha: string, targetSha: string, signal?: AbortSignal) => request<Comparison>(scoped(projectId, `/commits/compare?base_sha=${encodeURIComponent(baseSha)}&target_sha=${encodeURIComponent(targetSha)}`), signal);

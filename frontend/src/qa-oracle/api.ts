// QA Oracle (Phase 1-4) API client.
const API_BASE = 'http://localhost:8000/api';

export type ImpactNode = {
  source_symbol: string;
  target_symbol: string;
  distance: number;
  confidence: number;
  call_frequency: number | string | null;
};

export type ChangedSymbol = {
  name: string;
  change_type: string;
  file_path: string | null;
  old_signature: string | null;
  new_signature: string | null;
};

export type ContractAnalysis = {
  symbol: string;
  file_path: string | null;
  change_kind: 'breaking' | 'compatible' | 'deprecated';
  reason: string;
  details: Record<string, unknown>;
};

export type ImpactAnalysisResult = {
  id: string | null;
  status: string;
  analysis: {
    impacted_nodes: ImpactNode[];
    statistics: Record<string, unknown>;
    cached: boolean;
  } | null;
  changed_symbols: ChangedSymbol[] | string[];
  contract_analysis: ContractAnalysis[];
  deprecation_info: Array<Record<string, unknown>>;
  external_api_calls: Array<Record<string, unknown>>;
  pagination: {
    page: number;
    page_size: number;
    total: number;
    total_pages: number;
    has_next: boolean;
  } | null;
  polling_url: string | null;
};

export type TestRecommendation = {
  function_name: string;
  file_path: string | null;
  test_type: 'direct' | 'transitive' | 'regression' | 'external';
  distance: number;
  confidence: number;
  change_kind: string;
  bug_count: number;
  reason: string;
  scenarios: string[];
  estimated_effort_minutes: number;
  priority: 'high' | 'medium' | 'low';
};

export type TestPlan = {
  test_plan: TestRecommendation[];
  markdown: string;
  summary: Record<string, unknown>;
};

export type EnvironmentComparison = {
  from_env_summary: Record<string, unknown>;
  to_env_summary: Record<string, unknown>;
  merged_test_plan: TestRecommendation[];
  delta: {
    added: TestRecommendation[];
    removed: TestRecommendation[];
    changed: Array<{ function_name: string; from_confidence: number; to_confidence: number }>;
  };
  risk_level: 'GREEN' | 'YELLOW' | 'RED';
  risk: {
    risk_level: string;
    avg_confidence: number;
    breaking_count: number;
    deprecation_count: number;
    external_api_count: number;
    summary: string;
  };
};

export type MarkBugfixResult = {
  id: string;
  project_id: string;
  branch: string;
  is_bug_fix: boolean;
  detected_by: string;
  defect_history_updated: string[];
};

async function send<T>(
  path: string,
  init: Omit<RequestInit, 'body'> & { body?: unknown } = {},
  signal?: AbortSignal,
): Promise<T> {
  const { body, ...rest } = init;
  const response = await fetch(`${API_BASE}${path}`, {
    ...rest,
    signal,
    headers:
      body === undefined
        ? rest.headers
        : { 'Content-Type': 'application/json', ...rest.headers },
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (!response.ok) {
    let detail = await response.text();
    try {
      detail = JSON.parse(detail).detail ?? detail;
    } catch {
      /* keep raw text */
    }
    throw new Error(`${response.status}: ${detail}`);
  }
  return response.json() as Promise<T>;
}

const project = (id: string) => `/v1/projects/${encodeURIComponent(id)}`;
const branchScope = (id: string, branch: string) =>
  `${project(id)}/branches/${encodeURIComponent(branch)}`;

export function analyzeImpact(
  projectId: string,
  branch: string,
  baseline = 'main',
  opts: { depth?: number; page?: number; page_size?: number } = {},
  signal?: AbortSignal,
): Promise<ImpactAnalysisResult> {
  return send(
    `${project(projectId)}/impact-analysis`,
    { method: 'POST', body: { branch, baseline, depth: opts.depth ?? 5, page: opts.page ?? 1, page_size: opts.page_size ?? 100 } },
    signal,
  );
}

export function getTestRecommendations(
  projectId: string,
  branch: string,
  opts: { baseline?: string; confidence_threshold?: number; include_regression?: boolean; include_external?: boolean } = {},
  signal?: AbortSignal,
): Promise<TestPlan> {
  return send(
    `${branchScope(projectId, branch)}/test-recommendations`,
    {
      method: 'POST',
      body: {
        baseline: opts.baseline ?? 'main',
        confidence_threshold: opts.confidence_threshold ?? 0.5,
        include_regression: opts.include_regression ?? true,
        include_external: opts.include_external ?? true,
      },
    },
    signal,
  );
}

export function exportMarkdownUrl(projectId: string, branch: string, baseline = 'main'): string {
  return `${API_BASE}${branchScope(projectId, branch)}/export-markdown?baseline=${encodeURIComponent(baseline)}`;
}

export function markBugfix(
  projectId: string,
  branch: string,
  isBugFix: boolean,
  reason?: string,
  signal?: AbortSignal,
): Promise<MarkBugfixResult> {
  return send(
    `${branchScope(projectId, branch)}/mark-bugfix`,
    { method: 'POST', body: { is_bug_fix: isBugFix, reason } },
    signal,
  );
}

export function compareEnvironments(
  projectId: string,
  fromEnv: string,
  toEnv: string,
  baseline = 'main',
  signal?: AbortSignal,
): Promise<EnvironmentComparison> {
  return send(
    `${project(projectId)}/environment-comparison`,
    { method: 'POST', body: { from_env: fromEnv, to_env: toEnv, baseline } },
    signal,
  );
}

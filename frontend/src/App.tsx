import { lazy, Suspense, useEffect, useMemo, useRef, useState } from 'react';
import {
  compareCommits,
  getAnalysis,
  getCommitDetail,
  getFeatures,
  getExternalDependencies,
  getGraphSnapshot,
  getHistory,
  getRisk,
  getScannerRuns,
  getSyncStatus,
  listProjects,
  runAnalysis,
  runFeatures,
  runGraphSnapshot,
  runRisk,
  runScanner,
  startSync,
  type Analysis,
  type Comparison,
  type Features,
  type RiskDimension,
  type ScannerRun,
  type SyncStatus,
} from './api';
import type { ForceGraphMethods } from 'react-force-graph-3d';
import { QaOracleDashboard } from './qa-oracle/Dashboard';

type NodeItem = {
  id: string;
  label: string;
  type: string;
};

type EdgeItem = {
  source: string;
  target: string;
  type: string;
};

type RiskSummary = {
  risk_score: number;
  risk_category: string;
  cold_start: boolean;
  confidence: number;
  data_completeness: number;
  dimensions: {
    security_risk: RiskDimension;
    regression_risk: RiskDimension;
    test_impact_risk: RiskDimension;
    dependency_risk: RiskDimension;
  };
};

type ProjectEntry = {
  project_id: string;
  name: string;
  repo_path: string;
  state: { active: boolean; historical_commits: number; last_analyzed_at?: string | null };
};

type HistoryEntry = {
  sha: string;
  author: string;
  date: string;
  summary: string;
  files_changed: Array<{ path: string; added: number; deleted: number; status?: string }>;
};

type GraphStatus = 'changed' | 'added' | 'removed' | 'impacted' | 'unchanged';

type GraphNode = NodeItem & {
  risk: number;
  color: string;
  val: number;
  files: string[];
  fileCount: number;
  status: GraphStatus;
  x?: number;
  y?: number;
};

type GraphLink = {
  source: string;
  target: string;
  type: string;
  color: string;
  value: number;
  status: GraphStatus;
};

const DEFAULT_REPO = '';

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

const getRiskColor = (risk: number) => {
  if (risk >= 80) return '#ff5a5f';
  if (risk >= 60) return '#ff9f43';
  if (risk >= 35) return '#ffd166';
  return '#4ecdc4';
};

const normalizePath = (value: string) => value.trim().replace(/\\/g, '/').toLowerCase();

// Three meaningful buckets for impact review:
//   modificado (amarillo) — el código de ese archivo cambió
//   impactado  (rojo)     — el archivo no cambió pero depende de uno que sí
//   sin cambios (gris)    — ni cambiado ni impactado
const statusColors: Record<GraphStatus, string> = {
  changed: '#facc15',
  added: '#facc15',
  removed: '#94a3b8',
  impacted: '#ef4444',
  unchanged: '#64748b',
};

const statusLabels: Record<GraphStatus, string> = {
  changed: 'Modificado',
  added: 'Modificado (nuevo)',
  removed: 'Eliminado',
  impacted: 'Impactado',
  unchanged: 'Sin cambios',
};

const legendItems: { key: GraphStatus; label: string }[] = [
  { key: 'unchanged', label: 'Sin cambios' },
  { key: 'changed', label: 'Modificado' },
  { key: 'impacted', label: 'Impactado (depende de un cambio)' },
];

const edgeKey = (source: string, target: string, type: string) => `${source}::${target}::${type}`;

const ForceGraph3D = lazy(() => import('react-force-graph-3d')) as typeof import('react-force-graph-3d').default;

export default function App() {
  const [repoPath, setRepoPath] = useState(DEFAULT_REPO);
  const [projectName, setProjectName] = useState('');
  const [oracleView, setOracleView] = useState(false);
  const [nodes, setNodes] = useState<NodeItem[]>([]);
  const [edges, setEdges] = useState<EdgeItem[]>([]);
  const [risk, setRisk] = useState<RiskSummary | null>(null);
  const [externalDeps, setExternalDeps] = useState<Array<{ name: string; kind: string; file: string; line: number }>>([]);
  const [projects, setProjects] = useState<ProjectEntry[]>([]);
  const [selectedProject, setSelectedProject] = useState<string>('');
  const [historyInfo, setHistoryInfo] = useState<{ commits_analyzed: number; history: HistoryEntry[] } | null>(null);
  const [selectedCommit, setSelectedCommit] = useState<string>('');
  const [selectedNode, setSelectedNode] = useState<GraphNode | null>(null);
  const [graphFilter, setGraphFilter] = useState<'all' | 'at-risk' | 'changed'>('all');
  const [loading, setLoading] = useState(false);
  const [analyzing, setAnalyzing] = useState(false);
  const [syncStatus, setSyncStatus] = useState<SyncStatus | null>(null);
  const [commitDetail, setCommitDetail] = useState<Awaited<ReturnType<typeof getCommitDetail>> | null>(null);
  const [analysis, setAnalysis] = useState<Analysis | null>(null);
  const [features, setFeatures] = useState<Features | null>(null);
  const [scannerRuns, setScannerRuns] = useState<ScannerRun[]>([]);
  const [comparison, setComparison] = useState<Comparison | null>(null);
  const [comparisonBase, setComparisonBase] = useState('');
  const [comparisonTarget, setComparisonTarget] = useState('');
  const [comparisonLoading, setComparisonLoading] = useState(false);
  const [pipelineMessage, setPipelineMessage] = useState('');
  const [pipelineError, setPipelineError] = useState<string | null>(null);
  const requestId = useRef(0);
  const pipelineRequestId = useRef(0);
  const pipelineController = useRef<AbortController | null>(null);
  const comparisonRequestId = useRef(0);
  const graphRef = useRef<ForceGraphMethods<GraphNode, GraphLink>>();
  const graphWrapRef = useRef<HTMLDivElement | null>(null);
  const [graphSize, setGraphSize] = useState({ width: 0, height: 0 });
  const [buildingSnapshot, setBuildingSnapshot] = useState(false);

  useEffect(() => {
    const element = graphWrapRef.current;
    if (!element) return;
    const measure = () =>
      setGraphSize({ width: element.clientWidth, height: element.clientHeight });
    measure();
    const observer = new ResizeObserver(measure);
    observer.observe(element);
    return () => observer.disconnect();
  }, [nodes.length, loading]);

  const fitGraph = () => graphRef.current?.zoomToFit(500, 60);

  const readCamera = (): { x: number; y: number; z: number } => {
    const graph = graphRef.current;
    const getter = graph?.cameraPosition as unknown as
      | (() => { x: number; y: number; z: number })
      | undefined;
    return getter ? getter() : { x: 0, y: 0, z: 320 };
  };

  const orbitCamera = (deltaAzimuthDeg: number, deltaPolarDeg: number) => {
    const graph = graphRef.current;
    if (!graph) return;
    const { x, y, z } = readCamera();
    const radius = Math.max(Math.hypot(x, y, z), 1);
    let azimuth = Math.atan2(x, z) + (deltaAzimuthDeg * Math.PI) / 180;
    let polar = Math.acos(Math.min(1, Math.max(-1, y / radius))) + (deltaPolarDeg * Math.PI) / 180;
    polar = Math.min(Math.PI - 0.05, Math.max(0.05, polar));
    graph.cameraPosition(
      {
        x: radius * Math.sin(polar) * Math.sin(azimuth),
        y: radius * Math.cos(polar),
        z: radius * Math.sin(polar) * Math.cos(azimuth),
      },
      { x: 0, y: 0, z: 0 },
      300,
    );
  };

  const zoomCamera = (factor: number) => {
    const graph = graphRef.current;
    if (!graph) return;
    const { x, y, z } = readCamera();
    graph.cameraPosition({ x: x * factor, y: y * factor, z: z * factor }, { x: 0, y: 0, z: 0 }, 300);
  };

  const resetCamera = () => {
    graphRef.current?.cameraPosition({ x: 0, y: 0, z: 320 }, { x: 0, y: 0, z: 0 }, 500);
    window.setTimeout(fitGraph, 520);
  };

  const refreshProjects = async () => {
    try {
      const { projects: list } = await listProjects();
      setProjects(list);
      if (!selectedProject && list.length > 0) {
        setSelectedProject(list[0].project_id);
      }
    } catch (error) {
      console.error('Failed to load project registry', error);
    }
  };

const saveProject = async () => {
    const pathToSave = repoPath.trim() || DEFAULT_REPO;
    if (!pathToSave) return;
    setPipelineError(null);
    try {
      const nameToSave = projectName.trim() || 'My project';
      const response = await fetch('http://localhost:8000/api/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: nameToSave, repo_path: pathToSave }),
      });
      if (!response.ok) {
        let detail = `HTTP ${response.status}`;
        try {
          detail = (await response.json()).detail ?? detail;
        } catch {
          /* keep the status */
        }
        setPipelineError(`No se pudo guardar el proyecto: ${detail}`);
        return;
      }
      const saved = await response.json();
      setSelectedProject(saved.project?.project_id || selectedProject);
      await refreshProjects();
    } catch (error) {
      setPipelineError(
        `No se pudo guardar el proyecto: ${
          error instanceof Error ? error.message : 'error de red / CORS'
        }`,
      );
    }
  };

  const bootstrapHistory = async (projectId = selectedProject, activeRequest = requestId.current) => {
    if (!projectId) return;
    try {
      const json = await getHistory(projectId);
      if (activeRequest !== requestId.current) return;
      const history = (json.history ?? []) as HistoryEntry[];
      setHistoryInfo({ commits_analyzed: json.commits_analyzed ?? history.length, history });
      const status = await getSyncStatus(projectId).catch(() => null);
      if (activeRequest !== requestId.current) return;
      setSyncStatus(status);
      if (history.length > 0) {
        setSelectedCommit((current) => history.some((entry) => entry.sha === current) ? current : history[history.length - 1].sha);
      }
    } catch (error) {
      console.error('Failed to bootstrap project history', error);
      if (activeRequest !== requestId.current) return;
      setHistoryInfo({ commits_analyzed: 0, history: [] });
      setSyncStatus(null);
    }
  };

  const loadCommit = async (projectId: string, sha: string) => {
    const id = ++requestId.current;
    const controller = new AbortController();
    try {
      const results = await Promise.allSettled([
        getCommitDetail(projectId, sha, controller.signal),
        getGraphSnapshot(projectId, sha, controller.signal),
        getAnalysis(projectId, sha, controller.signal),
        getFeatures(projectId, sha, controller.signal),
        getRisk(projectId, sha, controller.signal),
        getScannerRuns(projectId, sha, controller.signal),
      ]);
      if (id !== requestId.current) return;
      const [detail, graph, nextAnalysis, nextFeatures, nextRisk, scanners] = results;
      setCommitDetail(detail.status === 'fulfilled' ? detail.value : null);
      setNodes(graph.status === 'fulfilled' ? graph.value.nodes : []);
      setEdges(graph.status === 'fulfilled' ? graph.value.edges : []);
      setAnalysis(nextAnalysis.status === 'fulfilled' ? nextAnalysis.value : null);
      setFeatures(nextFeatures.status === 'fulfilled' ? nextFeatures.value : null);
      setRisk(nextRisk.status === 'fulfilled'
        ? {
            risk_score: nextRisk.value.risk_score,
            risk_category: nextRisk.value.risk_category,
            cold_start: nextRisk.value.cold_start ?? false,
            confidence: nextRisk.value.confidence ?? 1,
            data_completeness: nextRisk.value.data_completeness ?? 0,
            dimensions: nextRisk.value.dimensions ?? {
              security_risk: { score: null, category: 'unavailable', factors: [], evidence: [] },
              regression_risk: { score: null, category: 'unavailable', factors: [], evidence: [] },
              test_impact_risk: { score: null, category: 'unavailable', factors: [], evidence: [] },
              dependency_risk: { score: null, category: 'unavailable', factors: [], evidence: [] },
            },
          }
        : null);
      setScannerRuns(scanners.status === 'fulfilled' ? scanners.value.runs : []);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  };

  const analyzeSelectedCommit = async () => {
    if (!selectedProject || !selectedCommit) return;
    setBuildingSnapshot(true);
    setPipelineError(null);
    try {
      await runGraphSnapshot(selectedProject, selectedCommit, {});
      await runAnalysis(selectedProject, selectedCommit, undefined, {}).catch(() => undefined);
      await loadCommit(selectedProject, selectedCommit);
    } catch (error) {
      setPipelineError(
        `No se pudo analizar el commit: ${error instanceof Error ? error.message : 'error'}`,
      );
    } finally {
      setBuildingSnapshot(false);
    }
  };

  const loadProject = async (targetRepo: string, projectId = selectedProject) => {
    const id = ++requestId.current;
    setLoading(true);
    setSelectedNode(null);
    setNodes([]);
    setEdges([]);
    setRisk(null);
    setAnalysis(null);
    setFeatures(null);
    setCommitDetail(null);
    setComparison(null);
    try {
      await Promise.all([
        bootstrapHistory(projectId, id),
        getExternalDependencies(targetRepo).then((result) => {
          if (id === requestId.current) setExternalDeps(result.dependencies);
        }).catch(() => {
          if (id === requestId.current) setExternalDeps([]);
        }),
      ]);
    } catch (error) {
      if (id !== requestId.current) return;
      console.error('Failed to load CodeOracle data', error);
      setNodes([]);
      setEdges([]);
      setRisk(null);
      setExternalDeps([]);
      setHistoryInfo({ commits_analyzed: 0, history: [] });
      setSyncStatus(null);
    } finally {
      if (id === requestId.current) setLoading(false);
    }
  };

  const syncCurrentRef = async (projectId: string, signal: AbortSignal, isActive: () => boolean) => {
    let status = await startSync(projectId, 'HEAD', 50, signal);
    while (status.state === 'queued' || status.state === 'running' || status.state === 'partial') {
      if (!isActive()) throw new DOMException('Analysis request was superseded', 'AbortError');
      setSyncStatus(status);
      setPipelineMessage(`Syncing current HEAD (${status.processed_commits}/${status.total_commits})`);
      await new Promise((resolve) => window.setTimeout(resolve, 500));
      status = await getSyncStatus(projectId, signal);
    }
    if (!isActive()) throw new DOMException('Analysis request was superseded', 'AbortError');
    setSyncStatus(status);
    if (status.state !== 'completed') throw new Error(status.error || `Synchronization ${status.state}`);
    return status.target_head;
  };

  const analyzeCurrentProject = async () => {
    if (!selectedProject) return;
    const projectId = selectedProject;
    const id = ++pipelineRequestId.current;
    pipelineController.current?.abort();
    const controller = new AbortController();
    pipelineController.current = controller;
    const isActive = () => id === pipelineRequestId.current && projectId === selectedProject;
    setAnalyzing(true);
    setPipelineError(null);
    setPipelineMessage('Synchronizing current HEAD...');
    try {
      const headSha = await syncCurrentRef(projectId, controller.signal, isActive);
      if (!isActive()) return;

      setPipelineMessage('Refreshing persisted history...');
      const historyResponse = await getHistory(projectId, controller.signal);
      if (!isActive()) return;
      const history = (historyResponse.history ?? []) as HistoryEntry[];
      setHistoryInfo({ commits_analyzed: historyResponse.commits_analyzed ?? history.length, history });
      if (!history.some((entry) => entry.sha === headSha)) throw new Error('Synchronized HEAD is not present in persisted history.');
      setSelectedCommit(headSha);

      setPipelineMessage('Building analysis artifacts...');
      const prerequisiteResults = await Promise.allSettled([
        runAnalysis(projectId, headSha, undefined, {}, controller.signal),
        runGraphSnapshot(projectId, headSha, {}, controller.signal),
      ]);
      if (!isActive()) return;
      setPipelineMessage('Calculating features, risk, and scanners...');
      const derivedResults = await Promise.allSettled([
        runFeatures(projectId, headSha, undefined, controller.signal),
        runRisk(projectId, headSha, undefined, controller.signal),
        runScanner(projectId, headSha, 'dependency-manifest', undefined, {}, controller.signal),
      ]);
      if (!isActive()) return;
      const failures = [...prerequisiteResults, ...derivedResults].filter((result) => result.status === 'rejected');
      if (failures.length > 0) {
        setPipelineError(`${failures.length} artifact${failures.length === 1 ? '' : 's'} failed. Retry to complete the current commit.`);
      }
      setPipelineMessage(failures.length > 0 ? 'Analysis completed with partial results.' : 'Analysis completed.');
      await loadCommit(projectId, headSha);
    } catch (error) {
      if (!isActive() || (error instanceof DOMException && error.name === 'AbortError')) return;
      console.error('Failed to analyze current project', error);
      setPipelineError(error instanceof Error ? error.message : 'Analysis failed.');
      setPipelineMessage('Analysis failed.');
    } finally {
      if (pipelineController.current === controller) pipelineController.current = null;
      setAnalyzing(false);
    }
  };

  const selectedCommitEntry = useMemo(
    () => historyInfo?.history.find((entry) => entry.sha === selectedCommit) ?? historyInfo?.history[historyInfo.history.length - 1] ?? null,
    [historyInfo, selectedCommit],
  );

  const changedFiles = useMemo(() => {
    return new Set(
      (selectedCommitEntry?.files_changed ?? []).map((file) => normalizePath(file.path)),
    );
  }, [selectedCommitEntry]);

  const graphData = useMemo(() => {
    const riskMap = new Map<string, number>();

    const resolveModuleKey = (nodeId: string) => {
      if (nodeId.startsWith('external:')) {
        return 'external';
      }

      const raw = nodeId.replace(/^file:|^function:|^class:/, '');
      const hasSymbolDelimiter = (raw.match(/:/g) || []).length > 1;
      const cleaned = hasSymbolDelimiter ? raw.slice(0, raw.lastIndexOf(':')) : raw;

      const pathSource = cleaned.replace(/^[A-Za-z]:/, '').replace(/^[\\/]+/, '');
      const segments = pathSource.split(/[\\/]+/).filter(Boolean);
      if (segments.length === 0) {
        return 'root';
      }

      const idx = segments.findIndex((segment) => ['src', 'app', 'backend', 'frontend', 'lib', 'services', 'api', 'modules', 'components', 'routes', 'views'].includes(segment.toLowerCase()));
      const baseSegments = idx >= 0 ? segments.slice(idx, Math.min(idx + 2, segments.length)) : segments.slice(0, Math.min(2, segments.length));
      return baseSegments.join('/');
    };

    const moduleFiles = new Map<string, Set<string>>();
    const moduleStatuses = new Map<string, GraphStatus>();
    const statusPriority: Record<GraphStatus, number> = { unchanged: 0, impacted: 1, added: 2, changed: 3, removed: 4 };

    const fileStatus = (filePath: string): GraphStatus | null => {
      const file = (selectedCommitEntry?.files_changed ?? []).find((entry) => {
        const changedPath = normalizePath(entry.path);
        const normalized = normalizePath(filePath);
        return normalized.includes(changedPath) || changedPath.includes(normalized);
      });
      if (!file) return null;
      const status = (file.status ?? 'M').toLowerCase();
      if (status.startsWith('a')) return 'added';
      if (status.startsWith('d')) return 'removed';
      return 'changed';
    };

    nodes.forEach((node) => {
      const nodeId = normalizePath(node.id);
      let score = 24;

      if (node.type === 'external') {
        score = 60;
      }

      if (node.type === 'file' || node.type === 'function' || node.type === 'class') {
        const directHit = Array.from(changedFiles).some((filePath) => nodeId.includes(filePath) || filePath.includes(nodeId));
        if (directHit) {
          score = 92;
        } else if (changedFiles.size > 0) {
          const indirect = Array.from(changedFiles).some((filePath) => filePath.includes('src') || filePath.includes('app'));
          score = indirect ? 45 : 28;
        }
      }

      riskMap.set(node.id, clamp(score, 5, 100));

      const moduleKey = resolveModuleKey(node.id);
      const directStatus = fileStatus(node.id);
      if (directStatus && statusPriority[directStatus] > statusPriority[moduleStatuses.get(moduleKey) ?? 'unchanged']) {
        moduleStatuses.set(moduleKey, directStatus);
      }
      if (!moduleFiles.has(moduleKey)) {
        moduleFiles.set(moduleKey, new Set());
      }
      const fileEntry = nodeId.replace(/^file:/, '').replace(/^function:/, '').replace(/^class:/, '').replace(/:[^/\\]+$/, '');
      const fileName = fileEntry || node.label || node.id;
      if (fileName && fileName !== moduleKey) {
        moduleFiles.get(moduleKey)?.add(fileName);
      }
    });

    const moduleNodes = new Map<string, GraphNode>();
    const moduleLinks = new Map<string, GraphLink>();

    nodes.forEach((node) => {
      const moduleKey = resolveModuleKey(node.id);
      const current = moduleNodes.get(moduleKey) ?? {
        id: moduleKey,
        label: moduleKey.split('/').pop() ?? moduleKey,
        type: node.type === 'external' ? 'external' : 'module',
        risk: 0,
        color: '#4ecdc4',
        val: 18,
        files: [],
        fileCount: 0,
        status: moduleStatuses.get(moduleKey) ?? 'unchanged',
      } as GraphNode;

      const riskValue = riskMap.get(node.id) ?? 18;
      current.risk = Math.max(current.risk, riskValue);
      current.color = getRiskColor(current.risk);
      current.val = Math.max(current.val, node.type === 'file' ? 12 : node.type === 'function' ? 8 : node.type === 'external' ? 7 : 5);
      const moduleFileSet = moduleFiles.get(moduleKey) ?? new Set<string>();
      current.files = Array.from(moduleFileSet).slice(0, 8);
      current.fileCount = current.files.length;
      current.status = moduleStatuses.get(moduleKey) ?? current.status;
      current.color = statusColors[current.status];
      moduleNodes.set(moduleKey, current);
    });

    edges.forEach((edge) => {
      const sourceKey = resolveModuleKey(edge.source);
      const targetKey = resolveModuleKey(edge.target);
      if (sourceKey === targetKey) {
        return;
      }
      const key = `${sourceKey}::${targetKey}`;
      const existing = moduleLinks.get(key) ?? {
        source: sourceKey,
        target: targetKey,
        type: edge.type,
        color: '#4ecdc4',
        value: 0,
        status: 'unchanged',
      } as GraphLink;

      const sourceRisk = riskMap.get(edge.source) ?? 18;
      const targetRisk = riskMap.get(edge.target) ?? 18;
      const merged = Math.max(sourceRisk, targetRisk);
      existing.value += edge.type === 'imports' ? 2.2 : 1.4;
      existing.color = merged >= 80 ? '#ff5a5f' : merged >= 60 ? '#ff9f43' : '#4ecdc4';
      existing.status = existing.status === 'unchanged' && (moduleStatuses.get(sourceKey) ?? 'unchanged') === 'unchanged' && (moduleStatuses.get(targetKey) ?? 'unchanged') === 'unchanged' ? 'unchanged' : 'impacted';
      moduleLinks.set(key, existing);
    });

    moduleLinks.forEach((link) => {
      if (link.status === 'impacted') return;
      const sourceStatus = moduleStatuses.get(link.source) ?? 'unchanged';
      const targetStatus = moduleStatuses.get(link.target) ?? 'unchanged';
      if (sourceStatus !== 'unchanged' || targetStatus !== 'unchanged') link.status = 'impacted';
    });

    moduleLinks.forEach((link) => {
      if (link.status !== 'impacted') return;
      if (!moduleStatuses.has(link.source)) moduleStatuses.set(link.source, 'impacted');
      if (!moduleStatuses.has(link.target)) moduleStatuses.set(link.target, 'impacted');
    });
    moduleNodes.forEach((node) => {
      node.status = moduleStatuses.get(node.id) ?? 'unchanged';
      node.color = statusColors[node.status];
    });

    let dimensionedNodes = Array.from(moduleNodes.values())
      .sort((a, b) => (b.risk + (b.val ?? 0)) - (a.risk + (a.val ?? 0)))
      .slice(0, 24);

    if (graphFilter === 'at-risk') {
      dimensionedNodes = dimensionedNodes.filter((node) => node.risk >= 60);
    }

    if (graphFilter === 'changed') {
      dimensionedNodes = dimensionedNodes.filter((node) => {
        if (node.files.length === 0) return false;
        return node.files.some((filePath) => Array.from(changedFiles).some((changedPath) => normalizePath(filePath).includes(changedPath) || changedPath.includes(normalizePath(filePath))));
      });
    }

    const activeIds = new Set(dimensionedNodes.map((node) => node.id));
    const dimensionedLinks = Array.from(moduleLinks.values())
      .filter((link) => activeIds.has(link.source) && activeIds.has(link.target))
      .slice(0, 80);

    return {
      nodes: dimensionedNodes,
      links: dimensionedLinks,
    };
  }, [nodes, edges, changedFiles, graphFilter]);

  useEffect(() => {
    refreshProjects();
  }, []);

  useEffect(() => {
    const project = projects.find((item) => item.project_id === selectedProject);
    if (project) {
      setRepoPath(project.repo_path);
      void loadProject(project.repo_path, project.project_id);
    }
  }, [selectedProject, projects]);

  useEffect(() => {
    if (selectedProject && selectedCommit) void loadCommit(selectedProject, selectedCommit);
  }, [selectedProject, selectedCommit]);

  const runComparison = async () => {
    if (!selectedProject || !comparisonBase || !comparisonTarget) return;
    const id = ++comparisonRequestId.current;
    const projectId = selectedProject;
    const baseSha = comparisonBase;
    const targetSha = comparisonTarget;
    setComparisonLoading(true);
    try {
      const result = await compareCommits(projectId, baseSha, targetSha);
      if (id === comparisonRequestId.current && projectId === selectedProject) setComparison(result);
    } catch (error) {
      console.error('Failed to compare commits', error);
      if (id === comparisonRequestId.current) setComparison(null);
    } finally {
      if (id === comparisonRequestId.current) setComparisonLoading(false);
    }
  };

  useEffect(() => {
    if (graphRef.current) {
      graphRef.current.cameraPosition({ z: 220, x: 20, y: 20 }, undefined, 1000);
      graphRef.current.d3Force('charge')?.strength(-120);
      graphRef.current.d3Force('link')?.distance(30);
    }
  }, [graphData]);

  const selectedNodeInfo = useMemo(() => {
    if (!selectedNode) {
      return null;
    }

    const graphNode = graphData.nodes.find((node) => node.id === selectedNode.id);
    const riskValue = graphNode?.risk ?? 0;
    const directDeps = graphData.links.filter((link) => link.source === selectedNode.id || link.target === selectedNode.id).slice(0, 8);
    const fileList = graphNode?.files ?? [];
    return {
      riskValue,
      directDeps,
      fileList,
    };
  }, [selectedNode, graphData]);

  if (oracleView) {
    return (
      <main className="app-shell">
        <button className="secondary-button" onClick={() => setOracleView(false)}>
          ← CodeOracle histórico
        </button>
        <QaOracleDashboard defaultProjectId={selectedProject} />
      </main>
    );
  }

  return (
    <main className="app-shell">
      <header className="topbar">
        <div>
          <p className="eyebrow">Arquitectura / dependencias</p>
          <h1>CodeOracle</h1>
        </div>
        <div className="action-stack">
          <button className="secondary-button" onClick={() => setOracleView(true)}>QA Oracle</button>
          <button className="secondary-button" onClick={saveProject}>Guardar proyecto</button>
          <button className="secondary-button" onClick={() => bootstrapHistory()}>Cargar historial</button>
           <button className="primary-button" onClick={() => void analyzeCurrentProject()} disabled={analyzing || !selectedProject}>
             {analyzing && pipelineMessage ? pipelineMessage : 'Analyze project'}
          </button>
        </div>
      </header>

      <div className="repo-input-row">
        <label htmlFor="projectName">Nombre del proyecto</label>
        <input
          id="projectName"
          value={projectName}
          onChange={(event) => setProjectName(event.target.value)}
          placeholder="Mi proyecto"
        />
        <label htmlFor="repoPath">Ruta del repositorio</label>
        <input
          id="repoPath"
          value={repoPath}
          onChange={(event) => setRepoPath(event.target.value)}
          placeholder="C:/ruta/al/repositorio"
        />
      </div>

      <section className="project-registry-box">
        <div className="project-registry-header">
          <h2>Registro de proyectos</h2>
          <span>{syncStatus ? `Sync: ${syncStatus.state} (${syncStatus.processed_commits}/${syncStatus.total_commits})` : historyInfo ? `${historyInfo.commits_analyzed} commits cargados` : 'Listo'}</span>
        </div>
         <div className="project-list">
          {projects.length === 0 ? (
            <div className="empty-projects">No hay repos guardados todavía.</div>
          ) : (
            projects.map((project) => (
              <button
                key={project.project_id}
                className={`project-chip ${selectedProject === project.project_id ? 'selected' : ''}`}
                onClick={() => {
                  setSelectedProject(project.project_id);
                  setRepoPath(project.repo_path);
                }}
              >
                <strong>{project.name}</strong>
                <small>{project.state.historical_commits} commits</small>
              </button>
            ))
          )}
         </div>
         {pipelineMessage ? <p className={`pipeline-message ${pipelineError ? 'error' : ''}`} role="status">{pipelineMessage}</p> : null}
         {pipelineError ? <div className="pipeline-error" role="alert"><span>{pipelineError}</span><button className="secondary-button" onClick={() => void analyzeCurrentProject()}>Retry</button></div> : null}
       </section>

      <section className="summary-grid">
        <div className="summary-card">
          <span>Risk score</span>
          <strong>{risk ? `${risk.risk_score.toFixed(0)}%` : '—'}</strong>
          {risk?.cold_start && <small className="cold-start-badge">Cold start</small>}
        </div>
        <div className="summary-card">
          <span>Dependencias externas</span>
          <strong>{externalDeps.length}</strong>
        </div>
        <div className="summary-card">
          <span>Categoría</span>
          <strong>{risk?.risk_category ?? '—'}</strong>
        </div>
        <div className="summary-card">
          <span>Confianza</span>
          <strong>{risk ? `${(risk.confidence * 100).toFixed(0)}%` : '—'}</strong>
        </div>
      </section>

      {risk && (
        <section className="risk-dimensions-section">
          <h3>Desglose del riesgo por dimensión</h3>
          <div className="risk-dimensions-grid">
            {([
              ['security_risk', 'Seguridad', 'Defectos de seguridad confirmados'],
              ['regression_risk', 'Regresión', 'Churn, alcance de archivos, complejidad, frecuencia de cambios y defectos'],
              ['test_impact_risk', 'Impacto en tests', 'Cobertura y afectación de tests'],
              ['dependency_risk', 'Dependencias', 'Proximidad a dependencias externas y fan-out'],
            ] as const).map(([key, label, description]) => {
              const dim = risk.dimensions[key];
              const score = dim?.score;
              const category = dim?.category ?? 'unavailable';
              const barColor = category === 'high' ? '#ff5a5f' : category === 'medium' ? '#ff9f43' : category === 'low' ? '#4ecdc4' : '#64748b';
              return (
                <div key={key} className={`risk-dimension-card ${category}`}>
                  <div className="risk-dim-header">
                    <strong>{label}</strong>
                    <span className={`risk-dim-category ${category}`}>{category}</span>
                  </div>
                  <div className="risk-dim-bar-track">
                    <div className="risk-dim-bar-fill" style={{ width: score != null ? `${score}%` : '0%', backgroundColor: barColor }} />
                  </div>
                  <span className="risk-dim-score">{score != null ? `${score.toFixed(0)}%` : 'N/A'}</span>
                  <p className="risk-dim-description">{description}</p>
                  {dim?.factors?.length ? (
                    <ul className="risk-dim-factors">
                      {dim.factors.map((f, i) => <li key={i}>{f}</li>)}
                    </ul>
                  ) : null}
                </div>
              );
            })}
          </div>
          {risk.cold_start && (
            <div className="cold-start-notice">
              <strong>Inicio en frío</strong>: No hay suficiente historial de features ni defectos confirmados para una evaluación confiable. Los scores son estimaciones iniciales que mejorarán con más datos.
            </div>
          )}
          <p className="risk-data-note">
            Completitud de datos: {(risk.data_completeness * 100).toFixed(0)}% · Confianza: {(risk.confidence * 100).toFixed(0)}%
          </p>
        </section>
      )}

      <section className="graph-panel">
        <div className="panel-header graph-panel-header">
          <div>
            <h2>Mapa de arquitectura y dependencias</h2>
            <p className="panel-subtitle">Visualización multidimensional del código con riesgo por commit / MR</p>
          </div>
           <div className="risk-legend" aria-label="Leyenda del gráfico">
             {legendItems.map((item) => (
               <span key={item.key}><i className="dot" style={{ backgroundColor: statusColors[item.key] }} />{item.label}</span>
             ))}
          </div>
        </div>

        <div className="commit-toolbar">
          <label htmlFor="commitSelector">Commit / Merge Request</label>
          <select
            id="commitSelector"
            value={selectedCommit}
            onChange={(event) => setSelectedCommit(event.target.value)}
            disabled={historyInfo?.history.length === 0}
          >
            {historyInfo?.history.length ? (
              historyInfo.history.map((entry) => (
                <option key={entry.sha} value={entry.sha}>
                  {entry.summary} ({entry.sha.slice(0, 7)})
                </option>
              ))
            ) : (
              <option value="">Sin historial</option>
            )}
          </select>
        </div>

        <div className="artifact-status-row">
          <span>Commit: {selectedCommitEntry?.sha.slice(0, 12) ?? '—'}</span>
          <span>Graph: {commitDetail?.graph.available ? `${commitDetail.graph.status} / ${commitDetail.graph.completeness}` : 'unavailable'}</span>
          <span>Analysis: {commitDetail?.analysis.available ? `${analysis?.status ?? commitDetail.analysis.status}` : 'unavailable'}</span>
          <span>Features: {features ? `${Object.keys(features.features).length} values` : 'unavailable'}</span>
          <span>Scanners: {scannerRuns.length}</span>
        </div>
        <div className="changed-files-row">
          <strong>Changed files</strong>
          {commitDetail?.commit.files_changed.length ? (
            commitDetail.commit.files_changed.map((file) => (
              <span key={`${file.status}-${file.path}`} className="tag">{file.status ?? 'M'} {file.path}</span>
            ))
          ) : (
            <span className="empty-projects">
              {!selectedCommit
                ? 'Selecciona un commit en el historial para ver sus archivos modificados.'
                : commitDetail
                  ? 'Este commit no registra archivos modificados.'
                  : 'Cargando detalle del commit…'}
            </span>
          )}
        </div>

        <div className="graph-filter-row">
          <button
            className={`filter-chip ${graphFilter === 'all' ? 'active' : ''}`}
            onClick={() => setGraphFilter('all')}
            type="button"
          >
            Todos
          </button>
          <button
            className={`filter-chip ${graphFilter === 'at-risk' ? 'active' : ''}`}
            onClick={() => setGraphFilter('at-risk')}
            type="button"
          >
            Alto riesgo
          </button>
          <button
            className={`filter-chip ${graphFilter === 'changed' ? 'active' : ''}`}
            onClick={() => setGraphFilter('changed')}
            type="button"
          >
            Cambios del commit
          </button>
        </div>

        {loading ? (
           <div className="loading-box">Loading temporal graph...</div>
        ) : (
          <div className="graph-layout">
            <div className="force-graph-wrap" ref={graphWrapRef}>
              {nodes.length === 0 ? (
                <div className="loading-box graph-empty">
                  {!selectedCommit ? (
                    <p>Elegí un commit en el selector de arriba.</p>
                  ) : commitDetail && !commitDetail.graph.available ? (
                    <>
                      <p>Este commit todavía no tiene un snapshot de grafo.</p>
                      <button
                        className="secondary-button"
                        type="button"
                        disabled={buildingSnapshot}
                        onClick={() => void analyzeSelectedCommit()}
                      >
                        {buildingSnapshot ? 'Analizando…' : 'Analizar este commit'}
                      </button>
                    </>
                  ) : (
                    <p>No hay datos de grafo para este commit.</p>
                  )}
                </div>
               ) : (
                 <Suspense fallback={<div className="loading-box" role="status" aria-live="polite">Loading 3D graph...</div>}>
                    <ForceGraph3D<GraphNode, GraphLink>
                      ref={graphRef}
                      graphData={graphData}
                      width={graphSize.width || undefined}
                      height={graphSize.height || undefined}
                      onEngineStop={fitGraph}
                      backgroundColor="#0c1220"
                      nodeLabel={(node) => `${node.label}\n${statusLabels[node.status]}`}
                      linkLabel={(link) => {
                        const src = typeof link.source === 'object' ? (link.source as GraphNode).id : String(link.source);
                        const tgt = typeof link.target === 'object' ? (link.target as GraphNode).id : String(link.target);
                        return `${src} → ${tgt}\nStatus: ${statusLabels[link.status]}`;
                      }}
                      nodeRelSize={7}
                      nodeColor={(node) => statusColors[node.status]}
                      linkColor={(link) => link.status === 'impacted' ? statusColors.impacted : link.color}
                      linkWidth={(link) => 0.6 + link.value * 0.8}
                      linkOpacity={0.8}
                      linkDirectionalParticles={2}
                      linkDirectionalParticleSpeed={0.003}
                      linkDirectionalParticleWidth={1.2}
                      d3VelocityDecay={0.25}
                      onNodeClick={(node) => setSelectedNode(node)}
                     onNodeDragEnd={(node) => {
                       node.fx = node.x;
                       node.fy = node.y;
                       node.fz = node.z;
                     }}
                     enableNavigationControls
                     showNavInfo={false}
                   />
                 </Suspense>
               )}
              {nodes.length > 0 ? (
                <div className="graph-controls" role="group" aria-label="Navegación del gráfico">
                  <button type="button" title="Girar a la izquierda" onClick={() => orbitCamera(-15, 0)}>◀</button>
                  <button type="button" title="Girar a la derecha" onClick={() => orbitCamera(15, 0)}>▶</button>
                  <button type="button" title="Inclinar hacia arriba" onClick={() => orbitCamera(0, -15)}>▲</button>
                  <button type="button" title="Inclinar hacia abajo" onClick={() => orbitCamera(0, 15)}>▼</button>
                  <span className="graph-controls-sep" aria-hidden="true" />
                  <button type="button" title="Acercar" onClick={() => zoomCamera(0.8)}>＋</button>
                  <button type="button" title="Alejar" onClick={() => zoomCamera(1.25)}>－</button>
                  <button type="button" title="Ajustar a la vista" onClick={fitGraph}>⤢ Ajustar</button>
                  <button type="button" title="Restablecer cámara" onClick={resetCamera}>⟳ Reset</button>
                </div>
              ) : null}
            </div>

            <aside className="inspector-panel">
              <h3>Inspector</h3>
              {selectedNode ? (
                <>
                  <div className="inspector-header">
                    <strong>{selectedNode.label}</strong>
                    <span className="tag">{selectedNode.type}</span>
                  </div>
                  <div className="inspector-info">
                    <p>
                      <span className="label">Risk score:</span>
                      <strong>{selectedNodeInfo?.riskValue ?? 0}%</strong>
                    </p>
                    <p>
                      <span className="label">Commit:</span>
                      <strong>{selectedCommitEntry?.summary ?? 'Current state'}</strong>
                    </p>
                    <p>
                      <span className="label">Dependencias:</span>
                      <strong>{selectedNodeInfo?.directDeps.length ?? 0}</strong>
                    </p>
                    <p>
                      <span className="label">Archivos:</span>
                      <strong>{selectedNodeInfo?.fileList.length ?? 0}</strong>
                    </p>
                  </div>

                  {selectedNodeInfo?.fileList.length ? (
                    <div className="inspector-block">
                      <h4>Archivos del módulo</h4>
                      <div className="inspector-list">
                        {selectedNodeInfo.fileList.map((filePath, index) => (
                          <div key={`${filePath}-${index}`} className="inspector-item file-item">
                            {filePath}
                          </div>
                        ))}
                      </div>
                    </div>
                  ) : null}

                  <div className="inspector-block">
                    <h4>Dependencias directas</h4>
                    <div className="inspector-list">
                      {(selectedNodeInfo?.directDeps.length ? selectedNodeInfo.directDeps : []).map((dep, index) => (
                        <div key={`${dep.source}-${dep.target}-${index}`} className="inspector-item">
                          {dep.source === selectedNode.id ? dep.target : dep.source} ({dep.type})
                        </div>
                      ))}
                    </div>
                  </div>
                </>
              ) : (
                <p className="empty-projects">Haz clic sobre un nodo para inspeccionar archivos, dependencias y riesgo.</p>
              )}
            </aside>
          </div>
        )}
      </section>

      <section className="graph-panel secondary-panel">
        <div className="panel-header">
          <div>
            <h2>Compare commits</h2>
            <p className="panel-subtitle">
              Compara snapshots de grafo persistidos de este proyecto. Para comparar una rama
              contra <code>main</code> usá la pestaña <strong>QA Oracle → Environment Comparison</strong>.
            </p>
          </div>
        </div>
        <div className="comparison-controls">
          <select value={comparisonBase} onChange={(event) => setComparisonBase(event.target.value)} aria-label="Base commit">
            <option value="">Base commit</option>
            {historyInfo?.history.map((entry, index) => (
              <option key={entry.sha} value={entry.sha}>
                {index === 0 ? '★ ' : ''}{entry.summary} ({entry.sha.slice(0, 7)}){index === 0 ? ' — más reciente' : ''}
              </option>
            ))}
          </select>
          <select value={comparisonTarget} onChange={(event) => setComparisonTarget(event.target.value)} aria-label="Target commit">
            <option value="">Target commit</option>
            {historyInfo?.history.map((entry, index) => (
              <option key={entry.sha} value={entry.sha}>
                {index === 0 ? '★ ' : ''}{entry.summary} ({entry.sha.slice(0, 7)}){index === 0 ? ' — más reciente' : ''}
              </option>
            ))}
          </select>
          <button
            className="secondary-button"
            type="button"
            disabled={(historyInfo?.history.length ?? 0) < 2}
            onClick={() => {
              const history = historyInfo?.history ?? [];
              if (history.length < 2) return;
              setComparisonBase(history[1].sha);
              setComparisonTarget(history[0].sha);
            }}
          >
            Anterior ↔ más reciente
          </button>
          <button className="secondary-button" onClick={runComparison} disabled={comparisonLoading || !comparisonBase || !comparisonTarget}>
            {comparisonLoading ? 'Comparing…' : 'Compare'}
          </button>
        </div>
        {comparison ? (
          <div className="comparison-result">
            <strong>{comparison.completeness}</strong>
            <span>{comparison.files.added.length} added, {comparison.files.removed.length} removed, {comparison.files.changed.length} changed files</span>
            {comparison.truncated ? <span>Result truncated.</span> : null}
          </div>
        ) : <p className="empty-projects">Elegí dos commits con snapshots de grafo completos (analizá cada commit primero).</p>}
      </section>

      <section className="graph-panel secondary-panel">
        <div className="panel-header">
          <h2>Dependencias externas</h2>
        </div>
        <ul className="dep-list">
          {externalDeps.length === 0 ? (
            <li className="empty-projects">
              Sin dependencias externas detectadas en <code>.py/.js/.ts/.tsx/.java</code>.
              El detector busca librerías conocidas (requests, httpx, axios, react, vite,
              fastapi, django, pandas, sqlalchemy, stripe, boto3, openai…) y llamadas HTTP.
              Si el repo no usa ninguna, es esperable que esté vacío.
            </li>
          ) : (
            externalDeps.map((dep, index) => (
              <li key={`${dep.name}-${dep.file}-${index}`}>
                <strong>{dep.name}</strong> <span>({dep.kind})</span>
                <small>{dep.file}:{dep.line}</small>
              </li>
            ))
          )}
        </ul>
      </section>
    </main>
  );
}

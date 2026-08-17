import { useEffect, useMemo, useRef, useState } from 'react';
import ForceGraph3D from 'react-force-graph-3d';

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
  internal_risk: number;
  external_risk: number;
  summary: string;
};

type ProjectEntry = {
  name: string;
  path: string;
  active: boolean;
  historical_commits: number;
  last_analyzed_at?: string | null;
};

type HistoryEntry = {
  sha: string;
  author: string;
  date: string;
  summary: string;
  files_changed: Array<{ path: string; added: number; deleted: number }>;
};

type GraphNode = NodeItem & { risk: number; color: string; val: number; files: string[]; fileCount: number };

type GraphLink = {
  source: string;
  target: string;
  type: string;
  color: string;
  value: number;
};

const DEFAULT_REPO = 'C:\\Users\\mmiles\\Desktop\\Personal\\IA\\CodeOracle';

const clamp = (value: number, min: number, max: number) => Math.min(Math.max(value, min), max);

const getRiskColor = (risk: number) => {
  if (risk >= 80) return '#ff5a5f';
  if (risk >= 60) return '#ff9f43';
  if (risk >= 35) return '#ffd166';
  return '#4ecdc4';
};

const normalizePath = (value: string) => value.trim().replace(/\\/g, '/').toLowerCase();

export default function App() {
  const graphRef = useRef<any>(null);
  const [repoPath, setRepoPath] = useState(DEFAULT_REPO);
  const [nodes, setNodes] = useState<NodeItem[]>([]);
  const [edges, setEdges] = useState<EdgeItem[]>([]);
  const [risk, setRisk] = useState<RiskSummary | null>(null);
  const [externalDeps, setExternalDeps] = useState<Array<{ name: string; kind: string; file: string; line: number }>>([]);
  const [projects, setProjects] = useState<ProjectEntry[]>([]);
  const [selectedProject, setSelectedProject] = useState<string>('');
  const [historyInfo, setHistoryInfo] = useState<{ commits_analyzed: number; history: HistoryEntry[] } | null>(null);
  const [selectedCommit, setSelectedCommit] = useState<string>('');
  const [selectedNode, setSelectedNode] = useState<NodeItem | null>(null);
  const [graphFilter, setGraphFilter] = useState<'all' | 'at-risk' | 'changed'>('all');
  const [loading, setLoading] = useState(true);

  const refreshProjects = async () => {
    try {
      const projectRes = await fetch('http://localhost:8000/api/projects');
      const projectJson = await projectRes.json();
      const list = (projectJson.projects ?? []) as ProjectEntry[];
      setProjects(list);
      if (!selectedProject && list.length > 0) {
        setSelectedProject(list[0].name);
      }
    } catch (error) {
      console.error('Failed to load project registry', error);
    }
  };

  const saveProject = async () => {
    const pathToSave = repoPath || DEFAULT_REPO;
    try {
      const response = await fetch('http://localhost:8000/api/projects', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ name: selectedProject || 'My project', repo_path: pathToSave }),
      });
      await response.json();
      setSelectedProject((current) => current || pathToSave.split('\\').pop() || 'My project');
      await refreshProjects();
    } catch (error) {
      console.error('Failed to save project', error);
    }
  };

  const bootstrapHistory = async (targetRepo = repoPath || DEFAULT_REPO) => {
    try {
      const response = await fetch(`http://localhost:8000/api/projects/history?repo_path=${encodeURIComponent(targetRepo)}&max_commits=200`);
      const json = await response.json();
      const history = (json.history ?? []) as HistoryEntry[];
      setHistoryInfo({ commits_analyzed: json.commits_analyzed ?? history.length, history });
      if (history.length > 0) {
        setSelectedCommit(history[history.length - 1].sha);
      }
    } catch (error) {
      console.error('Failed to bootstrap project history', error);
      setHistoryInfo({ commits_analyzed: 0, history: [] });
    }
  };

  const loadProject = async (targetRepo: string) => {
    setLoading(true);
    try {
      const [graphRes, riskRes, externalRes] = await Promise.all([
        fetch(`http://localhost:8000/api/graph?repo_path=${encodeURIComponent(targetRepo)}`),
        fetch('http://localhost:8000/api/risk?files_touched=8&external_proximity=0.8&risk_signal=0.9'),
        fetch(`http://localhost:8000/api/external-deps?repo_path=${encodeURIComponent(targetRepo)}`),
      ]);

      const graphJson = await graphRes.json();
      const riskJson = await riskRes.json();
      const externalJson = await externalRes.json();

      setNodes((graphJson.nodes ?? []) as NodeItem[]);
      setEdges((graphJson.edges ?? []) as EdgeItem[]);
      setRisk(riskJson as RiskSummary);
      setExternalDeps(externalJson.dependencies ?? []);
      await bootstrapHistory(targetRepo);
    } catch (error) {
      console.error('Failed to load CodeOracle data', error);
      setNodes([]);
      setEdges([]);
      setRisk({ risk_score: 0, internal_risk: 0, external_risk: 0, summary: 'No data available' });
      setExternalDeps([]);
      setHistoryInfo({ commits_analyzed: 0, history: [] });
    } finally {
      setLoading(false);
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
      } as GraphNode;

      const riskValue = riskMap.get(node.id) ?? 18;
      current.risk = Math.max(current.risk, riskValue);
      current.color = getRiskColor(current.risk);
      current.val = Math.max(current.val, node.type === 'file' ? 12 : node.type === 'function' ? 8 : node.type === 'external' ? 7 : 5);
      const moduleFileSet = moduleFiles.get(moduleKey) ?? new Set<string>();
      current.files = Array.from(moduleFileSet).slice(0, 8);
      current.fileCount = current.files.length;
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
      } as GraphLink;

      const sourceRisk = riskMap.get(edge.source) ?? 18;
      const targetRisk = riskMap.get(edge.target) ?? 18;
      const merged = Math.max(sourceRisk, targetRisk);
      existing.value += edge.type === 'imports' ? 2.2 : 1.4;
      existing.color = merged >= 80 ? '#ff5a5f' : merged >= 60 ? '#ff9f43' : '#4ecdc4';
      moduleLinks.set(key, existing);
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
    loadProject(DEFAULT_REPO);
  }, []);

  useEffect(() => {
    if (graphRef.current) {
      graphRef.current.cameraPosition({ z: 220, x: 20, y: 20 }, 1000);
      graphRef.current.d3Force('charge').strength(-120);
      graphRef.current.d3Force('link').distance(30);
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

  return (
    <main className="app-shell">
      <header className="topbar">
        <div>
          <p className="eyebrow">Arquitectura / dependencias</p>
          <h1>CodeOracle</h1>
        </div>
        <div className="action-stack">
          <button className="secondary-button" onClick={saveProject}>Guardar proyecto</button>
          <button className="secondary-button" onClick={() => bootstrapHistory(repoPath || DEFAULT_REPO)}>Cargar historial</button>
          <button className="primary-button" onClick={() => loadProject(repoPath || DEFAULT_REPO)}>
            Analizar proyecto
          </button>
        </div>
      </header>

      <div className="repo-input-row">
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
          <span>{historyInfo ? `${historyInfo.commits_analyzed} commits cargados` : 'Listo'}</span>
        </div>
        <div className="project-list">
          {projects.length === 0 ? (
            <div className="empty-projects">No hay repos guardados todavía.</div>
          ) : (
            projects.map((project) => (
              <button
                key={`${project.name}-${project.path}`}
                className={`project-chip ${selectedProject === project.name ? 'selected' : ''}`}
                onClick={() => {
                  setSelectedProject(project.name);
                  setRepoPath(project.path);
                  loadProject(project.path);
                }}
              >
                <strong>{project.name}</strong>
                <small>{project.historical_commits} commits</small>
              </button>
            ))
          )}
        </div>
      </section>

      <section className="summary-grid">
        <div className="summary-card">
          <span>Risk score</span>
          <strong>{risk ? `${risk.risk_score.toFixed(0)}%` : '—'}</strong>
        </div>
        <div className="summary-card">
          <span>Dependencias externas</span>
          <strong>{externalDeps.length}</strong>
        </div>
        <div className="summary-card">
          <span>Causa principal</span>
          <strong>{risk ? (risk.external_risk > risk.internal_risk ? 'Externa' : 'Interna') : '—'}</strong>
        </div>
      </section>

      <section className="graph-panel">
        <div className="panel-header graph-panel-header">
          <div>
            <h2>Mapa de arquitectura y dependencias</h2>
            <p className="panel-subtitle">Visualización multidimensional del código con riesgo por commit / MR</p>
          </div>
          <div className="risk-legend">
            <span><i className="dot red" />Alto</span>
            <span><i className="dot orange" />Medio</span>
            <span><i className="dot green" />Bajo</span>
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
          <div className="loading-box">Cargando gráfico 3D…</div>
        ) : (
          <div className="graph-layout">
            <div className="force-graph-wrap">
              {nodes.length === 0 ? (
                <div className="loading-box">No hay datos de grafo para este repositorio.</div>
              ) : (
                <ForceGraph3D
                  ref={graphRef}
                  graphData={graphData}
                  backgroundColor="#0c1220"
                  nodeLabel={(node: any) => `${node.label}\nRiesgo: ${node.risk ?? 0}%`}
                  nodeRelSize={7}
                  nodeColor={(node: any) => node.color}
                  linkColor={(link: any) => link.color}
                  linkWidth={(link: any) => 0.6 + (link.value ?? 1) * 0.8}
                  linkDirectionalParticles={2}
                  linkDirectionalParticleSpeed={0.003}
                  linkDirectionalParticleWidth={1.2}
                  d3VelocityDecay={0.25}
                  onNodeClick={(node) => setSelectedNode(node as NodeItem)}
                  onNodeDragEnd={(node: any) => {
                    node.fx = node.x;
                    node.fy = node.y;
                    node.fz = node.z;
                  }}
                  enableNavigationControls
                  showNavInfo={false}
                />
              )}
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
          <h2>Dependencias externas</h2>
        </div>
        <ul className="dep-list">
          {externalDeps.length === 0 ? (
            <li>No se detectan dependencias externas</li>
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

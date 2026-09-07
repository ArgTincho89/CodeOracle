import { useState } from 'react';
import { BranchAnalysisView } from './components/BranchAnalysisView';
import { TestRecommendationsView } from './components/TestRecommendationsView';
import { EnvironmentComparisonView } from './components/EnvironmentComparisonView';
import { LearningLoopUI } from './components/LearningLoopUI';
import './styles.css';

type Tab = 'impact' | 'recommendations' | 'environments' | 'learning';

const TABS: { id: Tab; label: string }[] = [
  { id: 'impact', label: 'Impact Analysis' },
  { id: 'recommendations', label: 'Test Recommendations' },
  { id: 'environments', label: 'Environment Comparison' },
  { id: 'learning', label: 'Learning Loop' },
];

export function QaOracleDashboard({ defaultProjectId = '' }: { defaultProjectId?: string }) {
  const [tab, setTab] = useState<Tab>('impact');
  const [projectId, setProjectId] = useState(defaultProjectId);
  const [branch, setBranch] = useState('');
  const [baseline, setBaseline] = useState('main');
  const [fromEnv, setFromEnv] = useState('');
  const [toEnv, setToEnv] = useState('');

  const ready = Boolean(projectId && branch);

  return (
    <div className="qa-dashboard">
      <header className="qa-header">
        <h1>QA Oracle</h1>
        <p className="qa-help">
          <strong>Project ID</strong>: el identificador del proyecto que registraste (viene
          pre-cargado con el proyecto seleccionado en el dashboard; también aparece en
          <code> GET /api/projects</code>). <strong>Branch</strong>: una rama existente en ese
          repo. <strong>Baseline</strong>: la rama contra la que comparar (normalmente
          <code> main</code>). Antes de usar esto conviene haber analizado al menos un commit
          del repo para que exista el grafo de dependencias.
        </p>
        <div className="qa-inputs">
          <label>
            Project ID
            <input
              value={projectId}
              onChange={(e) => setProjectId(e.target.value)}
              placeholder="uuid del proyecto registrado"
            />
          </label>
          <label>
            Branch
            <input
              value={branch}
              onChange={(e) => setBranch(e.target.value)}
              placeholder="feature/mi-rama"
            />
          </label>
          <label>
            Baseline
            <input value={baseline} onChange={(e) => setBaseline(e.target.value)} />
          </label>
          {tab === 'environments' && (
            <>
              <label>
                From env
                <input value={fromEnv} onChange={(e) => setFromEnv(e.target.value)} />
              </label>
              <label>
                To env
                <input value={toEnv} onChange={(e) => setToEnv(e.target.value)} />
              </label>
            </>
          )}
        </div>
      </header>

      <nav className="qa-tabs" role="tablist" aria-label="QA Oracle views">
        {TABS.map((t) => (
          <button
            key={t.id}
            role="tab"
            type="button"
            aria-selected={tab === t.id}
            className={tab === t.id ? 'qa-tab qa-tab--active' : 'qa-tab'}
            onClick={() => setTab(t.id)}
          >
            {t.label}
          </button>
        ))}
      </nav>

      <main className="qa-main">
        {!ready && tab !== 'environments' && (
          <p className="qa-status">Enter a project ID and branch to begin.</p>
        )}
        {ready && tab === 'impact' && (
          <BranchAnalysisView projectId={projectId} branch={branch} baseline={baseline} />
        )}
        {ready && tab === 'recommendations' && (
          <TestRecommendationsView projectId={projectId} branch={branch} baseline={baseline} />
        )}
        {tab === 'environments' && projectId && (
          <EnvironmentComparisonView
            projectId={projectId}
            fromEnv={fromEnv}
            toEnv={toEnv}
            baseline={baseline}
          />
        )}
        {ready && tab === 'learning' && (
          <LearningLoopUI projectId={projectId} branch={branch} />
        )}
      </main>
    </div>
  );
}

export default QaOracleDashboard;

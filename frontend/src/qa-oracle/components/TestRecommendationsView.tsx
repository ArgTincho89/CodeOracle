import { Fragment, useMemo, useState } from 'react';
import { useTestRecommendations } from '../hooks/useQaOracle';
import { exportMarkdownUrl, type TestRecommendation } from '../api';
import { copyToClipboard, hours, pct, StatusLine } from './shared';

export type TestRecommendationsViewProps = {
  projectId: string;
  branch: string;
  baseline: string;
};

type SortKey = 'confidence' | 'test_type' | 'estimated_effort_minutes';

const TYPES: TestRecommendation['test_type'][] = ['direct', 'transitive', 'regression', 'external'];

export function TestRecommendationsView({ projectId, branch, baseline }: TestRecommendationsViewProps) {
  const [minConfidence, setMinConfidence] = useState(0.5);
  const [includeRegression, setIncludeRegression] = useState(true);
  const [includeExternal, setIncludeExternal] = useState(true);
  const [sortBy, setSortBy] = useState<SortKey>('confidence');
  const [expanded, setExpanded] = useState<string | null>(null);
  const [copied, setCopied] = useState(false);

  const { data, loading, error } = useTestRecommendations(
    projectId,
    branch,
    baseline,
    minConfidence,
    includeRegression,
    includeExternal,
  );

  const rows = useMemo(() => {
    const list = [...(data?.test_plan ?? [])];
    list.sort((a, b) => {
      if (sortBy === 'confidence') return b.confidence - a.confidence;
      if (sortBy === 'estimated_effort_minutes')
        return b.estimated_effort_minutes - a.estimated_effort_minutes;
      return a.test_type.localeCompare(b.test_type);
    });
    return list;
  }, [data, sortBy]);

  const highPriority = rows.filter((r) => r.priority === 'high').length;

  return (
    <section className="qa-view" aria-labelledby="qa-recs-heading">
      <h2 id="qa-recs-heading">Test Recommendations for {branch}</h2>

      <div className="qa-toolbar" role="group" aria-label="Recommendation controls">
        <label>
          Sort by
          <select value={sortBy} onChange={(e) => setSortBy(e.target.value as SortKey)}>
            <option value="confidence">Confidence</option>
            <option value="test_type">Type</option>
            <option value="estimated_effort_minutes">Effort</option>
          </select>
        </label>
        <label>
          Min confidence: {pct(minConfidence)}
          <input
            type="range"
            min={0}
            max={1}
            step={0.05}
            value={minConfidence}
            onChange={(e) => setMinConfidence(Number(e.target.value))}
          />
        </label>
        <label>
          <input
            type="checkbox"
            checked={includeRegression}
            onChange={(e) => setIncludeRegression(e.target.checked)}
          />
          Regression
        </label>
        <label>
          <input
            type="checkbox"
            checked={includeExternal}
            onChange={(e) => setIncludeExternal(e.target.checked)}
          />
          External
        </label>
      </div>

      <StatusLine loading={loading} error={error} />

      {data && (
        <>
          <p className="qa-summary" aria-live="polite">
            {rows.length} tests recommended · {highPriority} high-priority
          </p>

          <div className="qa-actions">
            <button
              type="button"
              onClick={() => {
                copyToClipboard(data.markdown)
                  .then(() => {
                    setCopied(true);
                    window.setTimeout(() => setCopied(false), 2000);
                  })
                  .catch(() => setCopied(false));
              }}
            >
              {copied ? 'Copied!' : 'Copy as Markdown'}
            </button>
            <a href={exportMarkdownUrl(projectId, branch, baseline)} download>
              Download Markdown
            </a>
          </div>

          <table className="qa-table">
            <thead>
              <tr>
                <th scope="col">Function</th>
                <th scope="col">Type</th>
                <th scope="col">Confidence</th>
                <th scope="col">Priority</th>
                <th scope="col">Effort</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((rec) => {
                const key = `${rec.test_type}:${rec.function_name}:${rec.distance}`;
                return (
                  <Fragment key={key}>
                    <tr
                      onClick={() => setExpanded(expanded === key ? null : key)}
                      tabIndex={0}
                      onKeyDown={(e) => {
                        if (e.key === 'Enter') setExpanded(expanded === key ? null : key);
                      }}
                    >
                      <td>{rec.function_name}</td>
                      <td>{rec.test_type}</td>
                      <td>{pct(rec.confidence)}</td>
                      <td>{rec.priority}</td>
                      <td>{hours(rec.estimated_effort_minutes)}</td>
                    </tr>
                    {expanded === key && (
                      <tr className="qa-row-detail">
                        <td colSpan={5}>
                          <p>{rec.reason}</p>
                          <ul>
                            {rec.scenarios.map((scenario) => (
                              <li key={scenario}>{scenario}</li>
                            ))}
                          </ul>
                        </td>
                      </tr>
                    )}
                  </Fragment>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

export default TestRecommendationsView;

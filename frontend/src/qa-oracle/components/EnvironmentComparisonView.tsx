import { useState } from 'react';
import { useEnvironmentComparison } from '../hooks/useQaOracle';
import { pct, RiskBadge, StatusLine } from './shared';

export type EnvironmentComparisonViewProps = {
  projectId: string;
  fromEnv: string;
  toEnv: string;
  baseline: string;
};

export function EnvironmentComparisonView({
  projectId,
  fromEnv,
  toEnv,
  baseline,
}: EnvironmentComparisonViewProps) {
  const enabled = Boolean(fromEnv && toEnv);
  const { data, loading, error } = useEnvironmentComparison(
    projectId,
    fromEnv,
    toEnv,
    baseline,
    enabled,
  );
  const [showRisk, setShowRisk] = useState(false);

  if (!enabled) {
    return (
      <section className="qa-view">
        <h2>Environment Comparison</h2>
        <p>Enter a "from" and "to" environment to compare.</p>
      </section>
    );
  }

  const changedNames = new Set(data?.delta.changed.map((c) => c.function_name));
  const addedNames = new Set(data?.delta.added.map((r) => r.function_name));

  return (
    <section className="qa-view" aria-labelledby="qa-env-heading">
      <h2 id="qa-env-heading">
        Environment Comparison: {fromEnv} → {toEnv}
      </h2>
      <StatusLine loading={loading} error={error} />

      {data && (
        <>
          <div className="qa-cards">
            {[data.from_env_summary, data.to_env_summary].map((summary, index) => (
              <article className="qa-card" key={index}>
                <h3>{String(summary.env ?? (index === 0 ? fromEnv : toEnv))}</h3>
                <dl>
                  <dt>Changed functions</dt>
                  <dd>{String(summary.num_changed ?? 0)}</dd>
                  <dt>Total impacted</dt>
                  <dd>{String(summary.num_impacted ?? 0)}</dd>
                  <dt>Recommendations</dt>
                  <dd>{String(summary.num_recommendations ?? 0)}</dd>
                </dl>
              </article>
            ))}
          </div>

          <div className="qa-risk-block">
            <RiskBadge level={data.risk_level} onClick={() => setShowRisk((v) => !v)} />
            {showRisk && (
              <dl className="qa-risk-detail">
                <dt>Average confidence</dt>
                <dd>{pct(data.risk.avg_confidence)}</dd>
                <dt>Breaking changes</dt>
                <dd>{data.risk.breaking_count}</dd>
                <dt>Deprecations</dt>
                <dd>{data.risk.deprecation_count}</dd>
                <dt>External API changes</dt>
                <dd>{data.risk.external_api_count}</dd>
                <dt>Summary</dt>
                <dd>{data.risk.summary}</dd>
              </dl>
            )}
          </div>

          <table className="qa-table">
            <caption>Merged test plan ({data.merged_test_plan.length})</caption>
            <thead>
              <tr>
                <th scope="col">Function</th>
                <th scope="col">Type</th>
                <th scope="col">Confidence</th>
                <th scope="col">Delta</th>
              </tr>
            </thead>
            <tbody>
              {data.merged_test_plan.map((rec) => {
                const delta = addedNames.has(rec.function_name)
                  ? 'new'
                  : changedNames.has(rec.function_name)
                    ? 'changed'
                    : '';
                return (
                  <tr
                    key={`${rec.test_type}:${rec.function_name}`}
                    className={delta ? `qa-delta-${delta}` : undefined}
                  >
                    <td>{rec.function_name}</td>
                    <td>{rec.test_type}</td>
                    <td>{pct(rec.confidence)}</td>
                    <td>{delta || '—'}</td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </>
      )}
    </section>
  );
}

export default EnvironmentComparisonView;

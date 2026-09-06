import { useMemo, useState } from 'react';
import { useImpactAnalysis } from '../hooks/useQaOracle';
import type { ImpactNode } from '../api';
import { pct, StatusLine } from './shared';

export type BranchAnalysisViewProps = {
  projectId: string;
  branch: string;
  baseline: string;
};

export function BranchAnalysisView({ projectId, branch, baseline }: BranchAnalysisViewProps) {
  const { data, loading, error } = useImpactAnalysis(projectId, branch, baseline);
  const [minDistance, setMinDistance] = useState(0);
  const [minConfidence, setMinConfidence] = useState(0);
  const [selected, setSelected] = useState<ImpactNode | null>(null);

  const nodes = data?.analysis?.impacted_nodes ?? [];
  const changed = data?.changed_symbols ?? [];

  const visible = useMemo(
    () =>
      nodes.filter(
        (node) => node.distance >= minDistance && node.confidence >= minConfidence,
      ),
    [nodes, minDistance, minConfidence],
  );

  return (
    <section className="qa-view" aria-labelledby="qa-branch-heading">
      <h2 id="qa-branch-heading">
        Branch: {branch} vs. {baseline}
      </h2>
      <StatusLine loading={loading} error={error} />

      {data && (
        <div className="qa-branch-layout">
          <aside className="qa-filters" aria-label="Filters">
            <label>
              Min distance: {minDistance}
              <input
                type="range"
                min={0}
                max={5}
                value={minDistance}
                onChange={(e) => setMinDistance(Number(e.target.value))}
              />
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
            <button
              type="button"
              onClick={() => {
                setMinDistance(0);
                setMinConfidence(0);
              }}
            >
              Reset filters
            </button>
          </aside>

          <div className="qa-branch-main">
            <p className="qa-summary">
              <strong>{changed.length}</strong> changed ·{' '}
              <strong>{nodes.length}</strong> impacted ({visible.length} shown)
            </p>
            <table className="qa-table">
              <caption className="qa-visually-hidden">Impacted functions</caption>
              <thead>
                <tr>
                  <th scope="col">Function</th>
                  <th scope="col">Called by</th>
                  <th scope="col">Distance</th>
                  <th scope="col">Confidence</th>
                </tr>
              </thead>
              <tbody>
                {visible.map((node) => (
                  <tr
                    key={`${node.source_symbol}->${node.target_symbol}`}
                    onClick={() => setSelected(node)}
                    aria-selected={selected === node}
                    tabIndex={0}
                    onKeyDown={(e) => {
                      if (e.key === 'Enter') setSelected(node);
                    }}
                  >
                    <td>{node.target_symbol}</td>
                    <td>{node.source_symbol}</td>
                    <td>{node.distance}</td>
                    <td>{pct(node.confidence)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <aside className="qa-details" aria-label="Details">
            {selected ? (
              <dl>
                <dt>Function</dt>
                <dd>{selected.target_symbol}</dd>
                <dt>Distance</dt>
                <dd>{selected.distance}</dd>
                <dt>Confidence</dt>
                <dd>{pct(selected.confidence)}</dd>
                <dt>Call frequency</dt>
                <dd>{selected.call_frequency ?? 'n/a'}</dd>
              </dl>
            ) : (
              <p>Select a row to see details.</p>
            )}
          </aside>
        </div>
      )}
    </section>
  );
}

export default BranchAnalysisView;

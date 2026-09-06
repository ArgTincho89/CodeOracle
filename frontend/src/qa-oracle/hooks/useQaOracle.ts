import { useCallback, useEffect, useRef, useState } from 'react';
import {
  analyzeImpact,
  compareEnvironments,
  getTestRecommendations,
  type EnvironmentComparison,
  type ImpactAnalysisResult,
  type TestPlan,
} from '../api';

export type AsyncState<T> = {
  data: T | null;
  loading: boolean;
  error: string | null;
  refetch: () => void;
};

function useAsync<T>(runner: (signal: AbortSignal) => Promise<T>, deps: unknown[]): AsyncState<T> {
  const [data, setData] = useState<T | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [nonce, setNonce] = useState(0);
  const runnerRef = useRef(runner);
  runnerRef.current = runner;

  useEffect(() => {
    const controller = new AbortController();
    setLoading(true);
    setError(null);
    runnerRef.current(controller.signal)
      .then((result) => {
        if (!controller.signal.aborted) setData(result);
      })
      .catch((err: unknown) => {
        if (controller.signal.aborted) return;
        setError(err instanceof Error ? err.message : String(err));
        setData(null);
      })
      .finally(() => {
        if (!controller.signal.aborted) setLoading(false);
      });
    return () => controller.abort();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [...deps, nonce]);

  const refetch = useCallback(() => setNonce((n) => n + 1), []);
  return { data, loading, error, refetch };
}

export function useImpactAnalysis(
  projectId: string,
  branch: string,
  baseline: string,
): AsyncState<ImpactAnalysisResult> {
  return useAsync(
    (signal) => analyzeImpact(projectId, branch, baseline, {}, signal),
    [projectId, branch, baseline],
  );
}

export function useTestRecommendations(
  projectId: string,
  branch: string,
  baseline: string,
  confidenceThreshold: number,
  includeRegression: boolean,
  includeExternal: boolean,
): AsyncState<TestPlan> {
  return useAsync(
    (signal) =>
      getTestRecommendations(
        projectId,
        branch,
        {
          baseline,
          confidence_threshold: confidenceThreshold,
          include_regression: includeRegression,
          include_external: includeExternal,
        },
        signal,
      ),
    [projectId, branch, baseline, confidenceThreshold, includeRegression, includeExternal],
  );
}

export function useEnvironmentComparison(
  projectId: string,
  fromEnv: string,
  toEnv: string,
  baseline: string,
  enabled: boolean,
): AsyncState<EnvironmentComparison> {
  return useAsync(
    async (signal) => {
      if (!enabled || !fromEnv || !toEnv) {
        return null as unknown as EnvironmentComparison;
      }
      return compareEnvironments(projectId, fromEnv, toEnv, baseline, signal);
    },
    [projectId, fromEnv, toEnv, baseline, enabled],
  );
}

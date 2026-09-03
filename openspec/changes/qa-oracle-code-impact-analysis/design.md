# Design: CodeOracle QA Oracle — Code Impact Analysis & Test Recommendations

## Technical Approach

QA Oracle transforms the existing CodeOracle dependency graph (functions, classes, imports) into actionable test recommendations through a 5-phase integrated system. Given a PR branch, the system: (1) computes AST-level diffs to identify changed symbols, (2) applies BFS traversal (depth ≤5) to find transitively impacted functions with confidence decay (0.85^distance), (3) classifies changes as breaking/compatible/deprecated, (4) scores test recommendations with historical defect weighting, and (5) exports markdown for QA integration. All phases ship in v1.0, gated by feature flags. The design reuses existing `GraphBuilder`, `AnalysisService`, and `ProjectRegistry`, adding 5 new stateless services integrated via dependency injection.

---

## Architecture Decisions

### Decision 1: Service Layer Integration Pattern

**Choice**: Add 5 new services in `backend/app/services/`, each stateless with dependency injection of `Session` and `GraphBuilder`. Orchestrate via extended `ProjectRegistry`.

**Alternatives**: Monolithic API controller, single mega-service, async message queue.

**Rationale**: Matches existing CodeOracle pattern (AnalysisService, DefectService, etc.). Dependency injection enables testability. Stateless design supports horizontal scaling and feature-flag isolation.

### Decision 2: BFS Caching with TTL

**Choice**: Cache `BranchImpactAnalysis` results in PostgreSQL (new table) with 1-hour TTL. Check cache on every API hit before running BFS. For very large graphs (>5000 nodes at depth ≤5), return 202 Accepted + polling endpoint.

**Alternatives**: No caching (slow), Redis-only (durability risk), synchronous BFS always.

**Rationale**: BFS on large dependency graphs is expensive (~O(V+E), potentially 10k+ nodes). Cache hit rate expected 80%+ in production (branches are re-analyzed infrequently). Async job pattern allows UI to avoid timeout while BFS completes in background.

### Decision 3: Confidence Scoring Formula

**Choice**: Multi-factor: base (1.0 × 0.85^distance) × contract_multiplier (breaking=1.0, compatible=0.9) × defect_boost (1.0 + 0.2×min(historical_bugs,5)), capped at 1.0.

**Alternatives**: Single-factor (distance only), equal weighting, empirical ML model.

**Rationale**: Domain expertise guides scoring. Distance decay reflects uncertainty. Contract multiplier acknowledges compatible changes are lower-risk. Historical defect boost incentivizes testing high-risk modules. Capping at 1.0 preserves QA override semantics.

### Decision 4: External API Change Detection

**Choice**: Conservative strategy. Phase 1 captures external calls (stripe, payments API, etc.). Phase 2 diffs old vs. new external calls by (service, method, params). Flag as "external API change" if signature changed. Confidence for external tests: 0.8 (lower than direct impact, not all external changes cascade).

**Alternatives**: Aggressive (flag every external call change), passive (ignore external calls).

**Rationale**: QA must test external integrations explicitly. Conservative approach reduces false positives. 0.8 confidence acknowledges external mocking/stubbing in tests may not catch real service behavior changes.

### Decision 5: Bug-Fix Learning Loop

**Choice**: Auto-detect bug-fix branches via commit message keywords (bug, fix, hotfix, patch, repair). For bug-fix branches, increment `DefectHistory.bug_count` for each changed function + callers. Next PR touching same function gets +0.2 confidence boost (empirically calibrated). QA manual override available via UI checkbox.

**Alternatives**: Pure manual marking, ML-based bug detection, hard-coded list.

**Rationale**: Keyword detection is cheap and works in practice (GitHub studies). Learning loop creates virtuous cycle: bug fixes inform next PR's test plan. Manual override respects QA judgment. Boost capped at 1.0 to avoid over-weighting.

---

## Data Flow

```
GitHub Branch Webhook (or manual trigger)
    ↓
API POST /v1/projects/{id}/impact-analysis
    ↓
ImpactAnalysisService
  ├─ GitDiffer: compute_aggregated_diff(branch, baseline)
  ├─ SymbolExtractor: extract_changed_symbols(changed_files) [AST parse]
  ├─ Check cache: BranchImpactAnalysis (project_id, branch)
  ├─ If cache hit → return cached result
  ├─ Else → enqueue async BFS job
  └─ BFSTraversal: graph traversal (depth ≤5, confidence decay)
       └─ Store in BranchImpactAnalysis table
           └─ Persist ImpactNode relationships
  ↓
ContractChangeService (Phase 2)
  ├─ SignatureComparator: diff old vs new function signatures
  ├─ DeprecationDetector: scan AST for @deprecated markers
  └─ ExternalAPIChangeDetector: find calls to external services that changed
       └─ Extend ImpactAnalysis response
  ↓
TestRecommendationService (Phase 3)
  ├─ ConfidenceScorer: apply multi-factor formula
  ├─ HistoricalDefectWeighter: query DefectHistory + boost
  ├─ BugFixDetector: scan commit message for keywords
  ├─ Sort by confidence (descending)
  └─ Export as markdown via MarkdownExporter
       └─ Return TestRecommendations + JSON blob
  ↓
EnvironmentComparisonService (Phase 4)
  └─ Orchestrator: run Phases 1-3 against INT, PRE, PRO; diff results
  ↓
Dashboard UI (Phase 5)
  └─ React component renders test plan + markdown export button
```

---

## File Changes

| File | Action | Description |
|------|--------|-------------|
| `backend/app/services/impact_analysis_service.py` | Create | GitDiffer, SymbolExtractor, BFSTraversal, cache logic |
| `backend/app/services/contract_change_service.py` | Create | SignatureComparator, DeprecationDetector, ExternalAPIChangeDetector |
| `backend/app/services/test_recommendation_service.py` | Create | ConfidenceScorer, HistoricalDefectWeighter, MarkdownExporter |
| `backend/app/services/environment_comparison_service.py` | Create | Multi-env orchestration (Phase 4) |
| `backend/app/services/bug_fix_detection_service.py` | Create | Keyword detection, DefectHistory updater (learning loop) |
| `backend/app/models/impact.py` | Create | `BranchImpactAnalysis`, `SymbolChange`, `ImpactNode`, `ExternalAPIChange` models |
| `backend/app/models/test_recommendations.py` | Create | `TestRecommendation`, `ConfidenceScore`, `DefectHistoryPerFunction` models |
| `backend/app/api/routes.py` | Modify | Add 5 new endpoints (`POST .../impact-analysis`, GET polling, etc.) |
| `backend/app/schemas/__init__.py` | Modify | Add response schemas: `ImpactAnalysisResponse`, `TestRecommendationResponse`, etc. |
| `backend/migrations/` | Create | Alembic migrations for 5 new tables, indexes, constraints |
| `backend/tests/services/test_impact_analysis_service.py` | Create | Unit + integration tests for BFS, diffing, confidence scoring |
| `frontend/src/qa-oracle/` | Create | React Dashboard (Phase 5): branch selector, test plan table, export button |

---

## Interfaces / Contracts

### ImpactAnalysisService

```python
class ImpactAnalysisService:
    def __init__(self, session: Session, graph_builder: GraphBuilder):
        self.session = session
        self.graph_builder = graph_builder
    
    def compute_impact_analysis(
        self,
        project_id: str,
        branch: str,
        baseline: str = "main",
        depth: int = 5,
        page_size: int = 100,
        page: int = 1
    ) -> dict[str, Any]:
        """Compute impact analysis for a branch.
        
        Returns dict with:
        - id: analysis_id
        - status: "completed" | "processing" | "failed"
        - analysis: { changed_files, changed_functions, total_impacted, depth_breakdown }
        - changed_symbols: [{ name, type, file, change_type, impacted_callers, pagination }]
        - pagination: { total, page, has_next, next_page }
        """
```

### TestRecommendationService

```python
class TestRecommendationService:
    def generate_recommendations(
        self,
        impact_analysis: ImpactAnalysis,
        branch_id: str,
        is_bug_fix: bool = None  # Auto-detect if None
    ) -> dict[str, Any]:
        """Generate ranked test recommendations.
        
        Returns dict with:
        - test_plan: [{ priority, test_type, function, confidence, reason, scenarios }]
        - branch_type: "feature" | "bug-fix"
        - bug_fix_detection: { auto_detected, keywords_found, manual_override }
        - markdown: full markdown export for QA
        """
```

### API Endpoint

```python
@router.post("/api/v1/projects/{project_id}/impact-analysis")
async def analyze_impact(
    project_id: str,
    request: ImpactAnalysisRequest,
) -> dict[str, Any]:
    """POST request body:
    {
      "branch": "feature/checkout-refactor",
      "baseline": "main",
      "depth": 5,
      "page_size": 100,
      "page": 1
    }
    
    Response (200 or 202 Accepted):
    {
      "id": "analysis_20260901_abc123",
      "status": "completed|processing",
      "analysis": { ... },
      "changed_symbols": [ ... ],
      "polling_url": "/api/v1/analyses/{id}/status"  // if 202
    }
    """
```

---

## Testing Strategy

| Layer | What | Approach |
|-------|------|----------|
| Unit | BFS algorithm (cycles, depth limit, confidence decay) | Mock graphs; assert node distances, confidence values, visited set |
| Unit | AST diffing per language (Python, JS, Java) | Parse fixtures with tree-sitter; diff old/new; verify symbol detection |
| Unit | Confidence formula (base × contract × defect boost) | Assert formula with known inputs; verify cap at 1.0 |
| Integration | End-to-end: git diff → symbols → BFS → confidence → markdown | Use test fixture repos (payment-service, order-service); validate accuracy manually on 10 branches |
| Integration | Bug-fix learning loop: commit with "fix" keyword → boost applied next PR | Create test branches, verify DefectHistory updated, confidence boosted |
| E2E | Real payment-service repo (or similar complex project); 5 feature branches | Manual QA review; validate test plans against real codebase complexity |

---

## Threat Matrix

N/A — No routing, shell subprocess, VCS/PR automation, executable-file classification, or process-integration boundary. Design is read-only data flow (git, graph traversal, SQL queries).

---

## Migration / Rollout

**Phase-gated feature flags** (FastAPI dependency):

```python
@router.post(.../impact-analysis", dependencies=[Depends(require_feature("FEATURE_QA_ORACLE_IMPACT_ANALYSIS"))])
```

**Rollout plan**:
1. Week 1-2: Phase 1 (Impact) — validate on 20 manual test branches; 95%+ accuracy required
2. Week 3: Phase 2 (Contract) — breaking change classification 95%+ accurate
3. Week 4-5: Phase 3 (Test Recs) — scoring formula validated; 80%+ QA adoption
4. Week 5: Phase 4 (Env Compare)
5. Week 6-7: Phase 5 (Dashboard) + E2E validation

**Rollback**: Disable feature flag → API returns 404; no data loss.

---

## Open Questions

- [ ] Should BFS async job use Celery, or inline background thread + polling?
- [ ] For very large graphs (>50k nodes), implement cursor-based pagination instead of offset/limit?
- [ ] How to handle repositories with 100+ files changed per PR (pagination UX)?
- [ ] Should bug-fix keyword list be configurable per project (e.g., custom keywords in Jira)?
- [ ] How to measure "accuracy" of impact analysis? Manual QA review sample? Defect correlation?

---

## Summary

QA Oracle extends CodeOracle's dependency graph into an advisory system that guides QA test planning through 5 integrated phases. The design leverages existing patterns (stateless services, dependency injection, ProjectRegistry orchestration), reuses GraphBuilder and AnalysisService, and introduces new models for caching, scoring, and learning. Confidence scoring balances distance decay, contract analysis, and historical defect patterns. Feature flags enable phased rollout and rapid rollback. All phases ship in v1.0 as a unified system, not incremental releases.


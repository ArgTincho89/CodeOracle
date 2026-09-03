# Proposal: QA Oracle — Code Impact Analysis

## Intent

Quality assurance teams currently operate with incomplete visibility into the cascading effects of code changes. When a PR is merged, QA receives a notification such as "function X was modified" and understands they must test X, but lacks systematic knowledge of which other functions are transitively affected—functions that call X, functions that call those callers, and so on through the dependency chain.

This creates two critical gaps:
1. **Incomplete test coverage**: QA may miss testing regions that depend on changed functions at depth 2 or deeper.
2. **Inefficient test planning**: QA must manually trace dependency chains or rely on institutional knowledge, leading to slow test-plan creation and inconsistent coverage strategies.

**CodeOracle QA Oracle** solves this by automating transitive impact analysis. Given a code change (branch diff), the system:
- Identifies which functions/classes changed at the AST level
- Performs breadth-first search (BFS) on the existing dependency graph to find all transitively impacted functions
- Detects contract/signature changes and deprecations
- Generates ranked test recommendations prioritized by impact distance and historical defect patterns
- Compares environments to identify differences between pre-production branches
- Provides a dashboard UI for QA to explore, filter, and override recommendations

This is **not** test execution history analysis—it is **code change impact propagation**. It leverages the dependency graph CodeOracle already builds and adds branch diffing and BFS traversal to detect impact.

## Scope

### In Scope
- **Phase 1**: Branch diff analysis and transitive impact propagation (AST-level change detection + BFS impact calculation)
- **Phase 2**: Contract and deprecation detection (signature changes, compatibility classification, external API tracking)
- **Phase 3**: QA test recommendations (ranked by confidence, distance penalty, and historical defect weights)
- **Phase 4**: Multi-environment comparison (INT vs PRE, or any two branch environments)
- **Phase 5**: Dashboard UI (impact graph visualization, test plan explorer, learning loop UI)
- **PR-merged workflow**: Analysis runs post-merge; advisory (no PR blocking)
- **Markdown export**: Test recommendations exportable for manual test planning
- **Learning mechanism**: System auto-detects bug-fix PRs via commit message keywords; QA can manually override

### Out of Scope
- Test execution history or CI/CD pipeline data
- Historical test pass/fail metrics
- Test case generation or test code authoring
- PR blocking or merge gate enforcement
- Real-time monitoring of running tests
- Automated test runner integration (output only; no execution orchestration)
- Performance profiling of changed code

## Capabilities

### New Capabilities

- `code-impact-analysis`: Compute transitive impact graph given two branches (baseline vs feature). Input: branch names, max depth. Output: changed functions + all impacted functions at each depth with confidence scores.
- `contract-change-detection`: Classify code changes as breaking/compatible/deprecated. Detect signature changes, return-type changes, and external API call changes.
- `test-recommendation-engine`: Generate ranked test recommendations from impact analysis, confidence scoring, and historical defect patterns. Group by test type (unit/integration/external/smoke).
- `environment-comparison`: Compare impact graphs across two environments (e.g., INT vs PRE). Aggregate and diff changes, merge recommendations.
- `impact-graph-ui`: Interactive visualization of impact graph with filtering, depth control, and confidence thresholds. Nodes colored by change type (changed=yellow, impacted=purple).
- `test-plan-export`: Export recommendations as Markdown for manual QA planning.
- `defect-learning-loop`: Track QA bug reports against changed/impacted functions; update confidence weights and historical defect patterns.

### Modified Capabilities

None—this is a pure addition to CodeOracle. No existing capabilities are modified.

## Approach

### Data Model

**Core entities**:
- `BranchImpactAnalysis`: contains changed functions + transitive impact closure
  - `branch_name`: feature branch (e.g., "feature/checkout-refactor")
  - `baseline_branch`: comparison baseline (default "main")
  - `changed_symbols`: list of `SymbolChange` (function/class that was modified)
  - `impact_closure`: graph of impacted symbols with distance and confidence
  - `analysis_timestamp`: when computed
  
- `SymbolChange`: atomic code change
  - `symbol_id`: unique function/class identifier (from existing CodeOracle dependency graph)
  - `file_path`: source file
  - `change_kind`: breaking | compatible | deprecated
  - `signature_before`: function signature before
  - `signature_after`: function signature after
  - `external_apis_added`: list of new external API calls
  - `external_apis_removed`: list of removed external API calls
  
- `ImpactNode`: transitive closure entry
  - `symbol_id`: impacted function ID
  - `distance`: shortest path distance from changed function (1 = direct caller, 2 = indirect, etc.)
  - `confidence`: 1.0 for directly changed, decays by `0.85^distance` baseline
  - `change_kind_propagation`: breaking change is "high risk", compatible is "medium", deprecated is "info"
  - `edge_frequency`: call frequency on the path (to boost confidence if heavily called)
  
- `TestRecommendation`: ranked recommendation for QA
  - `impacted_symbol_id`: what to test
  - `test_type`: unit | integration | external | smoke
  - `confidence`: overall score
  - `reason`: why recommended (e.g., "direct callee of changed function", "breaking change 2 hops away")
  - `historical_defect_weight`: 0–1 based on past bugs in this region
  - `qa_override`: optional manual confidence override by QA

### Algorithm Outline

**Phase 1 — Branch Diff Analysis**:
1. Git diff: compare baseline (e.g., main) to feature branch. Identify all changed files.
2. For each changed file:
   - Parse both versions with AST parser (language-specific: Babel for JS, TreeSitter for Go, etc.)
   - Diff AST nodes to identify function/class definitions that changed
   - Record `SymbolChange` with before/after signatures, external API calls
3. BFS on dependency graph:
   - Seed with all changed symbols (distance 0)
   - For each changed symbol at distance d, find all functions that call it (distance d+1)
   - Continue until distance reaches configurable max (default depth=5)
   - Track confidence = 1.0 at distance 0, decay by factor per hop
   - If edge has high call frequency, boost confidence
4. Output: `BranchImpactAnalysis` with changed + impacted symbols

**Phase 2 — Contract Detection**:
1. For each `SymbolChange`, classify:
   - **Breaking**: signature changed (params added/removed, type changed, return type changed)
   - **Compatible**: signature unchanged, only implementation changed
   - **Deprecated**: symbol has `@deprecated` annotation
2. For external APIs: track `external_apis_added` and `external_apis_removed`
3. For each impacted symbol, propagate change kind (breaking change → high confidence recommendation)

**Phase 3 — Test Recommendations**:
1. For each symbol in impact closure (changed or impacted):
   - Base confidence = impact node's confidence score
   - Apply distance penalty (already baked in Phase 1)
   - Boost if historical defects exist in this function or its callers
   - Classify test type: unit (direct change) | integration (1–2 hops) | external (changed external API calls) | smoke (3+ hops, lower priority)
2. Score: `confidence * (1 - distance_penalty) * (1 + historical_defect_weight)`
3. Sort descending by score
4. Group by test type
5. Output: ranked list with reasons

**Phase 4 — Environment Comparison**:
1. Compute Phase 1–3 for both environments (e.g., INT→main vs PRE→main)
2. Diff the two impact closures: what changed between environments?
3. Aggregate and merge recommendations; highlight environment-specific findings
4. Output: single merged test plan with environment context

**Phase 5 — UI Components**:
- **Impact Graph View**: Nodes = functions, edges = call relationships. Color by change type (yellow=changed, purple=impacted). Interactive depth slider, confidence filter.
- **Test Recommendations Panel**: Ranked table (symbol, test type, confidence, reason). Filterable by type, sortable by score. QA can mark "tested" or "override confidence".
- **Environment Comparison View**: Side-by-side diffs of INT vs PRE changes with aggregated test plan.
- **Learning Loop**: When QA marks "bug found in this region", system updates historical defect weight for that function and its callers.

### Endpoints

| Method | Path | Purpose |
|--------|------|---------|
| `POST` | `/api/projects/{id}/branches/{branch}/impact-analysis` | Compute branch impact (params: `baseline`, `depth`) |
| `GET` | `/api/projects/{id}/branches/{branch}/impact-analysis` | Retrieve cached impact analysis |
| `POST` | `/api/projects/{id}/branches/{branch}/test-recommendations` | Generate test recommendations |
| `GET` | `/api/projects/{id}/branches/{branch}/test-recommendations` | Retrieve cached recommendations |
| `POST` | `/api/projects/{id}/environment-comparison` | Compare two environment branches (params: `from_env`, `to_env`) |
| `GET` | `/api/projects/{id}/environment-comparison` | Retrieve comparison results |
| `POST` | `/api/projects/{id}/test-recommendations/{rec_id}/mark-tested` | QA marks test as executed |
| `POST` | `/api/projects/{id}/test-recommendations/{rec_id}/override-confidence` | QA overrides confidence score |
| `POST` | `/api/projects/{id}/defect-learning/{symbol_id}` | QA reports defect; system updates patterns |

## Affected Areas

| Area | Impact | Description |
|------|--------|-------------|
| `codeOracle/services/dependencyGraph.ts` | Modified | Add BFS traversal method for impact closure calculation |
| `codeOracle/services/astDiffer.ts` | New | AST-level diffing to detect function/class changes |
| `codeOracle/services/gitDiffer.ts` | New | Git diff wrapper to identify changed files between branches |
| `codeOracle/services/contractDetector.ts` | New | Signature change classification (breaking/compatible/deprecated) |
| `codeOracle/services/testRecommender.ts` | New | Rank and generate test recommendations from impact graph |
| `codeOracle/controllers/impactAnalysisController.ts` | New | HTTP endpoints for Phase 1–4 operations |
| `codeOracle/ui/ImpactGraphView.tsx` | New | React component for interactive impact graph visualization |
| `codeOracle/ui/TestRecommendationsPanel.tsx` | New | React component for ranked test recommendations |
| `codeOracle/ui/EnvironmentComparisonView.tsx` | New | React component for INT vs PRE comparison |
| `codeOracle/db/schema/impactAnalysis.sql` | New | Schema for caching impact analyses and recommendations |
| `codeOracle/db/migrations/` | New | Migration to add impact analysis tables |

## Risks

| Risk | Likelihood | Mitigation |
|------|------------|------------|
| AST parsing fails for unsupported languages | Med | Start with JavaScript/TypeScript; use TreeSitter as common backend. Document supported languages. Graceful fallback to file-level diffing. |
| False positives in dependency graph (over-recommendation) | High | Validate dependency graph against real codebase. Start with depth=2, increase gradually. QA override reduces impact. Historical defect learning refines scoring. |
| Performance: BFS on large dependency graphs (1000+ nodes) | Med | Implement caching of impact analyses. Lazy compute on-demand. Consider incremental caching (update only affected subgraph on new PR). |
| Learning loop feedback lag (QA defects not immediately improving recommendations) | Low | Accept 1–2 PR cycle lag for learning. Prioritize immediate manual override for urgent changes. |
| Environment drift (INT vs PRE very different, comparison confusing) | Med | Clearly label environment-specific findings. Provide baseline-to-baseline comparison as fallback. Document environment assumptions. |
| QA unfamiliarity with confidence scores | Low | Provide clear explanations for each recommendation (e.g., "direct callee of changed function"). Include case studies in onboarding. |

## Rollback Plan

**If system produces noisy/incorrect recommendations**:
1. Immediately disable QA dashboard UI (`feature_flag: qa-oracle-ui = false`)
2. Continue caching impact analyses for forensics
3. Revert Phase 1–3 services; keep Phase 1 (BFS calculation) for future tuning
4. QA reverts to manual impact tracing via dependency graph UI
5. Root cause: validate AST parser accuracy against real codebase; tune confidence formula; improve external API detection

**If performance degrades (API timeout)**:
1. Reduce default `depth` from 5 to 2
2. Implement async job queue for large analyses (return job ID, QA polls for results)
3. Add caching layer (Redis) for frequently-accessed branches (main, develop, staging)
4. Reduce graph traversal scope to affected modules only (if dependency graph supports module-level partitioning)

**If learning loop produces noisy data**:
1. Disable auto-learning; require QA manual override only (removes keyword-based detection)
2. Rebuild historical defect patterns from scratch
3. Reset confidence weights to baseline

## Dependencies

- **CodeOracle dependency graph** (existing): must be built and up-to-date before running impact analysis
- **Git repository access** (existing): clone + branch switching for diffing
- **AST parsing libraries**: Babel (JS), TreeSitter (Go/Rust/Python), or language-specific parsers
- **Database**: schema additions to persist impact analyses and recommendations
- **React/frontend framework**: for UI components (match existing CodeOracle tech stack)

## Success Criteria

- [ ] Branch impact analysis computes in < 5 seconds for typical PR (< 50 changed functions, depth=5)
- [ ] Impact closure includes all transitively impacted functions at depth ≤ 5 with confidence scores
- [ ] Contract detection correctly classifies ≥ 95% of breaking vs compatible changes (validated against manual samples)
- [ ] Test recommendations ranked by confidence; QA can filter by test type and confidence threshold
- [ ] Environment comparison correctly diffs two branches and produces merged recommendation list
- [ ] Dashboard UI renders impact graph interactively with 50+ node graphs performantly
- [ ] QA can export recommendations as Markdown (for teams without CodeOracle dashboard access)
- [ ] Learning loop correctly tracks QA bug reports and updates historical defect weights within 1 PR cycle
- [ ] System handles PR with 100+ changed functions without timeout or OOM
- [ ] Rollback plan validated (features toggle off cleanly, QA can revert to manual workflows)

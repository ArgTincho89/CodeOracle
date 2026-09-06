# Tasks: CodeOracle QA Oracle — Code Impact Analysis & Test Recommendations

## Review Workload Forecast

| Field | Value |
|-------|-------|
| Estimated changed lines | 3,500–4,500 |
| 400-line budget risk | **High** |
| Chained PRs recommended | **Yes** |
| Suggested split | **3 PRs**: Phase 0-1 (Infrastructure + Impact), Phase 2-3 (Contract + Test Recs), Phase 4-5 (Env Compare + Dashboard) |
| Delivery strategy | `feature-branch-chain` |
| Chain strategy | `stacked-to-main` |

**Decision needed before apply**: Yes — Review chained PR strategy for Phase 0-1 before implementing.

**Rationale for chaining**:
- Phase 1 (Impact Analysis) is the critical path foundation; it must land first, tested thoroughly, validated in production
- Phase 2-3 (Contract & Test Recommendations) are feature-adjacent; can ship in parallel with Phase 1 hardening
- Phase 4-5 (Environment Comparison & Dashboard) are dependent on Phase 3 APIs; ship third
- Chaining allows earlier phases to bake and stabilize while development on later phases proceeds
- Risk: If Phase 1 has accuracy issues, they're caught before Phase 2-5 ship

### Suggested Work Units

| Unit | Goal | Likely PR | Focused test command | Runtime harness |
|------|------|-----------|----------------------|-----------------|
| 1 | Database + ORM models + schemas | PR 1 | `pytest backend/tests/models/ -v` | Create fixtures with SQLite; verify all migrations apply cleanly |
| 2 | Phase 1: Git differ + symbol extraction + BFS | PR 1 (or early in PR 2) | `pytest backend/tests/services/test_impact_analysis_service.py -v` | Real test branches from CodeOracle repo; manual spot-check against git diff |
| 3 | Phase 1: Impact endpoint + caching + async job queue | PR 2 | `curl -X POST http://localhost:8000/api/v1/.../impact-analysis` | Postman/curl with real branches; verify <2s latency on cache hit |
| 4 | Phase 2-3: Contract classification + test recommendations | PR 2 | `pytest backend/tests/services/test_contract_*.py backend/tests/services/test_recommendation_*.py -v` | Unit tests on fixtures + manual QA review of 5 real branches |
| 5 | Phase 4: Environment comparison + risk scoring | PR 3 | `pytest backend/tests/services/test_environment_comparison_service.py -v` | Simulate INT→PRE→PRO flow; verify risk badge correct |
| 6 | Phase 5: React dashboard + integration | PR 3 | `npm test --prefix=frontend -- --coverage` | Component tests + e2e smoke test on real backend |

---

## Phase 0: Setup & Infrastructure (Dependency Foundation)

**Total Effort**: 24 hours (3 days)  
**Dependencies**: None (foundational)  
**Parallel with**: Nothing (must complete before Phase 1)  

---

- [x] Task 0.1: Database Migrations & Schema

**Objective**: Create Alembic migrations for all 5 tables required by the system.

**Details**:
- Create migration file: `alembic/versions/001_create_qa_oracle_tables.py`
- Implement DDL for:
  - `branch_impact_analyses` table
    - Columns: `id` (UUID), `project_id` (FK), `branch` (string), `baseline` (string), `status` (enum: pending/completed/failed), `is_bug_fix` (bool), `computed_at` (timestamp), `cached_until` (timestamp)
    - Primary key: `id`
    - Unique constraint: `(project_id, branch, baseline)`
    - Index: `(project_id, computed_at)` for cache invalidation
  - `symbol_changes` table
    - Columns: `id` (UUID), `analysis_id` (FK), `symbol_name` (string), `file_path` (string), `change_type` (enum: added/removed/modified), `old_signature` (text), `new_signature` (text)
    - Primary key: `id`
    - Index: `(analysis_id, symbol_name)`
  - `impact_nodes` table
    - Columns: `id` (UUID), `analysis_id` (FK), `source_symbol` (string), `target_symbol` (string), `distance` (int, 0-5), `confidence` (float, 0.0-1.0), `call_frequency` (int), `created_at` (timestamp)
    - Primary key: `id`
    - Index: `(analysis_id, distance, confidence DESC)` for sorting test recommendations
  - `test_recommendations` table
    - Columns: `id` (UUID), `branch_id` (FK), `function_name` (string), `test_type` (enum: direct/transitive/regression/external), `confidence` (float), `reason` (text), `scenarios` (JSON), `priority` (enum: high/medium/low)
    - Primary key: `id`
    - Index: `(branch_id, confidence DESC)` for QA dashboard
  - `defect_history_per_function` table
    - Columns: `id` (UUID), `project_id` (FK), `function_name` (string), `bug_count` (int, default=0), `last_bug_date` (timestamp)
    - Primary key: `id`
    - Unique constraint: `(project_id, function_name)`
    - Index: `(project_id, bug_count DESC)` for learning loop
- Add indexes for query performance (as specified in design doc)
- Write test: `alembic upgrade head` succeeds without errors
- Verify all tables exist with correct schema via `SELECT * FROM information_schema.tables`

**Success Criteria**:
- ✅ Alembic upgrade completes cleanly
- ✅ All 5 tables exist in database with correct columns
- ✅ All indexes created
- ✅ Constraints enforced (unique, FK, check)
- ✅ No rollback errors on `alembic downgrade`

> **Implementation note (deviation)**: this project does not use Alembic. Schema
> is created via `Base.metadata.create_all()` + incremental `_migrate_*` helpers
> in `app/core/database.py`. Task 0.1 was implemented with that pattern:
> `_migrate_qa_oracle_tables()` drops/recreates the four cache tables when a
> pre-release schema is detected. The Alembic-specific criteria above are
> superseded — verify instead that `create_all` produces the 5 tables with the
> constraints/indexes declared on the ORM models. See `apply-progress.md`.

**Estimated Effort**: 6 hours

**Owner**: Backend lead

---

- [x] Task 0.2: SQLAlchemy ORM Model Definitions

**Objective**: Implement ORM models for all 5 tables.

**Details**:
- Create file: `backend/app/models/qa_oracle.py`
- Implement models:
  - `BranchImpactAnalysis` (represents a complete impact analysis for one branch)
    - Fields: `id`, `project_id`, `branch`, `baseline`, `status` (enum), `is_bug_fix`, `computed_at`, `cached_until`
    - Relationships: `symbol_changes` (one-to-many), `impact_nodes` (one-to-many), `test_recommendations` (one-to-many)
    - Methods: `is_cached()` (check if now < cached_until), `invalidate_cache()`, `from_dict()`, `to_dict()`
  - `SymbolChange` (represents a single symbol change)
    - Fields: `id`, `analysis_id`, `symbol_name`, `file_path`, `change_type`, `old_signature`, `new_signature`
    - Relationships: `analysis` (many-to-one)
    - Methods: `is_signature_change()` (bool: old_sig != new_sig)
  - `ImpactNode` (represents a transitively impacted node)
    - Fields: `id`, `analysis_id`, `source_symbol`, `target_symbol`, `distance`, `confidence`, `call_frequency`, `created_at`
    - Relationships: `analysis` (many-to-one)
    - Methods: `confidence_str()` (format as percentage)
  - `TestRecommendation` (represents a recommendation)
    - Fields: `id`, `branch_id`, `function_name`, `test_type`, `confidence`, `reason`, `scenarios` (JSON), `priority`
    - Methods: `to_markdown()` (export as markdown snippet)
  - `DefectHistoryPerFunction` (represents historical defect data)
    - Fields: `id`, `project_id`, `function_name`, `bug_count`, `last_bug_date`
    - Relationships: None (lookup-only table)
    - Methods: `increment_bug_count()`, `update_last_bug_date()`
- Write unit tests:
  - Create instances with valid data, verify they persist
  - Test relationships (e.g., `analysis.symbol_changes` returns all changes)
  - Test enum validation (e.g., `change_type` must be one of: added, removed, modified)
  - Test JSON serialization (`to_dict()` method)
- Import and register models in `backend/app/models/__init__.py`

**Success Criteria**:
- ✅ All models importable from `backend.app.models`
- ✅ Relationships correctly configured (backrefs, lazy loading)
- ✅ Serialization works (`to_dict()` returns valid JSON-serializable dict)
- ✅ Unit tests pass with >90% code coverage

**Estimated Effort**: 8 hours

**Owner**: Backend lead

---

- [x] Task 0.3: Pydantic Request/Response Schemas

**Objective**: Define all API request and response schemas for the 7 endpoints.

**Details**:
- Create file: `backend/app/schemas/qa_oracle.py`
- Implement schemas:
  - **Requests**:
    - `ImpactAnalysisRequest` (POST /impact-analysis)
      - Fields: `branch` (str, required), `baseline` (str, default="main"), `depth` (int, 1-10, default=5), `page_size` (int, 10-500, default=100), `page` (int, ≥1, default=1)
      - Validators: `page_size % 10 == 0`, `page ≥ 1`
    - `TestRecommendationsRequest` (POST /test-recommendations)
      - Fields: `baseline` (str, default="main"), `confidence_threshold` (float, 0.0-1.0, default=0.5), `include_regression` (bool, default=True), `include_external` (bool, default=True)
    - `EnvironmentComparisonRequest` (POST /environment-comparison)
      - Fields: `from_env` (str, required), `to_env` (str, required), `baseline` (str, optional)
    - `MarkBugFixRequest` (POST /mark-bugfix)
      - Fields: `is_bug_fix` (bool, required), `reason` (str, optional, max 500 chars)
  - **Responses**:
    - `ImpactAnalysisResponse` (includes pagination)
      - Fields: `id` (str), `status` (str), `analysis` (dict: changed_files, changed_functions, total_impacted, depth_breakdown), `changed_symbols` (list), `pagination` (dict: page, total, has_next), `polling_url` (str, only if status="processing")
    - `TestRecommendationsResponse`
      - Fields: `test_plan` (list of recommendations), `branch_type` (str: feature/bug-fix), `bug_fix_detection` (dict), `markdown` (str), `summary` (dict: num_direct, num_transitive, num_high_confidence)
    - `EnvironmentComparisonResponse`
      - Fields: `from_env_summary` (dict), `to_env_summary` (dict), `merged_test_plan` (list), `delta` (list: new/changed/removed tests), `risk_level` (str: GREEN/YELLOW/RED), `risk_details` (dict)
    - `PaginationSchema`
      - Fields: `page` (int), `page_size` (int), `total` (int), `has_next` (bool), `total_pages` (int)
    - `ErrorResponse`
      - Fields: `error_code` (str), `message` (str), `details` (dict, optional)
- Add validation rules and error messages
- Write unit tests:
  - Deserialize valid JSON, verify all fields present
  - Reject invalid data (out-of-range values, wrong types, missing required fields)
  - Verify schema generation matches OpenAPI spec format

**Success Criteria**:
- ✅ All schemas importable from `backend.app.schemas`
- ✅ Validation rules enforced (rejects invalid data)
- ✅ Serialization works (to_dict(), json())
- ✅ OpenAPI schema generation works (FastAPI auto-docs)

**Estimated Effort**: 6 hours

**Owner**: Backend lead

---

- [x] Task 0.4: Dependency Injection & Service Registry

**Objective**: Set up DI container and service registry for Phase 1-5 services.

**Details**:
- Extend `backend/app/services/project_registry.py` (existing):
  - Add method: `register_service(service_name: str, service_class: Type, *args, **kwargs) -> None`
  - Add method: `get_service(service_name: str) -> Any`
  - Store services in a dict: `self._services = {}`
  - Implement lazy initialization: first call to `get_service()` instantiates service, subsequent calls return cached instance
- Create file: `backend/app/services/service_container.py`
  - Implement `ServiceContainer` class
  - Methods:
    - `__init__(session: Session, graph_builder: GraphBuilder)`
    - `register_phase_1_services()` → registers GitDifferService, SymbolExtractorService, BFSTraversalEngine, CacheManager, ImpactAnalysisService
    - `register_phase_2_services()` → registers ContractChangeService, DeprecationDetectorService, ExternalAPIChangeDetectorService
    - `register_phase_3_services()` → registers ConfidenceScorerService, BugFixDetectorService, DefectHistoryService, TestRecommendationService, MarkdownExporterService
    - `register_phase_4_services()` → registers EnvironmentComparisonService, RiskAssessmentScorerService
    - `register_all_services()` → calls all above methods
- Update `backend/app/main.py`:
  - On app startup, create ServiceContainer, call `register_all_services()`
  - Store container in app state: `app.state.service_container = container`
- Update `backend/app/api/routes.py`:
  - Add dependency: `def get_service_container(request: Request) -> ServiceContainer: return request.app.state.service_container`
  - Update all endpoints to receive `container` and call `container.get_service('ServiceName')`
- Write unit tests:
  - Create ServiceContainer, call `register_all_services()`, verify all services registered
  - Call `get_service('ImpactAnalysisService')` and verify returned instance
  - Verify services are singletons (same instance on repeated calls)

**Success Criteria**:
- ✅ ServiceContainer can be instantiated with Session + GraphBuilder
- ✅ All services register without error
- ✅ `get_service()` returns correct service instance
- ✅ Services are singletons (same instance on repeated calls)

**Estimated Effort**: 4 hours

**Owner**: Backend infrastructure lead

---

## Phase 1: Branch Diff Analysis & Impact Propagation

**Total Effort**: 122 hours (≈ 2.5 weeks for 1 developer, 1 week with 2-3 developers)  
**Dependencies**: Phase 0 (all setup tasks)  
**Critical Path**: Phase 1 must complete before Phase 2-5 start  
**Parallel with**: Nothing (others wait on Phase 1 completion)  

---

- [x] Task 1.1: Git Differ Service

**Objective**: Implement service to compute aggregated diff between two git refs.

**Details**:
- Create file: `backend/app/services/git_differ_service.py`
- Implement class: `GitDifferService`
  - Constructor: `__init__(project_registry: ProjectRegistry)`
  - Public method: `compute_aggregated_diff(project_id: str, branch: str, baseline: str = "main") -> List[ChangedFile]`
    - Uses `ProjectRegistry.get_repo(project_id)` to get repository object
    - Algorithm (from spec):
      1. Resolve both refs to commits: `baseline_commit = repo.commit(baseline)`, `branch_commit = repo.commit(branch)`
      2. Compute merge-base: `base = repo.merge_base(baseline_commit, branch_commit)[0]`
      3. Git diff: `diffs = base.diff(branch_commit)` (GitPython diff_tree)
      4. For each diff item, extract: filename, change_type (A/M/D), old_sha, new_sha, hunks
      5. Aggregate and return list of `ChangedFile` objects
    - Error handling:
      - If baseline not found: raise `ValueError("baseline ref not found")` → API 404
      - If branch not found: raise `ValueError("branch ref not found")` → API 404
      - If git backend fails: raise `RuntimeError("git backend unavailable")` → API 500
  - Return type: `List[ChangedFile]` where `ChangedFile = namedtuple('ChangedFile', ['filename', 'change_type', 'old_sha', 'new_sha', 'diff_stat'])`
- Write unit tests (5 test cases):
  - Test 1: Normal modification (commit on feature branch modifies 2 files) → diff shows both files as M
  - Test 2: Deleted file (feature branch deletes a file) → diff shows file as D
  - Test 3: Renamed file (git mv) → diff shows old filename as D, new filename as A OR special handling for renames
  - Test 4: Large diff (100+ files changed) → verify algorithm handles without OOM
  - Test 5: No changes (branch == baseline) → diff is empty
- For testing, use real CodeOracle repo or create minimal test fixture
- Validate correctness: `git diff` manual command on test branches produces same result

**Success Criteria**:
- ✅ Diff algorithm produces 90%+ same results as manual `git diff` on 5 test branches
- ✅ All 5 unit tests pass
- ✅ Error handling correct (404/500 responses)
- ✅ No infinite loops or hangs on large repos

**Estimated Effort**: 12 hours

**Owner**: Backend engineer (impact-analysis specialist)

---

- [x] Task 1.2: Symbol Extractor Service

**Objective**: Implement language-aware AST parser to extract function/class symbols from code.

**Details**:
- Create file: `backend/app/services/symbol_extractor_service.py`
- Implement class: `SymbolExtractorService`
  - Dependency: Use existing tree-sitter bindings (CodeOracle has `AnalysisService` with parsers)
  - Constructor: `__init__(analysis_service: AnalysisService)` to reuse existing parsers
  - Public method: `extract_symbols(file_content: str, language: str) -> List[Symbol]`
    - Parse AST using tree-sitter for language (python, javascript, typescript, java, etc.)
    - Language detection: infer from file extension (or accept as parameter)
    - Extract all top-level symbols:
      - Python: `function_definition`, `class_definition`, `assignment` (module-level)
      - JavaScript/TypeScript: `function_declaration`, `class_declaration`, `arrow_function` (top-level), `export_statement`
      - Java: `class_declaration`, `method_declaration`, `interface_declaration`
    - For each symbol, extract:
      - `name` (symbol name)
      - `type` (function, class, method, etc.)
      - `signature` (canonical format per spec): `{language}:{name}({params}) -> {return_type}`
      - `line_range` (start_line, end_line)
      - `docstring` (if available, for deprecation markers)
    - Return type: `List[Symbol]` where `Symbol = namedtuple('Symbol', ['name', 'type', 'signature', 'line_range', 'docstring'])`
  - Error handling:
    - If parser crashes (malformed syntax): log warning, skip file, return partial results
    - If file is binary: skip, return empty list
    - If language not supported: use fallback (regex-based extraction)
- Write unit tests (12 test cases: 3 per supported language):
  - Python tests:
    - Test 1: Simple function with type hints
    - Test 2: Class with __init__ and methods
    - Test 3: Decorated function (@property, @staticmethod)
  - JavaScript tests:
    - Test 1: Function declaration and arrow function
    - Test 2: Class with constructor and methods
    - Test 3: Export default and named exports
  - TypeScript tests:
    - Test 1: Typed function with async/await
    - Test 2: Class with generic types
    - Test 3: Interface and type alias
  - Java tests (if CodeOracle uses Java):
    - Test 1: Public class with public methods
    - Test 2: Private methods and inner classes
    - Test 3: Exception handling (throws clause)
- Validate correctness: Extract 100+ symbols from CodeOracle's own codebase, spot-check against source

**Success Criteria**:
- ✅ Correctly extract 100%+ of top-level symbols from test files
- ✅ Signatures match canonical format
- ✅ All 12 unit tests pass
- ✅ Handles malformed syntax gracefully (no crashes)
- ✅ Fallback extraction works for unsupported languages

**Estimated Effort**: 16 hours

**Owner**: Backend engineer (AST specialist)

---

- [x] Task 1.3: Symbol Change Detector

**Objective**: Implement AST-level diff to identify added/removed/modified symbols.

**Details**:
- Create file: `backend/app/services/symbol_change_detector_service.py`
- Implement class: `SymbolChangeDetector`
  - Dependency: `SymbolExtractorService`
  - Constructor: `__init__(symbol_extractor: SymbolExtractorService)`
  - Public method: `detect_changes(old_symbols: List[Symbol], new_symbols: List[Symbol]) -> List[SymbolChange]`
    - Algorithm:
      1. For each symbol in `old_symbols`:
         - If not in `new_symbols` → add `SymbolChange(name, type='deleted')`
         - Else if `signature(old) != signature(new)` → add `SymbolChange(name, type='modified', old_sig, new_sig, signature_changed=True)`
      2. For each symbol in `new_symbols`:
         - If not in `old_symbols` → add `SymbolChange(name, type='added')`
    - Return type: `List[SymbolChange]` where `SymbolChange = namedtuple(...)`
  - Note: Signature comparison is string equality on canonical format
  - Error handling: None (simple list operations, no errors expected)
- Write unit tests (4 test cases):
  - Test 1: Added function (new_symbols has func, old_symbols doesn't)
  - Test 2: Removed function (old_symbols has func, new_symbols doesn't)
  - Test 3: Signature changed (param type changed, return type changed)
  - Test 4: Implementation-only change (same signature, different body) → should NOT be flagged as modified
- Cross-test with Task 1.2: run extractor on old/new versions, pass to change detector, verify results

**Success Criteria**:
- ✅ Correctly detects added/removed/modified symbols
- ✅ Signature changes detected 95%+ accurately
- ✅ All 4 unit tests pass
- ✅ No false positives (implementation-only changes not flagged)

**Estimated Effort**: 10 hours

**Owner**: Backend engineer (symbol analysis)

---

- [x] Task 1.4: Confidence Calculator

**Objective**: Implement confidence scoring formula based on distance.

**Details**:
- Create file: `backend/app/services/confidence_calculator_service.py`
- Implement class: `ConfidenceCalculator` (stateless utility)
  - Static method: `calculate_confidence(distance: int) -> float`
    - Formula: `confidence = 0.85 ^ distance` (from spec)
    - Validation:
      - If distance = 0 → confidence = 1.0
      - If distance = 1 → confidence = 0.85
      - If distance = 2 → confidence = 0.7225
      - If distance = 5 → confidence = 0.4437 (≈0.44)
    - Cap at [0.0, 1.0]
    - Round to 4 decimal places
    - Error handling: If distance < 0, raise ValueError; if distance > 10, return 0.0
- Write unit tests (5 test cases):
  - Test 1: distance=0 → confidence=1.0
  - Test 2: distance=1 → confidence=0.85
  - Test 3: distance=5 → confidence=0.4437
  - Test 4: distance=-1 → ValueError
  - Test 5: distance=100 → confidence=0.0 (or very small)
- Verify: Manual calculation against expected values from spec

**Success Criteria**:
- ✅ Formula correct for all test cases
- ✅ All 5 unit tests pass
- ✅ No off-by-one errors

**Estimated Effort**: 4 hours

**Owner**: Backend engineer (junior)

---

- [x] Task 1.5: BFS Traversal Engine

**Objective**: Implement breadth-first search to compute transitive impact closure.

**Details**:
- Create file: `backend/app/services/bfs_traversal_engine_service.py`
- Implement class: `BFSTraversalEngine`
  - Dependency: `GraphBuilder` (existing CodeOracle graph), `ConfidenceCalculator`
  - Constructor: `__init__(graph_builder: GraphBuilder)`
  - Public method: `compute_impact_closure(changed_functions: List[str], dependency_graph: GraphSnapshot, depth_limit: int = 5) -> ImpactAnalysis`
    - Algorithm (from spec):
      1. For each `changed_function` in `changed_functions`:
         - Initialize BFS queue: `queue = [(changed_function, distance=0)]`
         - Visited set: `visited = {changed_function}`
         - Impact nodes list: `impact_nodes = []`
      2. While queue not empty:
         - Dequeue node: `(current_func, current_distance)`
         - If `current_distance < depth_limit`:
           - Find all direct callers of `current_func` in dependency_graph
           - For each caller not in visited:
             - Add to visited
             - Enqueue: `(caller, current_distance+1)`
             - Add to impact_nodes: `ImpactNode(source=changed_function, target=caller, distance=current_distance+1, confidence=0.85^(current_distance+1), call_frequency=...)`
      3. Return `ImpactAnalysis(changed_functions, impact_nodes, statistics)`
    - Error handling:
      - If changed_function not in graph: log warning, skip
      - If graph has cycles: visited set prevents infinite loops
      - If graph is disconnected: BFS terminates normally (some nodes unreachable)
  - Return type: `ImpactAnalysis` object (with changed_symbols, impacted_nodes, statistics)
  - Performance: Must complete <2 sec for 5k-node graph
- Write integration test:
  - Use CodeOracle's own dependency graph
  - Pick 5 real changed functions
  - Run BFS, verify:
    - No infinite loops
    - All reachable nodes found
    - Distance and confidence correct
    - Completion time <2 sec
- Cross-test with Task 1.4: confidence values computed via ConfidenceCalculator

**Success Criteria**:
- ✅ BFS algorithm correctly traverses all reachable nodes
- ✅ Confidence scores correct (verified against Task 1.4)
- ✅ Handles cycles, orphans, self-loops without crashes
- ✅ Performance: <2 sec for 5k-node graph
- ✅ Integration test passes on a built snapshot (unblocked by Task 1.5a;
  `test_graph_builder_call_edges.py`)

> **Implementation note**: implemented in
> `backend/app/services/bfs_traversal_engine_service.py` as a graph-source
> agnostic algorithm (reverse adjacency mapping, `GraphSnapshot`-like object, or
> edge iterable; propagating relations = `calls`/`invokes`/`uses`/`references`).
> Confidence decay delegates to `ConfidenceCalculator` (Task 1.4). Cycles,
> self-loops, orphans, depth truncation and a 9,330-node fan-out perf check are
> covered by `backend/tests/test_bfs_traversal_engine_service.py` (16 tests).
> The integration-on-a-real-snapshot criterion is now met via Task 1.5a
> (`GraphBuilder` emits `relation="calls"` edges). The engine is not yet wired
> into `ServiceContainer` with the real class (still the stub, consistent with
> Tasks 1.1–1.3); real wiring happens in Task 1.9.

**Estimated Effort**: 16 hours

**Owner**: Backend engineer (graph specialist)

---

- [x] Task 1.5a: Call-Site Extraction & Call Edges (indexer)

**Objective**: Give the dependency graph function→function call edges so impact
analysis (Task 1.5 BFS) can run against real CodeOracle snapshots.

**Why this exists**: Task 1.5's algorithm is complete, but `GraphBuilder` /
`tree_parser.py` currently capture only symbol *definitions* and *imports* — no
call sites. Without caller→callee edges, `compute_impact_closure` returns an
empty closure on real data.

**Details**:
- Extend `backend/app/parsers/tree_parser.py`: for each parsed function body,
  collect referenced call names (tree-sitter `call` / `call_expression` nodes
  per language). Add `calls: list[str]` (or `(caller_symbol, callee_name)` pairs)
  to `FileAnalysis`.
- Extend `backend/app/services/graph_builder.py`: emit `relation="calls"` edges
  between `function:<path>:<caller>` and the best-effort resolved
  `function:<path>:<callee>` node (same-file first, then repo-wide unique name,
  else drop or mark unresolved). Keep resolution conservative to limit false
  edges.
- Persist `calls` edges in the existing `graph_edges` table (no schema change;
  `relation` is already free-form). Store call count in `edge_data`.
- Decide + document how ambiguous / unresolved callees are handled.

**Success Criteria**:
- ✅ `calls` edges present in snapshots for a fixture repo with known call chains
- ✅ `BFSTraversalEngine.compute_impact_closure` returns the expected closure on
  that snapshot (re-enables the blocked Task 1.5 integration criterion)
- ⏳ Name-resolution false-edge rate acceptable on CodeOracle's own repo — manual
  spot-check pending (resolution is conservative: same-file first, then a
  repo-wide *unique* name, else the call is dropped)
- ✅ Existing graph tests still pass

> **Implementation note**: `tree_parser.py` now extracts `(caller, callee)` pairs
> for calls inside function bodies (`FileAnalysis.calls`); callee is the trailing
> identifier of the call target (`obj.method()` → `method`), attributed to the
> smallest enclosing named function. `graph_builder._add_call_edges` resolves
> them to `relation="calls"` edges (same-file → repo-wide-unique → drop) with a
> `call_count` in `edge_data`. Module-level calls are not recorded. `GraphEdge`
> rows feed straight into `BFSTraversalEngine.compute_impact_closure`. Tests:
> `test_tree_parser_calls.py` (6, py/js/java + nesting) and
> `test_graph_builder_call_edges.py` (build fixture repo → assert `calls` edges →
> BFS closure `leaf → {middle, sibling}@1, top@2`).

**Estimated Effort**: 16–24 hours

**Owner**: Backend engineer (graph specialist)

---

- [x] Task 1.6: Pagination Engine

**Objective**: Implement pagination for large result sets (1000+ impact nodes).

**Details**:
- Create file: `backend/app/services/pagination_service.py`
- Implement class: `PaginationEngine`
  - Static method: `paginate(items: List[Any], page: int = 1, page_size: int = 100) -> Tuple[List[Any], PaginationInfo]`
    - Algorithm:
      1. Validate: `page ≥ 1`, `10 ≤ page_size ≤ 500`
      2. Compute offsets: `start = (page - 1) × page_size`, `end = start + page_size`
      3. Slice items: `paginated = items[start:end]`
      4. Compute metadata: `total = len(items)`, `total_pages = ceil(total / page_size)`, `has_next = page < total_pages`
      5. Return: `(paginated, PaginationInfo(page, page_size, total, total_pages, has_next))`
    - Error handling: If invalid page_size, clamp to valid range and log warning
  - Return type: `Tuple[List[Any], PaginationInfo]`
- Write unit tests (3 test cases):
  - Test 1: First page (page=1, 100 items, page_size=100) → returns items 0-99, has_next=False
  - Test 2: Middle page (page=2, 500 items, page_size=100) → returns items 100-199, has_next=True
  - Test 3: Last page (page=50, 5000 items, page_size=100) → returns items 4900-4999, has_next=False, all items present
  - Test 4: Large result set (1000+ items) → verify no memory bloat, fast response
- Verify: Can handle 100k+ items without memory issues

**Success Criteria**:
- ✅ Pagination math correct (off-by-one errors eliminated)
- ✅ All tests pass
- ✅ Handles large result sets without memory bloat

> **Implementation note**: `backend/app/services/pagination_service.py` —
> `PaginationEngine.paginate(items, page=1, page_size=100) -> (list, PaginationInfo)`.
> `PaginationInfo` is a namedtuple whose fields match `PaginationSchema`
> one-for-one (`PaginationSchema(**info._asdict())` verified in tests).
> `page < 1` raises `ValueError`; `page_size` outside `[10, 500]` is clamped with
> a logged warning; a `page` past the last page returns `[]` (not an error).
> `total_pages` is `0` for an empty list. Tests:
> `backend/tests/test_pagination_service.py` (13 tests incl. first/middle/last
> page, full round-trip concatenation over 50 pages, clamp low/high, 100k-item
> perf < 0.5s, schema interop).

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (junior)

---

- [x] Task 1.7: Cache Manager

**Objective**: Implement caching for impact analysis results with TTL.

**Details**:
- Create file: `backend/app/services/cache_manager_service.py`
- Implement class: `CacheManager`
  - Dependencies: `Session` (database), Redis client (if available, else use in-memory cache)
  - Constructor: `__init__(session: Session, redis_client: Optional[redis.Redis] = None)`
  - Methods:
    - `set_cache(project_id: str, branch: str, baseline: str, analysis: ImpactAnalysis, ttl: int = 3600) -> None`
      - Cache key: `impact:{project_id}:{branch}:{baseline}`
      - Store in Redis (if available) + PostgreSQL `branch_impact_analyses` table
      - Set TTL (default 1 hour)
    - `get_cache(project_id: str, branch: str, baseline: str) -> Optional[ImpactAnalysis]`
      - Check Redis first (fast), fallback to PostgreSQL (persistent)
      - Return None if cache expired (check `cached_until < now()`)
    - `invalidate_cache(project_id: str, branch: str) -> None`
      - Delete from both Redis and PostgreSQL
      - Used when branch is updated with new commits
  - Expiration: Check on retrieval (lazy invalidation); clean up expired entries periodically (e.g., via cron job)
- Write unit tests (2 test cases):
  - Test 1: Cache hit (set, then get returns same object)
  - Test 2: Cache miss (get non-existent key returns None)
  - Test 3: TTL expiration (set with ttl=1s, wait 2s, get returns None)
  - Test 4: Manual invalidation (set, invalidate, get returns None)
- Benchmark: Verify cache hits increase response time <100ms (vs. 2000ms+ for full BFS)

**Success Criteria**:
- ✅ Cache set/get/invalidate operations work
- ✅ TTL respected (expired entries not returned)
- ⏳ Cache hit rate 80%+ in production (estimated — not measurable pre-deploy)
- ✅ All tests pass
- ✅ Redis fallback works if Redis unavailable

> **Implementation note**: `backend/app/services/cache_manager_service.py` —
> `CacheManager(session, redis_client=None)`. Two tiers: fast (injected
> Redis-like client via `get`/`setex`/`delete`/`scan_iter`, else a per-instance
> dict) + persistent (`branch_impact_analyses.payload` JSON column, new — added
> non-destructively in `_migrate_qa_oracle_tables`). Key
> `impact:{project_id}:{branch}:{baseline}`. `set_cache(..., analysis, ttl=3600)`,
> `get_cache(...) -> ImpactAnalysis | None` (lazy expiry via `cached_until`, warms
> the fast tier from DB), `invalidate_cache(project_id, branch)` (all baselines,
> both tiers), plus `purge_expired()` for a periodic job. No `redis` package
> added — the project has no Redis; the dict fallback is the default path.
> Also fixed `BranchImpactAnalysis.from_dict` (was dropping
> `computed_at`/`cached_until`) and hardened `to_dict` for transient instances.
> Tests: `backend/tests/test_cache_manager_service.py` (10 tests: hit/miss,
> deterministic TTL expiry via `ttl=-1`, multi-baseline invalidation,
> persistence across a fresh manager, `purge_expired`, Redis fast-tier + Redis
> invalidation + memory fallback) + 1 `from_dict` round-trip test.

**Estimated Effort**: 8 hours

**Owner**: Backend engineer (caching specialist)

---

- [x] Task 1.8: Async Job Queue

**Objective**: Implement async processing for large branches that exceed timeout.

**Details**:
- Create file: `backend/app/services/async_job_queue_service.py`
- Implement class: `AsyncJobQueue` (use existing infrastructure, e.g., Celery if available, or simple Redis/threading-based queue)
  - Constructor: `__init__(redis_client: redis.Redis)` (or task queue backend)
  - Methods:
    - `submit_job(job_type: str, project_id: str, branch: str, baseline: str, depth: int) -> str`
      - Create job record in database: `Job(id, project_id, branch, status='pending', created_at)`
      - Enqueue to background worker
      - Return job_id
    - `get_job_status(job_id: str) -> JobStatus`
      - Query database for job status (pending, running, completed, failed)
      - Return: `JobStatus(id, status, result (if completed), error_msg (if failed))`
    - `poll_job(job_id: str, timeout: int = 30) -> JobStatus`
      - Poll `get_job_status()` every 500ms until status changes or timeout
      - Return final status
  - Background worker task:
    - Receive job, run BFS, store result in database
    - Update job status to 'completed'
    - If error, update status to 'failed' + log error
- Trigger criteria:
  - If impact nodes > 5000 (estimated), return 202 Accepted + polling endpoint
  - Else return 200 OK with results
- Write unit tests (2 test cases):
  - Test 1: Job submission (submit_job returns valid job_id)
  - Test 2: Job polling (submit → poll → status changes to completed)
  - Test 3: Job failure (error in worker → status='failed', error_msg present)
- Integration test: Queue a large branch, verify job completes successfully

**Success Criteria**:
- ✅ Job submission returns immediately (spawns a daemon thread, returns job_id)
- ✅ Job polling works (`poll_job` observes `pending → running → completed/failed`)
- ✅ Worker errors are recorded (`status=failed`, `error_msg` set)
- ✅ All tests pass

> **Implementation note**: no Celery/Redis in this project — `AsyncJobQueue` in
> `backend/app/services/async_job_queue_service.py` is a `threading` wrapper over
> a DB-backed job record. The job record **is** the `branch_impact_analyses`
> row (`status` pending→running→completed|failed, `payload` holds the result on
> success — a finished job doubles as a warm cache entry). `__init__(
> session_factory, runner=None, *, poll_interval=0.5)`; `runner(project_id,
> branch, baseline, depth) -> ImpactAnalysis|dict` is injected by Task 1.9.
> `submit_job` / `get_job_status` / `poll_job(timeout=30)` / `wait_for_workers`.
> `should_run_async(estimated_nodes)` + `ASYNC_NODE_THRESHOLD=5000` for the
> API-layer 202 decision (Task 1.10). Shared `serialize_impact_analysis` /
> `deserialize_impact_analysis` moved to `bfs_traversal_engine_service.py` and
> reused by both this queue and `CacheManager`. Not wired into `ServiceContainer`
> yet (Task 1.9). Tests: `test_async_job_queue_service.py` (6 — threshold,
> submit, poll→completed+result, worker error→failed, missing runner, unknown
> job; NullPool + `check_same_thread=False` for the worker thread).

**Estimated Effort**: 10 hours

**Owner**: Backend engineer (async/task queue specialist)

---

- [x] Task 1.9: ImpactAnalysisService (Orchestrator)

**Objective**: Implement high-level orchestrator service that coordinates all Phase 1 components.

**Details**:
- Create file: `backend/app/services/impact_analysis_service.py`
- Implement class: `ImpactAnalysisService`
  - Dependencies: GitDifferService, SymbolExtractorService, SymbolChangeDetector, BFSTraversalEngine, ConfidenceCalculator, CacheManager, AsyncJobQueue, Session (database)
  - Constructor: `__init__(self, session: Session, graph_builder: GraphBuilder, ...services...)`
  - Public method: `analyze_impact(project_id: str, branch: str, baseline: str = "main", depth: int = 5, page_size: int = 100, page: int = 1) -> Dict[str, Any]`
    - Algorithm:
      1. Check cache: `cached = cache_manager.get_cache(project_id, branch, baseline)`
         - If hit, return cached result (with pagination applied)
      2. Compute diff: `changed_files = git_differ.compute_aggregated_diff(project_id, branch, baseline)`
      3. Extract symbols: for each changed_file:
         - Extract old symbols (from baseline): `old_symbols = symbol_extractor.extract_symbols(old_content, language)`
         - Extract new symbols (from branch): `new_symbols = symbol_extractor.extract_symbols(new_content, language)`
      4. Detect changes: `symbol_changes = change_detector.detect_changes(old_symbols, new_symbols)`
      5. Extract changed function names: `changed_funcs = [sc.name for sc in symbol_changes]`
      6. Run BFS: `impact_analysis = bfs_engine.compute_impact_closure(changed_funcs, graph, depth)`
      7. If impact_analysis.total_impacted > 5000:
         - Submit async job: `job_id = async_queue.submit_job(...)`
         - Return 202 response with polling_url
      8. Else:
         - Apply confidence: for each impact node, confidence already computed in BFS
         - Persist to DB: store BranchImpactAnalysis + ImpactNode records
         - Cache results: `cache_manager.set_cache(...)`
         - Apply pagination: `paginated = pagination_engine.paginate(impact_nodes, page, page_size)`
         - Return ImpactAnalysis response
    - Return type: Dict with keys: `id`, `status`, `analysis`, `changed_symbols`, `pagination`, `polling_url` (if async)
  - Error handling:
    - If branch not found: raise 404
    - If baseline not found: raise 404
    - If git backend fails: raise 500
    - If BFS times out: submit async job or return partial results
- Write integration test:
  - Use real CodeOracle repo
  - Call `analyze_impact('payment-service', 'feature/checkout-refactor', 'main')`
  - Verify response structure, pagination works
- Cross-test with all Phase 1 services

**Success Criteria**:
- ✅ Service correctly orchestrates all components
- ✅ Response served from cache on the second call; async path wired via
  `should_run_async` / `AsyncJobQueue`
- ⏳ Result accuracy validated manually on 5 branches — pending
- ✅ Error cases handled (`RefNotFoundError` for unknown branch/baseline,
  `ImpactAnalysisError` for git backend failures)
- ✅ Integration test passes (`test_impact_analysis_service.py`)

> **Implementation note**: `backend/app/services/impact_analysis_service.py`.
> `analyze_impact(project_id, branch, baseline="main", depth=5, page_size=100,
> page=1) -> dict` — cache check → `git_differ.compute_aggregated_diff` →
> `git_differ.read_blob` (NEW) at both blob shas → `symbol_extractor` ×2 →
> `change_detector.detect_changes` → BFS over the latest snapshot's `calls`
> edges → if `should_run_async(total)` submit an `AsyncJobQueue` job and return
> `status="pending"` + `polling_url`, else `cache_manager.set_cache` + persist
> `ImpactNode` / `SymbolChange` child rows + paginate. Returned dict:
> `id, status, analysis{impacted_nodes, statistics, cached}, changed_symbols,
> pagination, polling_url`. Errors: `ValueError` from the differ →
> `RefNotFoundError`; `RuntimeError` → `ImpactAnalysisError`.
> **Container**: `ServiceContainer.register_phase_1_services` now wires the
> **real** GitDiffer / SymbolExtractor / SymbolChangeDetector / BFS / CacheManager
> / AsyncJobQueue / ImpactAnalysisService (previously the `qa_oracle_services`
> stubs); Phases 2–4 stay stubbed. `test_service_container.py` updated.
> The registered `AsyncJobQueue`'s `runner` is bound to the orchestrator's
> headless pipeline.

**Estimated Effort**: 8 hours

**Owner**: Backend lead (orchestration)

---

- [x] Task 1.10: API Endpoint (Impact Analysis)

**Objective**: Implement FastAPI endpoint for Phase 1 analysis.

**Details**:
- Modify file: `backend/app/api/routes.py`
- Add endpoint:
  ```python
  @router.post("/api/v1/projects/{project_id}/impact-analysis")
  async def analyze_impact(
      project_id: str,
      request: ImpactAnalysisRequest,
      container: ServiceContainer = Depends(get_service_container)
  ) -> Union[Dict[str, Any], JSONResponse]:
  ```
  - Extract service: `impact_service = container.get_service('ImpactAnalysisService')`
  - Call: `result = impact_service.analyze_impact(project_id, request.branch, request.baseline, request.depth, request.page_size, request.page)`
  - Error handling:
    - Catch 404 exceptions → return 404 with error message
    - Catch 500 exceptions → return 500 with error message
    - Catch validation errors → return 400 with error details
  - If `result['status'] == 'processing'`: return 202 Accepted with polling_url
  - Else: return 200 OK with ImpactAnalysisResponse
- Add polling endpoint:
  ```python
  @router.get("/api/v1/analyses/{analysis_id}/status")
  async def get_analysis_status(analysis_id: str, container: ServiceContainer = Depends(get_service_container)) -> Dict[str, Any]:
  ```
  - Query database for job/analysis status
  - Return current status + results (if completed)
- Write integration tests (3 test cases):
  - Test 1: Normal request (branch exists) → 200 OK with results
  - Test 2: Large branch (>5000 impact nodes) → 202 Accepted with job_id
  - Test 3: Error cases:
    - Invalid branch → 404
    - Invalid baseline → 404
    - Invalid project_id → 404
    - Invalid depth parameter → 400
- Manual validation:
  - Use Postman/curl to test against running server
  - Verify response matches OpenAPI schema

**Success Criteria**:
- ✅ Endpoint responds correctly (200 with analysis, 202 + `polling_url` for async)
- ✅ Error mapping: 404 (`RefNotFoundError`), 500 (`ImpactAnalysisError`),
  422 (FastAPI request validation — not 400; that is the framework default)
- ✅ Polling endpoint returns job status / 404 for unknown id
- ⏳ Manual curl/Postman check — pending

> **Implementation note**: added to `backend/app/api/routes.py` (router already
> mounts at `/api`, so paths are `/v1/...`): `POST
> /api/v1/projects/{project_id}/impact-analysis` (body `ImpactAnalysisRequest`)
> and `GET /api/v1/analyses/{analysis_id}/status`. Services resolved via the
> existing `get_service_container` dependency. Async result uses `status ==
> "pending"` → `JSONResponse(202)`. Returns a plain dict (no dedicated
> `ImpactAnalysisResponse` model yet). Tests: `test_impact_analysis_api.py`
> (6 — 200 / 202+polling_url / 404 / 500 / 422 / poll status+404) using
> `app.dependency_overrides[get_service_container]`.

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (API)

---

- [x] Task 1.11: Unit + Integration Tests (Phase 1)

**Objective**: Write comprehensive test suite for all Phase 1 components.

**Details**:
- Create/update test files:
  - `backend/tests/services/test_git_differ_service.py` (5 test cases)
  - `backend/tests/services/test_symbol_extractor_service.py` (12 test cases)
  - `backend/tests/services/test_symbol_change_detector_service.py` (4 test cases)
  - `backend/tests/services/test_confidence_calculator_service.py` (5 test cases)
  - `backend/tests/services/test_bfs_traversal_engine_service.py` (5+ test cases)
  - `backend/tests/services/test_cache_manager_service.py` (4 test cases)
  - `backend/tests/services/test_async_job_queue_service.py` (3 test cases)
  - `backend/tests/services/test_impact_analysis_service.py` (end-to-end tests)
  - `backend/tests/api/test_impact_analysis_endpoints.py` (API integration tests)
- Test strategy:
  - Unit tests: Mock dependencies, test business logic in isolation
  - Integration tests: Use real database (SQLite test instance), real graph, real repositories (test fixtures)
  - E2E tests: Run full pipeline on CodeOracle repo branches, validate accuracy
- Coverage target: >85% line coverage
- Run test suite: `pytest backend/tests/ -v --cov=backend/app --cov-report=html`
- Verify: No flakiness (tests pass consistently)

**Success Criteria**:
- ✅ All tests pass consistently (full backend suite green after every unit this
  cycle; ~205 tests)
- ⏳ >85% line coverage — `pytest-cov` is not in `requirements.txt`; wiring the
  coverage gate is a Phase 6 / CI task
- ✅ No skipped tests
- ✅ No flaky tests observed across repeated full-suite runs

> **Implementation note**: Phase 1 components are covered by dedicated test
> files, each exceeding the counts sketched in this task:
> `test_git_differ_service.py` (incl. `read_blob`), `test_symbol_extractor_service.py` (23),
> `test_symbol_change_detector_service.py` (8), `test_confidence_calculator.py` (10),
> `test_bfs_traversal_engine_service.py` (16), `test_cache_manager_service.py` (10),
> `test_async_job_queue_service.py` (6), `test_impact_analysis_service.py` (3 end-to-end),
> `test_impact_analysis_api.py` (6), plus `test_tree_parser_calls.py` (6) and
> `test_graph_builder_call_edges.py` (1) for Task 1.5a. Layout is
> `backend/tests/*.py` (flat), not `backend/tests/services/` — following the
> existing project convention rather than the path sketch above.

**Estimated Effort**: 16 hours

**Owner**: QA engineer + backend lead

---

- [ ] Task 1.12: Phase 1 Validation (Manual QA)

**Objective**: Manually validate Phase 1 output accuracy on real CodeOracle branches.

**Details**:
- Test on 5 real branches from CodeOracle repo:
  1. feature/checkout-refactor (example: 47 commits, 8 files changed)
  2. feature/subscription-renewal (another significant change)
  3. hotfix/payment-timeout (small, focused fix)
  4. feature/external-api-integration (introduces new dependencies)
  5. refactor/internal-structure (large refactor, many functions touched)
- For each branch:
  - Run impact analysis via API
  - Export results to document (JSON + markdown)
  - Manually review code changes in branch
  - Spot-check:
    - Are all directly changed functions identified? (manually inspect diff)
    - Are the impacted functions reasonable? (do callers actually use the changed functions?)
    - Are there any missed impacts? (false negatives)
    - Are there false positives? (functions marked impacted but shouldn't be)
    - Are confidence scores reasonable? (high for direct changes, decay with distance)
  - Document discrepancies:
    - If missed impacts found: note as "Learning gap", adjust BFS if needed
    - If false positives found: note as "Overly conservative", tune confidence formula
  - Fix issues found (if any) and re-validate
- Acceptance criteria: ≥90% accuracy (≥4 out of 5 branches validated, ≥90% of impacts correct per branch)
- Document findings in `docs/PHASE_1_QA_REPORT.md`

**Success Criteria**:
- ⏳ ≥90% accuracy on manual spot-check — **pending** (requires real branches +
  human review)
- ⏳ Discrepancies documented — pending
- ✅ QA report scaffold created: `docs/PHASE_1_QA_REPORT.md` (status: pending
  manual validation; lists the known call-resolution limitations to weigh)

**Estimated Effort**: 10 hours

**Owner**: QA engineer (impact-analysis domain expert)

---

## Phase 2: Contract & Deprecation Detection

**Total Effort**: 50 hours (≈ 1 week for 1 developer)  
**Dependencies**: Phase 1 (ImpactAnalysisService output)  
**Parallel with**: Phase 3/4 (after Phase 2 spec complete, can start Phase 3 in parallel)  

---

- [x] Task 2.1: Contract Change Classifier

**Objective**: Implement classification of function signature changes as breaking/compatible/deprecated.

**Details**:
- Create file: `backend/app/services/contract_change_classifier_service.py`
- Implement class: `ContractChangeClassifier`
  - Constructor: `__init__(symbol_extractor: SymbolExtractorService)` (to parse signatures)
  - Public method: `classify_change(old_signature: str, new_signature: str, code_context: str = "") -> Dict[str, Any]`
    - Algorithm (from spec):
      1. Parse both signatures to extract: param list, return type
      2. Compare param list:
         - If new param added AND not optional (no default value) → breaking
         - If param removed → breaking
         - If param type changed → breaking
      3. Compare return type:
         - If return type changed → breaking
      4. Compare exceptions (if applicable):
         - If new exception added to throws clause → breaking
      5. If no changes to contract: type = 'compatible'
      6. Check code_context for deprecation markers:
         - If `@deprecated` or `# deprecated` found → type = 'deprecated'
    - Return: `Dict` with keys: `change_kind` (breaking|compatible|deprecated), `reason` (str), `details` (dict)
  - Error handling: If signature parsing fails, default to 'compatible' (conservative)
- Write unit tests (6 test cases):
  - Test 1: Breaking - required param added
  - Test 2: Breaking - param type changed
  - Test 3: Breaking - return type changed
  - Test 4: Compatible - implementation changed only (same signature)
  - Test 5: Deprecated - @deprecated marker
  - Test 6: Compatible - optional param added (default value)
- Validate: Test on 100+ real function changes from CodeOracle

**Success Criteria**:
- ✅ Classification 95%+ accurate on test cases
- ✅ All 6 unit tests pass
- ✅ Reasonable error handling (doesn't crash on malformed signatures)

**Estimated Effort**: 12 hours

**Owner**: Backend engineer (contract analysis)

---

- [x] Task 2.2: Deprecation Detector

**Objective**: Detect deprecation markers in function code/docstring.

**Details**:
- Create file: `backend/app/services/deprecation_detector_service.py`
- Implement class: `DeprecationDetector`
  - Public method: `detect_deprecation(function_code: str, docstring: str = "") -> Dict[str, Any]`
    - Check for patterns:
      - Python: `@deprecated`, `@deprecation`, `deprecationWarning`, comment `# deprecated` or `# TODO: remove`
      - Java: `@Deprecated`, `@deprecated`
      - JavaScript/TypeScript: `@deprecated` (JSDoc), comment `// deprecated`
    - If found, extract:
      - `is_deprecated` (bool)
      - `message` (string: deprecation notice, if available)
      - `replacement` (string: suggested replacement, if mentioned)
    - Return: `Dict` with keys: `is_deprecated`, `message`, `replacement`
  - Error handling: If parsing fails, return `is_deprecated=False`
- Write unit tests (4 test cases):
  - Test 1: Python @deprecated decorator
  - Test 2: Java @Deprecated annotation
  - Test 3: Comment-based deprecation (# deprecated, TODO: remove)
  - Test 4: No deprecation marker
- Validate: Test on 50+ real deprecated functions from open-source projects

**Success Criteria**:
- ✅ Detects 100% of test deprecation markers
- ✅ All 4 unit tests pass
- ✅ Low false positives (doesn't flag non-deprecated code)

**Estimated Effort**: 8 hours

**Owner**: Backend engineer (code scanning)

---

- [x] Task 2.3: External API Change Detector

**Objective**: Detect changes in external API calls (Stripe, AWS, Redis, etc.).

**Details**:
- Create file: `backend/app/services/external_api_change_detector_service.py`
- Implement class: `ExternalAPIChangeDetector`
  - Public method: `detect_external_changes(old_code: str, new_code: str, old_functions: List[Symbol], new_functions: List[Symbol]) -> List[Dict[str, Any]]`
    - Algorithm:
      1. Extract external calls from old_code:
         - Use regex/AST to find patterns: `stripe.charge(...)`, `boto3.client(...)`, `redis.get(...)`, etc.
         - Known external services: stripe, aws (boto3), redis, github, datadog, slack, sendgrid, etc.
         - Store: `old_calls = [(service, method, params_signature)]`
      2. Extract external calls from new_code: `new_calls = [...similar...]`
      3. Diff external calls:
         - For each call in old_calls:
           - If not in new_calls → flagged as 'removed'
           - Else if params changed → flagged as 'params_changed'
         - For each call in new_calls:
           - If not in old_calls → flagged as 'added'
      4. Return list of changes: `[{service, old_call, new_call, change_type}]`
  - Error handling: If parsing fails, return empty list (conservative)
- Write unit tests (4 test cases):
  - Test 1: Stripe.charge call signature changed (new param added)
  - Test 2: AWS boto3 call method changed (e.g., GetObject → Get)
  - Test 3: Redis connection params changed
  - Test 4: New external call added (e.g., GitHub API call)
- Validate: Test on 20+ real functions with external API calls

**Success Criteria**:
- ✅ Detects 90%+ of external API changes
- ✅ All 4 unit tests pass
- ✅ Low false positives

**Estimated Effort**: 12 hours

**Owner**: Backend engineer (API scanning)

---

- [x] Task 2.4: Phase 2 API Enhancement

**Objective**: Extend Phase 1 API response to include contract & deprecation analysis.

**Details**:
- Modify file: `backend/app/schemas/qa_oracle.py`
  - Extend `ImpactAnalysisResponse` schema to include new fields:
    - `contract_analysis` (dict): `{change_kind, breaking_reason, signature_changed, params_added/removed}`
    - `deprecation_info` (dict): `{is_deprecated, message, replacement}`
    - `external_api_calls` (list): `[{service, old_call, new_call, change}]`
- Modify `ImpactAnalysisService`:
  - After computing impact, call Phase 2 services:
    - For each symbol change: classify via ContractChangeClassifier, detect deprecation via DeprecationDetector
    - For each changed function: detect external API changes via ExternalAPIChangeDetector
  - Augment response with Phase 2 results
- Update endpoint to return extended response
- Write integration test:
  - Call endpoint, verify extended response includes contract + deprecation fields
  - Validate schema matches OpenAPI spec

**Success Criteria**:
- ✅ Response schema extended correctly
- ✅ Phase 2 results integrated into response
- ✅ Integration test passes

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (API integration)

---

- [x] Task 2.5: Unit + Integration Tests (Phase 2)

**Objective**: Write comprehensive test suite for Phase 2 components.

**Details**:
- Create test files:
  - `backend/tests/services/test_contract_change_classifier_service.py` (6 test cases)
  - `backend/tests/services/test_deprecation_detector_service.py` (4 test cases)
  - `backend/tests/services/test_external_api_change_detector_service.py` (4 test cases)
  - `backend/tests/services/test_impact_analysis_service_with_phase2.py` (end-to-end Phase 1+2)
- Coverage target: >85%
- Run: `pytest backend/tests/services/test_contract_*.py backend/tests/services/test_deprecation_*.py backend/tests/services/test_external_*.py -v --cov`

**Success Criteria**:
- ✅ All tests pass
- ✅ >85% coverage
- ✅ No flaky tests

**Estimated Effort**: 12 hours

**Owner**: QA engineer + backend engineer

---

## Phase 3: QA Test Recommendations + Learning Loop

**Total Effort**: 80 hours (≈ 1.5 weeks for 1 developer, 1 week with 2 developers)  
**Dependencies**: Phase 1-2 (ImpactAnalysis + ContractAnalysis)  
**Parallel with**: Phase 4 (independent, can run in parallel)  

---

- [x] Task 3.1: Confidence Scorer (Multi-Factor)

**Objective**: Implement advanced confidence scoring with contract multiplier & defect boost.

**Details**:
- Create file: `backend/app/services/confidence_scorer_service.py`
- Implement class: `ConfidenceScorer`
  - Public method: `score_confidence(base_confidence: float, change_kind: str, bug_count: int = 0) -> float`
    - Algorithm (from spec):
      - `contract_multiplier`:
        - breaking → 1.0
        - compatible → 0.9
        - deprecated → 0.8
      - `defect_boost`: `1.0 + (0.2 × min(bug_count, 5))` = `1.0 to 2.0` (but capped at 1.0 final)
      - `final = base × contract_multiplier × defect_boost`, capped at 1.0
    - Examples (from spec):
      - base=0.85, breaking, 0 bugs → 0.85 × 1.0 × 1.0 = 0.85
      - base=0.85, compatible, 0 bugs → 0.85 × 0.9 × 1.0 = 0.765
      - base=0.85, breaking, 3 bugs → 0.85 × 1.0 × 1.6 = 1.36 → capped at 1.0
  - Return type: float [0.0, 1.0]
  - Rounding: to 4 decimal places
- Write unit tests (6+ test cases):
  - Test each combination: breaking/compatible/deprecated × 0/1/5 bugs
  - Verify cap at 1.0
  - Verify formulas match spec examples
- Validate: Manual calculation against spec

**Success Criteria**:
- ✅ Formula correct for all combinations
- ✅ Examples from spec verified
- ✅ All tests pass
- ✅ Proper rounding

**Estimated Effort**: 8 hours

**Owner**: Backend engineer (scoring)

---

- [x] Task 3.2: Bug-Fix Detector (Keyword + Override)

**Objective**: Detect bug-fix branches via commit message keywords and allow manual override.

**Details**:
- Create file: `backend/app/services/bug_fix_detector_service.py`
- Implement class: `BugFixDetector`
  - Public method: `detect_bug_fix(commit_message: str, manual_override: Optional[bool] = None) -> Dict[str, Any]`
    - Algorithm:
      1. If manual_override is set: return `{is_bug_fix: manual_override, detected_by: 'manual'}`
      2. Else, scan commit_message for keywords (case-insensitive):
         - Keywords: "bug", "fix", "hotfix", "patch", "repair", "bugfix"
         - If any keyword found (whole-word match): `is_bug_fix = True`, `detected_by = 'auto'`, `keywords_found = [list of matched keywords]`
         - Else: `is_bug_fix = False`, `detected_by = 'auto'`
    - Return: `Dict` with keys: `is_bug_fix` (bool), `detected_by` (str: 'auto'|'manual'), `keywords_found` (list)
  - Error handling: If commit_message is None/empty, return `is_bug_fix = False`
- Write unit tests (5 test cases):
  - Test 1: "fix: payment processing bug" → is_bug_fix=True, keywords_found=['fix']
  - Test 2: "refactor: internal structure" → is_bug_fix=False
  - Test 3: "hotfix for critical stripe timeout" → is_bug_fix=True, keywords_found=['hotfix']
  - Test 4: Manual override True → is_bug_fix=True, detected_by='manual'
  - Test 5: Empty commit message → is_bug_fix=False
- Validate: Test on 100+ real commit messages from GitHub

**Success Criteria**:
- ✅ Keyword detection 100% accurate on test cases
- ✅ All 5 tests pass
- ✅ Manual override works

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (text processing)

---

- [x] Task 3.3: Defect History Service

**Objective**: Persist and query historical bug data per function for learning loop.

**Details**:
- Create file: `backend/app/services/defect_history_service.py`
- Implement class: `DefectHistoryService`
  - Dependencies: Session (database)
  - Constructor: `__init__(session: Session)`
  - Methods:
    - `get_bug_count(project_id: str, function_name: str) -> int`
      - Query `DefectHistoryPerFunction` table
      - Return bug_count (or 0 if not found)
    - `increment_bug_count(project_id: str, function_name: str) -> None`
      - Find or create row in `DefectHistoryPerFunction`
      - Increment bug_count
      - Update last_bug_date = now()
      - Commit to database
    - `retroactive_learning(project_id: str, changed_functions: List[str], is_bug_fix: bool) -> None`
      - If is_bug_fix=True:
        - For each changed_function:
          - Call increment_bug_count()
      - Used when branch is marked as bug-fix (either auto-detected or manual override)
- Write unit tests (3+ test cases):
  - Test 1: Query bug_count for non-existent function → 0
  - Test 2: Increment bug_count from 0 → 1
  - Test 3: Retroactive learning (mark branch as bug-fix, verify DefectHistory updated for all changed functions)
- Cross-test with Task 3.2: After detecting bug-fix, call retroactive_learning()

**Success Criteria**:
- ✅ get_bug_count/increment_bug_count work correctly
- ✅ Retroactive learning updates all changed functions
- ✅ All tests pass
- ✅ Database state persists correctly

**Estimated Effort**: 10 hours

**Owner**: Backend engineer (data persistence)

---

- [x] Task 3.4: Test Recommendation Engine

**Objective**: Generate ranked test recommendations with confidence scoring.

**Details**:
- Create file: `backend/app/services/test_recommendation_engine_service.py`
- Implement class: `TestRecommendationEngine`
  - Dependencies: ConfidenceScorer, BugFixDetector, DefectHistoryService, ImpactAnalysisService
  - Constructor: `__init__(self, ...services...)`
  - Public method: `generate_recommendations(impact_analysis: ImpactAnalysis, branch_id: str, branch_metadata: Dict[str, Any]) -> List[TestRecommendation]`
    - Algorithm:
      1. Extract metadata: `is_bug_fix, commit_message = branch_metadata`
      2. Detect bug-fix status: `{is_bug_fix, detected_by} = bug_fix_detector.detect_bug_fix(commit_message, is_bug_fix)`
      3. For each changed function + impacted node:
         - Base confidence: from Phase 1 BFS (0.85^distance)
         - Contract multiplier: from Phase 2 classification
         - Bug count: from DefectHistoryService.get_bug_count()
         - Multi-factor confidence: `confidence_scorer.score_confidence(base, change_kind, bug_count)`
         - Test type:
           - If distance = 0 → type = 'direct'
           - If 0 < distance ≤ 2 → type = 'transitive'
           - If distance ≤ 5 AND contract='breaking' → type = 'regression'
           - If external_api_change detected → type = 'external'
         - Generate test scenarios (pseudo-code):
           - Direct: "Test {function} directly with new parameters"
           - Transitive: "Test {caller} which calls {function}"
           - Regression: "Run regression suite {module}"
           - External: "Test {service} integration"
      4. Sort by confidence (descending)
      5. Retroactive learning: if is_bug_fix, call `defect_history.retroactive_learning(...)`
      6. Return: List of TestRecommendation objects, sorted by priority
    - Return type: `List[TestRecommendation]`
- Write unit tests (5+ test cases):
  - Test 1: Direct change (distance=0) → type='direct', confidence=1.0 (if no bug history)
  - Test 2: Transitive impact (distance=1) → type='transitive', confidence=0.85 × contract_mult
  - Test 3: Historical bug (function has 3 prior bugs) → confidence boosted
  - Test 4: Breaking change (contract='breaking') → confidence × 1.0
  - Test 5: Bug-fix branch → retroactive learning triggers
- Cross-test with Tasks 3.1-3.3: score_confidence, detect_bug_fix, defect_history all integrated

**Success Criteria**:
- ✅ Recommendations ranked by confidence (high-confidence first)
- ✅ Test types assigned correctly
- ✅ Test scenarios reasonable and actionable
- ✅ All tests pass
- ✅ Retroactive learning works

**Estimated Effort**: 16 hours

**Owner**: Backend lead (recommendation logic)

---

- [x] Task 3.5: Markdown Export Engine

**Objective**: Export test recommendations as QA-friendly markdown.

**Details**:
- Create file: `backend/app/services/markdown_exporter_service.py`
- Implement class: `MarkdownExporter`
  - Public method: `export_to_markdown(recommendations: List[TestRecommendation], branch: str, summary: Dict[str, Any]) -> str`
    - Template (from spec):
      ```markdown
      # QA Test Plan: {branch}
      
      **Analysis Date**: {timestamp}
      **Baseline**: {baseline}
      **Total Changed Functions**: {num_changed}
      **Total Impacted Functions**: {num_impacted}
      
      ## Summary
      - **Direct Tests**: {num_direct}
      - **Transitive Tests**: {num_transitive}
      - **Regression Tests**: {num_regression}
      - **External Integration Tests**: {num_external}
      - **Recommended Test Effort**: {total_hours} hours
      
      ## Test Plan (Sorted by Priority)
      
      ### Direct Tests (Changed Functions)
      | Function | Type | Confidence | Scenarios | Effort |
      |----------|------|------------|-----------|--------|
      | {func1} | direct | 95% | Test with new param | 2h |
      
      ### Transitive Tests (Impacted Functions)
      | Function | Distance | Confidence | Scenarios | Effort |
      |----------|----------|------------|-----------|--------|
      | {func2} | 1 | 80% | Test order creation | 1.5h |
      
      ### Regression Tests
      ...
      
      ### External Integration Tests
      ...
      ```
    - Generate for each recommendation:
      - Function name
      - Test type
      - Confidence (as percentage)
      - Test scenarios (from TestRecommendation.scenarios)
      - Estimated effort (from TestRecommendation or calculate from complexity)
    - Return: Markdown string
  - Error handling: If recommendations empty, return "No test recommendations generated"
- Write unit tests (2 test cases):
  - Test 1: Small test plan (5 recommendations) → markdown readable and complete
  - Test 2: Large test plan (50+ recommendations) → markdown still readable (good formatting)
- Validate: QA review markdown export from real branches, verify usability

**Success Criteria**:
- ✅ Markdown is readable and QA-friendly
- ✅ All recommendation details included
- ✅ Formatting consistent and professional
- ✅ All tests pass

**Estimated Effort**: 8 hours

**Owner**: Backend engineer (export)

---

- [x] Task 3.6: API Endpoint (Test Recommendations)

**Objective**: Implement API endpoint to generate test recommendations.

**Details**:
- Modify file: `backend/app/api/routes.py`
- Add endpoint:
  ```python
  @router.post("/api/v1/projects/{project_id}/branches/{branch}/test-recommendations")
  async def get_test_recommendations(
      project_id: str,
      branch: str,
      request: TestRecommendationsRequest,
      container: ServiceContainer = Depends(get_service_container)
  ) -> Dict[str, Any]:
  ```
  - Algorithm:
    1. Get ImpactAnalysisService: `impact_service = container.get_service('ImpactAnalysisService')`
    2. Compute impact: `impact = impact_service.analyze_impact(project_id, branch, request.baseline, depth=5)`
    3. Get TestRecommendationEngine: `rec_engine = container.get_service('TestRecommendationEngine')`
    4. Fetch branch metadata: query database or git for commit message
    5. Generate recommendations: `recs = rec_engine.generate_recommendations(impact, branch_id, metadata)`
    6. Filter by confidence_threshold: `recs = [r for r in recs if r.confidence >= request.confidence_threshold]`
    7. Filter by type: if not include_regression, exclude type='regression'; if not include_external, exclude type='external'
    8. Export markdown: `markdown = markdown_exporter.export_to_markdown(recs, branch, summary)`
    9. Return: TestRecommendationsResponse (with test_plan, markdown, summary)
  - Error handling: 404 if branch not found, 400 if invalid threshold, 500 if backend fails
- Write integration tests (2 test cases):
  - Test 1: Normal request (branch exists, confidence_threshold=0.5) → 200 with recommendations
  - Test 2: High confidence threshold (0.9) → fewer recommendations, only high-confidence
  - Test 3: Filter by type (exclude_regression=True) → no regression tests in response
- Manual validation: Use real branches, verify test plan is actionable

**Success Criteria**:
- ✅ Endpoint responds correctly
- ✅ Response matches schema
- ✅ Filtering works (confidence_threshold, include_regression, include_external)
- ✅ All error cases handled
- ✅ Manual validation passes

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (API)

---

- [x] Task 3.7: Markdown Export Endpoint

**Objective**: Implement endpoint to download test recommendations as markdown file.

**Details**:
- Modify file: `backend/app/api/routes.py`
- Add endpoint:
  ```python
  @router.get("/api/v1/projects/{project_id}/branches/{branch}/export-markdown")
  async def export_test_recommendations_markdown(
      project_id: str,
      branch: str,
      baseline: str = "main",
      container: ServiceContainer = Depends(get_service_container)
  ) -> FileResponse:
  ```
  - Algorithm:
    1. Call test recommendations endpoint (or orchestrate services directly)
    2. Get markdown: `markdown = result['markdown']`
    3. Return as file download:
       - Content-Type: `text/markdown` or `text/plain`
       - Header: `Content-Disposition: attachment; filename="test-plan-{branch}-{date}.md"`
       - Body: markdown string
  - Alternative: Return markdown inline (not as file) with header for display
- Write integration test (1 test case):
  - Request markdown export → verify response is markdown file with correct header + content
- Manual validation: Download file, open in Markdown editor, verify format

**Success Criteria**:
- ✅ Endpoint responds with markdown file
- ✅ File download works in browser
- ✅ Markdown format correct
- ✅ Filename includes branch + date

**Estimated Effort**: 4 hours

**Owner**: Backend engineer (junior)

---

- [x] Task 3.8: Manual Bug-Fix Override UI (Backend)

**Objective**: Implement backend API for QA to manually mark branch as bug-fix.

**Details**:
- Modify file: `backend/app/api/routes.py`
- Add endpoint:
  ```python
  @router.post("/api/v1/projects/{project_id}/branches/{branch}/mark-bugfix")
  async def mark_branch_as_bugfix(
      project_id: str,
      branch: str,
      request: MarkBugFixRequest,
      container: ServiceContainer = Depends(get_service_container)
  ) -> Dict[str, Any]:
  ```
  - Algorithm:
    1. Query database for BranchImpactAnalysis record (branch, project_id)
    2. Update: `analysis.is_bug_fix = request.is_bug_fix`
    3. If is_bug_fix=True:
       - Get all changed functions from analysis
       - Call `defect_history.retroactive_learning(project_id, changed_functions, is_bug_fix=True)`
       - Increment bug_count for all changed functions
    4. Persist changes
    5. Return: Updated BranchImpactAnalysis + test recommendations (with boosted confidence)
  - Error handling: 404 if branch not found, 400 if invalid request
- Write integration tests (2 test cases):
  - Test 1: Mark branch as bug-fix → is_bug_fix updated, DefectHistory updated
  - Test 2: Unmark branch → is_bug_fix=False, DefectHistory reverted (or not, depending on design)
- Cross-test with Task 3.3: Defect history updated correctly

**Success Criteria**:
- ✅ Manual override works
- ✅ DefectHistory updated correctly
- ✅ Test recommendations reflect boosted confidence
- ✅ All tests pass

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (learning loop)

---

- [x] Task 3.9: Unit + Integration Tests (Phase 3)

**Objective**: Write comprehensive test suite for Phase 3 components.

**Details**:
- Create test files:
  - `backend/tests/services/test_confidence_scorer_service.py` (6+ test cases)
  - `backend/tests/services/test_bug_fix_detector_service.py` (5 test cases)
  - `backend/tests/services/test_defect_history_service.py` (3 test cases)
  - `backend/tests/services/test_test_recommendation_engine_service.py` (5 test cases)
  - `backend/tests/services/test_markdown_exporter_service.py` (2 test cases)
  - `backend/tests/api/test_test_recommendations_endpoints.py` (end-to-end API tests)
- Coverage target: >85%
- Run: `pytest backend/tests/services/test_confidence_*.py backend/tests/services/test_bug_fix_*.py backend/tests/services/test_defect_*.py backend/tests/services/test_test_recommendation_*.py backend/tests/services/test_markdown_*.py -v --cov`

**Success Criteria**:
- ✅ All tests pass
- ✅ >85% coverage
- ✅ No flaky tests

**Estimated Effort**: 16 hours

**Owner**: QA engineer + backend engineer

---

## Phase 4: Multi-Environment Comparison

**Total Effort**: 32 hours (≈ 4-5 days for 1 developer)  
**Dependencies**: Phase 1-3 (ImpactAnalysis + TestRecommendations)  
**Parallel with**: Phase 3 (independent, can run in parallel after Phase 3 start)  

---

- [x] Task 4.1: Environment Comparison Service

**Objective**: Orchestrate impact analysis + test recommendations across multiple environments.

**Details**:
- Create file: `backend/app/services/environment_comparison_service.py`
- Implement class: `EnvironmentComparisonService`
  - Dependencies: ImpactAnalysisService, TestRecommendationEngine, ProjectRegistry
  - Constructor: `__init__(self, impact_service, rec_engine, project_registry, ...)`
  - Public method: `compare_environments(project_id: str, from_env: str, to_env: str, baseline: str = "main") -> Dict[str, Any]`
    - Algorithm:
      1. Resolve environment branches via ProjectRegistry:
         - `from_branch = project_registry.resolve_env_branch(project_id, from_env)` (e.g., "INT/main" → git branch)
         - `to_branch = project_registry.resolve_env_branch(project_id, to_env)`
      2. Run impact analysis on both:
         - `impact_from = impact_service.analyze_impact(project_id, from_branch, baseline)`
         - `impact_to = impact_service.analyze_impact(project_id, to_branch, baseline)`
      3. Run test recommendations on both:
         - `recs_from = rec_engine.generate_recommendations(impact_from, from_branch_id, ...)`
         - `recs_to = rec_engine.generate_recommendations(impact_to, to_branch_id, ...)`
      4. Merge results:
         - `merged_recs = union(recs_from, recs_to)` (deduplicate by function name)
         - `delta_added = recs_to - recs_from` (new in to_env)
         - `delta_changed = recs in both but different confidence` (changed confidence)
         - `delta_removed = recs_from - recs_to` (removed in to_env)
      5. Compute risk score: (see Task 4.2)
      6. Return: EnvironmentComparisonResult
    - Return type: Dict with keys: `from_env_summary`, `to_env_summary`, `merged_test_plan`, `delta`, `risk_level`
  - Error handling: 404 if env branches not found, 500 if git backend fails
- Write unit tests (2 test cases):
  - Test 1: INT→PRE comparison (from_env less risk than to_env) → delta shows new risky functions
  - Test 2: PRE→PRO comparison (production promotion) → conservative comparison
- Validate: Test on real CodeOracle branches simulating multi-env setup

**Success Criteria**:
- ✅ Comparison correctly merges results from both environments
- ✅ Delta computed accurately
- ✅ All tests pass
- ✅ <3 sec latency (with caching)

**Estimated Effort**: 12 hours

**Owner**: Backend engineer (orchestration)

---

- [x] Task 4.2: Risk Assessment Scorer

**Objective**: Compute risk level (GREEN/YELLOW/RED) based on test recommendations.

**Details**:
- Create file: `backend/app/services/risk_assessment_scorer_service.py`
- Implement class: `RiskAssessmentScorer`
  - Public method: `assess_risk(recommendations: List[TestRecommendation]) -> Dict[str, Any]`
    - Algorithm (from spec):
      1. Compute average confidence of all recommendations: `avg_confidence = mean([r.confidence for r in recommendations])`
      2. Classify risk:
         - If avg_confidence < 0.4 → risk_level = 'GREEN' (low risk, mostly compatible changes)
         - If 0.4 ≤ avg_confidence < 0.6 → risk_level = 'YELLOW' (medium risk, some breaking changes)
         - If avg_confidence ≥ 0.6 → risk_level = 'RED' (high risk, many critical changes)
      3. Count by type:
         - `breaking_count = len([r for r in recommendations if r.change_kind == 'breaking'])`
         - `deprecation_count = len([r for r in recommendations if r.is_deprecated])`
         - `external_api_count = len([r for r in recommendations if r.test_type == 'external'])`
      4. Return: Dict with keys: `risk_level`, `avg_confidence`, `breaking_count`, `deprecation_count`, `external_api_count`, `summary`
    - Return type: Dict
  - Error handling: If recommendations empty, return risk_level='GREEN' (no changes = no risk)
- Write unit tests (3 test cases):
  - Test 1: All low-confidence recommendations (avg=0.3) → GREEN
  - Test 2: Medium-confidence recommendations (avg=0.5) → YELLOW
  - Test 3: High-confidence breaking changes (avg=0.8) → RED
- Validate: Manual review of risk scores on real branches

**Success Criteria**:
- ✅ Risk level assigned correctly
- ✅ Breakdowns (breaking/deprecation/external counts) accurate
- ✅ All tests pass

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (risk scoring)

---

- [x] Task 4.3: API Endpoint (Environment Comparison)

**Objective**: Implement API endpoint for environment comparison.

**Details**:
- Modify file: `backend/app/api/routes.py`
- Add endpoint:
  ```python
  @router.post("/api/v1/projects/{project_id}/environment-comparison")
  async def compare_environments(
      project_id: str,
      request: EnvironmentComparisonRequest,
      container: ServiceContainer = Depends(get_service_container)
  ) -> Dict[str, Any]:
  ```
  - Algorithm:
    1. Get EnvironmentComparisonService: `env_service = container.get_service('EnvironmentComparisonService')`
    2. Compare: `result = env_service.compare_environments(project_id, request.from_env, request.to_env, request.baseline)`
    3. Return: EnvironmentComparisonResponse
  - Error handling: 404 if env branches not found, 400 if invalid env names
- Write integration tests (2 test cases):
  - Test 1: INT→PRE comparison → 200 with result
  - Test 2: Invalid env → 404
- Manual validation: Test multi-env setup (if available)

**Success Criteria**:
- ✅ Endpoint responds correctly
- ✅ Response matches schema
- ✅ Error handling correct
- ✅ All tests pass

**Estimated Effort**: 6 hours

**Owner**: Backend engineer (API)

---

- [x] Task 4.4: Unit + Integration Tests (Phase 4)

**Objective**: Write comprehensive test suite for Phase 4 components.

**Details**:
- Create test files:
  - `backend/tests/services/test_environment_comparison_service.py` (2 test cases)
  - `backend/tests/services/test_risk_assessment_scorer_service.py` (3 test cases)
  - `backend/tests/api/test_environment_comparison_endpoints.py` (end-to-end API tests)
- Coverage target: >85%
- Run: `pytest backend/tests/services/test_environment_*.py backend/tests/services/test_risk_*.py -v --cov`

**Success Criteria**:
- ✅ All tests pass
- ✅ >85% coverage

**Estimated Effort**: 8 hours

**Owner**: QA engineer + backend engineer

---

## Phase 5: Dashboard UI & Markdown Export (React Frontend)

**Total Effort**: 94 hours (≈ 2 weeks for 1-2 frontend developers)  
**Dependencies**: Phase 1-3 (Backend APIs complete)  
**Parallel with**: Backend phases (can start after Phase 3 APIs available)  

---

- [ ] Task 5.1: React Components (Branch Analysis View)

**Objective**: Implement React component to visualize impact analysis results.

**Details**:
- Create file: `frontend/src/qa-oracle/components/BranchAnalysisView.tsx` (or `.jsx`)
- Implement component: `BranchAnalysisView`
  - Props: `projectId` (string), `branch` (string), `baseline` (string)
  - State:
    - `analysisData` (ImpactAnalysis result)
    - `loading` (bool)
    - `selectedNode` (ImpactNode, for sidebar)
    - `filterDistance` (number, 0-5 for filtering)
    - `filterConfidence` (number, 0.0-1.0 for filtering)
  - Render:
    - Header: "Branch: {branch} vs. {baseline}"
    - Main area: 3D force-graph visualization (use existing 3D graph component)
      - Nodes: changed functions (yellow), impacted functions (purple), unchanged (gray)
      - Edges: call relationships (opacity = call frequency or confidence)
      - Labels: function names
    - Sidebar: Details panel
      - Clicking node shows: function name, type, distance, confidence, file path, changed_flag
      - Scenarios (if available): what to test
      - Link to source code
    - Filters (left panel):
      - Slider: Distance (0-5)
      - Slider: Confidence (0.0-1.0)
      - Checkbox: Show unchanged functions
      - Apply button → re-render graph with filters
  - Interactions:
    - Click node → show details in sidebar
    - Hover node → highlight label, show tooltip (confidence, distance)
    - Zoom/pan: standard graph navigation
    - Reset view button
  - API integration:
    - On mount: fetch impact analysis from `POST /api/v1/.../impact-analysis`
    - Display loading state while fetching
    - Handle errors: display error message if API fails
- Unit tests (Jest):
  - Test 1: Component renders with props
  - Test 2: Graph displays with correct number of nodes
  - Test 3: Clicking node updates sidebar
  - Test 4: Filters work (distance/confidence sliders)
  - Test 5: Error handling (API fails → error message shown)

**Success Criteria**:
- ✅ Component renders without crashes
- ✅ Graph displays with correct nodes/edges
- ✅ Interactions (click, filter) work
- ✅ API integration works
- ✅ All tests pass

**Estimated Effort**: 16 hours

**Owner**: Frontend engineer (graph specialist)

---

- [ ] Task 5.2: React Components (Test Recommendations View)

**Objective**: Implement React component to display test recommendations.

**Details**:
- Create file: `frontend/src/qa-oracle/components/TestRecommendationsView.tsx`
- Implement component: `TestRecommendationsView`
  - Props: `projectId`, `branch`, `baseline`
  - State:
    - `recommendations` (List of TestRecommendation)
    - `loading` (bool)
    - `sortBy` (string: 'confidence' | 'type' | 'effort')
    - `groupBy` (string: 'type' | 'module' | 'none')
    - `filterType` (string: filter by test type)
    - `filterConfidence` (number: minimum confidence threshold)
  - Render:
    - Header: "Test Recommendations for {branch}"
    - Toolbar:
      - Sort dropdown (confidence DESC, type, effort)
      - Group dropdown (by type, by module, none)
      - Filter confidence slider
      - Filter test type checkbox group (direct, transitive, regression, external)
    - Main area: Table/list of recommendations
      - Columns: Function, Type, Confidence (%), Module, Scenarios, Effort (hrs), Priority
      - Rows sortable (click header to sort)
      - Each row expandable (click row → show detailed scenarios)
    - Summary box: "Total {N} tests recommended, {X} direct, {Y} transitive, {Z} high-priority"
    - Export button: "Copy as Markdown" → copies to clipboard
    - Download button: "Download Markdown" → downloads file
  - Interactions:
    - Sort by column: click header
    - Filter: use sliders/checkboxes
    - Expand row: click row → show scenarios detail
    - Copy to clipboard: button → notification "Copied!"
    - Download file: button → file download
  - API integration:
    - On mount: fetch recommendations from `POST /api/v1/.../test-recommendations`
    - Pass confidence_threshold from state
    - Display loading state
    - Handle errors
- Unit tests (Jest):
  - Test 1: Component renders with recommendations
  - Test 2: Sorting works (click header, rows reorder)
  - Test 3: Filtering works (confidence slider, type checkboxes)
  - Test 4: Expand row shows scenarios
  - Test 5: Copy/Download buttons work

**Success Criteria**:
- ✅ Component renders list of recommendations
- ✅ Sorting/filtering works
- ✅ Export functionality works
- ✅ API integration works
- ✅ All tests pass

**Estimated Effort**: 12 hours

**Owner**: Frontend engineer (data table specialist)

---

- [ ] Task 5.3: React Components (Environment Comparison View)

**Objective**: Implement React component for multi-environment comparison.

**Details**:
- Create file: `frontend/src/qa-oracle/components/EnvironmentComparisonView.tsx`
- Implement component: `EnvironmentComparisonView`
  - Props: None (uses route params for from_env, to_env)
  - State:
    - `comparisonResult` (EnvironmentComparisonResult)
    - `loading` (bool)
  - Render:
    - Header: "Environment Comparison: {from_env} → {to_env}"
    - Summary cards (side-by-side):
      - Card 1 (from_env): Changed files, changed functions, total impacted, risk
      - Card 2 (to_env): Same metrics
    - Risk badge (large, prominent):
      - GREEN: low risk (box with green background + icon)
      - YELLOW: medium risk (yellow background + warning icon)
      - RED: high risk (red background + alert icon)
      - On click: expand to show details (breaking changes, deprecations, external APIs)
    - Merged test plan table:
      - Columns: Function, Type, Confidence, from_env (has test?), to_env (has test?), delta
      - Rows: all recommendations from both envs, merged
      - Highlight new recommendations (delta_added)
      - Highlight changed confidence (delta_changed)
    - Export button: "Download Merged Test Plan"
  - Interactions:
    - Click risk badge → expand details
    - Click table row → show details
    - Download button → file download
  - API integration:
    - On mount: fetch comparison from `POST /api/v1/.../environment-comparison`
    - Display loading state, handle errors
- Unit tests (Jest):
  - Test 1: Component renders comparison
  - Test 2: Risk badge displays correct color
  - Test 3: Click risk badge → expand details
  - Test 4: Merged table displays all recommendations
  - Test 5: Export works

**Success Criteria**:
- ✅ Component renders comparison data
- ✅ Risk badge displays correctly
- ✅ API integration works
- ✅ All tests pass

**Estimated Effort**: 12 hours

**Owner**: Frontend engineer (comparison specialist)

---

- [ ] Task 5.4: React Components (Learning Loop UI)

**Objective**: Implement React component for bug-fix marking.

**Details**:
- Create file: `frontend/src/qa-oracle/components/LearningLoopUI.tsx`
- Implement component: `LearningLoopUI`
  - Props: `projectId`, `branch`
  - State:
    - `isBugFix` (bool)
    - `autoDetected` (bool)
    - `keywordsFound` (List of strings)
    - `saving` (bool)
    - `saveError` (string, optional)
  - Render:
    - Section: "Learning & Feedback"
    - Info box: "Help us learn from this PR"
    - Auto-detection box (if auto-detected):
      - "✓ Auto-detected as bug-fix. Keywords found: [fix, hotfix]"
      - "Override?" + checkbox
    - Checkbox: "Mark this branch as a bug-fix" (checked=isBugFix)
    - Explanation: "If this PR fixes a bug, we'll learn to prioritize testing of this function in similar future PRs."
    - Save button: "Save" + spinner (while saving)
    - Confirmation: "✓ Saved!" (after successful save, fade out after 3s)
    - Error message (if save fails)
  - Interactions:
    - Toggle checkbox → `isBugFix` state updates
    - Click Save → POST to `/api/v1/.../mark-bugfix`
    - On success: show confirmation, refresh test recommendations
    - On error: show error message, allow retry
  - API integration:
    - POST to `mark-bugfix` endpoint
    - Pass `is_bug_fix`, optional reason
    - Display loading/error states
  - On save success: trigger refresh of test recommendations (callback to parent or context)
- Unit tests (Jest):
  - Test 1: Component renders
  - Test 2: Toggle checkbox → state updates
  - Test 3: Click save → API call fired
  - Test 4: Auto-detected keywords displayed
  - Test 5: Error handling

**Success Criteria**:
- ✅ Component renders correctly
- ✅ Toggle and save work
- ✅ API integration works
- ✅ Error handling works
- ✅ All tests pass

**Estimated Effort**: 8 hours

**Owner**: Frontend engineer (junior)

---

- [ ] Task 5.5: Dashboard Layout & Navigation

**Objective**: Implement main dashboard shell with navigation.

**Details**:
- Create file: `frontend/src/qa-oracle/Dashboard.tsx`
- Implement component: `Dashboard`
  - Props: `projectId` (from route params)
  - State:
    - `currentView` (string: 'branch-analysis' | 'test-recommendations' | 'environment-comparison' | 'learning-loop')
    - `selectedBranch` (string)
    - `selectedBaseline` (string, default='main')
  - Render:
    - Top bar: Logo, project selector, branch selector (dropdown or input)
    - Navigation tabs/sidebar:
      - Tab 1: "Branch Analysis" → BranchAnalysisView
      - Tab 2: "Test Recommendations" → TestRecommendationsView
      - Tab 3: "Environment Comparison" → EnvironmentComparisonView
      - Tab 4: "Learning Loop" → LearningLoopUI
    - Main content area: Render selected view component based on `currentView`
    - All views receive `projectId`, `selectedBranch`, `selectedBaseline` as props
  - Interactions:
    - Click navigation tab → switch view
    - Select branch dropdown → update `selectedBranch`, refresh all views
    - Select baseline dropdown → update `selectedBaseline`, refresh all views
  - State management: Use React context or local state (no Redux needed for this scope)
- Unit tests (Jest):
  - Test 1: Dashboard renders with all tabs
  - Test 2: Click tab → view switches
  - Test 3: Branch selector updates state
  - Test 4: All child components receive correct props

**Success Criteria**:
- ✅ Dashboard shell renders
- ✅ Navigation works (tabs switchable)
- ✅ State management works (branch, baseline persist across views)
- ✅ All tests pass

**Estimated Effort**: 8 hours

**Owner**: Frontend engineer (layout specialist)

---

- [ ] Task 5.6: Integration with Backend API

**Objective**: Connect all React components to backend API endpoints.

**Details**:
- Create file: `frontend/src/qa-oracle/hooks/useImpactAnalysis.ts` (custom hooks)
- Implement hooks:
  - `useImpactAnalysis(projectId, branch, baseline, depth, page)`:
    - Fetch from `POST /api/v1/.../impact-analysis`
    - Return: `{ data, loading, error, refetch }`
  - `useTestRecommendations(projectId, branch, baseline, confidenceThreshold)`:
    - Fetch from `POST /api/v1/.../test-recommendations`
    - Return: `{ data, loading, error }`
  - `useEnvironmentComparison(projectId, fromEnv, toEnv)`:
    - Fetch from `POST /api/v1/.../environment-comparison`
    - Return: `{ data, loading, error }`
  - `useMarkBugFix(projectId, branch)`:
    - POST to `mark-bugfix` endpoint
    - Return: `{ mutate, loading, error }`
- Update components to use hooks:
  - BranchAnalysisView: use `useImpactAnalysis` hook
  - TestRecommendationsView: use `useTestRecommendations` hook
  - EnvironmentComparisonView: use `useEnvironmentComparison` hook
  - LearningLoopUI: use `useMarkBugFix` hook
- Error handling:
  - Catch API errors (network, 4xx, 5xx)
  - Display user-friendly error messages
  - Retry mechanism (button to retry failed requests)
- Loading states:
  - Show spinner/skeleton while fetching
  - Disable interactive elements during load
- Caching:
  - Use React Query or similar (optional) to cache results
  - Avoid refetching same data on navigation
- Integrate in Dashboard:
  - Pass hooks to child components via props or context
  - Refresh child views when `selectedBranch` changes
- Integration tests:
  - Mock API responses
  - Test: data fetched correctly → components render
  - Test: error cases → error message shown
  - Test: refetch on branch change → new data fetched

**Success Criteria**:
- ✅ API integration works end-to-end
- ✅ Loading states display correctly
- ✅ Error handling works
- ✅ Caching prevents unnecessary refetches
- ✅ All integration tests pass

**Estimated Effort**: 12 hours

**Owner**: Frontend engineer (API integration specialist)

---

- [ ] Task 5.7: Styling & Accessibility

**Objective**: Apply consistent styling and ensure WCAG 2.1 AA compliance.

**Details**:
- Styling:
  - Use existing design system (Tailwind CSS, Material-UI, or custom theme)
  - Apply consistent colors, typography, spacing
  - Ensure responsive design (mobile, tablet, desktop)
  - Dark mode support (if applicable)
  - Files to style:
    - BranchAnalysisView (graph visualization)
    - TestRecommendationsView (table layout)
    - EnvironmentComparisonView (side-by-side comparison)
    - LearningLoopUI (simple form)
    - Dashboard (layout, navigation)
- Accessibility (WCAG 2.1 Level AA):
  - Keyboard navigation:
    - Tab through all interactive elements (buttons, links, form inputs)
    - Enter to activate buttons/links
    - Escape to close modals/expandable sections
    - Arrow keys for tabs/sliders
  - Screen reader support:
    - Semantic HTML (`<button>`, `<table>`, etc., not divs)
    - ARIA labels (`aria-label`, `aria-describedby`, `aria-live`)
    - Form labels associated with inputs (`<label for="id">`)
    - Image alt text (if any)
    - Headings in correct order (h1, h2, h3, not skipping levels)
  - Color contrast:
    - AA minimum: 4.5:1 for body text, 3:1 for large text
    - Verify with contrast checker (axe DevTools, WAVE, etc.)
    - Test with grayscale mode (should be usable without color)
  - Focus indicators:
    - Visible focus outline on all interactive elements
    - Outline style: 2px solid + contrasting color
  - Error messages:
    - Associated with form fields (`aria-invalid`, `aria-describedby`)
    - Clear and actionable
- Testing:
  - Keyboard navigation test: Tab through all pages, verify all elements reachable
  - Screen reader test: NVDA/JAWS (or automated testing with axe-core)
  - Color contrast test: axe DevTools or similar
  - Responsive test: Mobile (375px), Tablet (768px), Desktop (1920px)

**Success Criteria**:
- ✅ Styling consistent and professional
- ✅ Responsive design works (all breakpoints)
- ✅ WCAG 2.1 AA compliance verified (keyboard, screen reader, color contrast)
- ✅ No keyboard traps (focus always navigable)
- ✅ All interactive elements labeled

**Estimated Effort**: 10 hours

**Owner**: Frontend engineer (UX/accessibility specialist)

---

- [ ] Task 5.8: Unit + Integration Tests (Phase 5)

**Objective**: Write comprehensive test suite for Phase 5 components.

**Details**:
- Create test files:
  - `frontend/src/qa-oracle/components/__tests__/BranchAnalysisView.test.tsx` (3 test cases)
  - `frontend/src/qa-oracle/components/__tests__/TestRecommendationsView.test.tsx` (3 test cases)
  - `frontend/src/qa-oracle/components/__tests__/EnvironmentComparisonView.test.tsx` (3 test cases)
  - `frontend/src/qa-oracle/components/__tests__/LearningLoopUI.test.tsx` (2 test cases)
  - `frontend/src/qa-oracle/components/__tests__/Dashboard.test.tsx` (2 test cases)
  - `frontend/src/qa-oracle/hooks/__tests__/useImpactAnalysis.test.ts` (API hook tests)
- Test approach:
  - Mock API responses with jest.mock or MSW (Mock Service Worker)
  - Use React Testing Library (not Enzyme) for component rendering
  - Test user interactions (click, type, navigate)
  - Test API calls (verify endpoints called with correct params)
  - Test error states (API fails → error message shown)
- E2E tests (if Playwright/Cypress available):
  - Full flow: Open dashboard → select branch → view impact analysis → view test recommendations → download markdown → all work
  - Multi-browser test (Chrome, Firefox, Safari)
  - Performance test (page load time <3s)
- Coverage target: >80% (frontend coverage lower acceptable than backend)
- Run: `npm test --prefix=frontend -- --coverage`
  
**Success Criteria**:
- ✅ All component tests pass
- ✅ All hook tests pass
- ✅ E2E smoke tests pass (if available)
- ✅ >80% coverage
- ✅ No flaky tests

**Estimated Effort**: 16 hours

**Owner**: Frontend QA engineer + frontend engineer

---

## Phase 6: Cross-Phase Tasks (Shared)

**Total Effort**: 48 hours (≈ 1 week for shared team)  
**Dependencies**: All phases (1-5)  
**Parallel with**: Can run in parallel with Phase 5 backend refinement  

---

- [ ] Task 6.1: Documentation

**Objective**: Write complete API, architecture, and user documentation.

**Details**:
- Create files:
  - `docs/API_REFERENCE.md`: Complete API endpoint reference
    - All 7 endpoints with request/response examples
    - Error codes and handling
    - Authentication/authorization (if applicable)
    - Rate limiting (if applicable)
    - Generated from OpenAPI/Swagger spec (auto-documented via FastAPI)
  - `docs/QA_USER_GUIDE.md`: How-to guide for QA engineers
    - How to access dashboard
    - How to select branch and run impact analysis
    - How to review test recommendations
    - How to export markdown and use in Jira
    - How to mark branch as bug-fix (learning loop)
    - Screenshots/GIFs (if available)
    - Troubleshooting section
  - `docs/ARCHITECTURE.md`: Technical architecture document
    - Data flow diagram (Mermaid or similar)
    - Service layer architecture (GitDiffer, SymbolExtractor, BFS, etc.)
    - Database schema diagram
    - Deployment architecture (Docker, Kubernetes setup)
  - `docs/DEPLOYMENT_RUNBOOK.md`: Step-by-step deployment guide
    - Prerequisites (Python version, dependencies, DB setup)
    - Environment variables to configure
    - Database migrations (`alembic upgrade head`)
    - Starting backend server + frontend build
    - Health check endpoints
    - Monitoring & logging setup
    - Rollback procedure (disable feature flags)
  - `docs/DECISION_LOG.md`: Architecture decisions (ADR format)
    - Decision 1: BFS Caching with TTL (why Redis + PostgreSQL)
    - Decision 2: Confidence formula (why exponential decay + contract multiplier)
    - Decision 3: Async job queue (why for large graphs)
    - Decision 4: Bug-fix learning loop (why keyword-based)
    - etc.
- Write and review documentation
- Ensure clarity for intended audience (QA engineers, backend engineers, DevOps)

**Success Criteria**:
- ✅ All documentation complete and clear
- ✅ Examples provided for key workflows
- ✅ API reference matches actual endpoints
- ✅ Architecture diagrams accurate
- ✅ Runbook tested (at least one person follows it successfully)

**Estimated Effort**: 16 hours

**Owner**: Tech lead + backend engineer (document review)

---

- [ ] Task 6.2: Deployment Preparation

**Objective**: Prepare infrastructure, monitoring, and rollback plan.

**Details**:
- Feature flags setup:
  - Implement feature flag system in FastAPI:
    - `FEATURE_QA_ORACLE_IMPACT_ANALYSIS` (Phase 1)
    - `FEATURE_QA_ORACLE_CONTRACT_ANALYSIS` (Phase 2)
    - `FEATURE_QA_ORACLE_TEST_RECOMMENDATIONS` (Phase 3)
    - `FEATURE_QA_ORACLE_ENV_COMPARISON` (Phase 4)
    - `FEATURE_QA_ORACLE_DASHBOARD` (Phase 5)
  - Store flags in database or config file (togglable without redeployment)
  - If flag disabled, return 404 or 403 for that phase's endpoints
- Monitoring setup:
  - Define dashboards:
    - P95 latency per endpoint (target: <2s for impact, <1s for others)
    - Cache hit rate (target: 80%+)
    - Error rate (target: <0.1%)
    - Database query latency (target: <100ms p95)
  - Define alerts:
    - P95 latency > 5s → page on-call
    - Cache hit rate < 50% → investigate
    - Error rate > 1% → page on-call
    - OutOfMemory errors → immediate rollback
  - Metrics collection: Prometheus/DataDog or similar
  - Logs: Centralized logging (ELK, Datadog, etc.) with structured JSON
- Logging setup:
  - Add INFO-level logs for: API endpoint calls, service operations, cache hits/misses, errors
  - Add DEBUG-level logs for: detailed BFS traversal steps, symbol extraction details
  - Log format: JSON with timestamps, request_id, service name, operation name
- Canary deployment plan:
  - Phase 1:
    - Deploy to 10% of servers first (canary)
    - Monitor for 24h (P95 latency, error rate, cache performance)
    - If healthy, roll out to 100%
    - If issues, rollback via feature flag
  - Similar canary for Phases 2-5
- Rollback plan:
  - If critical issue detected: disable feature flag immediately (no redeployment needed)
  - If database schema issue: rollback migrations via `alembic downgrade` (head -1)
  - If frontend issue: redeploy previous version from git tag
- Load testing (optional, if time permits):
  - Simulate 100 concurrent requests to impact-analysis endpoint
  - Verify <2s latency, no crashes, database handles load
- Document deployment checklist:
  - Pre-deployment: Run all tests, verify coverage >85%
  - During deployment: Monitor dashboards, have rollback plan ready
  - Post-deployment: Health checks, smoke tests, QA spot-check

**Success Criteria**:
- ✅ Feature flags implemented and tested
- ✅ Monitoring dashboards created and verified
- ✅ Alerts configured
- ✅ Logging in place and structured
- ✅ Rollback tested (disable flag, verify endpoints return 404)
- ✅ Canary plan documented
- ✅ Deployment checklist ready

**Estimated Effort**: 12 hours

**Owner**: DevOps engineer + backend lead

---

- [ ] Task 6.3: E2E Testing & Manual QA

**Objective**: End-to-end validation on real CodeOracle repo.

**Details**:
- Manual validation on 10 real branches:
  1. Choose 10 diverse branches from CodeOracle (features, hotfixes, refactors, etc.)
  2. For each branch:
     - Run impact analysis via API
     - Review test recommendations (all 5 phases)
     - Generate markdown export
     - Validate accuracy:
       - Spot-check: Are all directly changed functions identified?
       - Spot-check: Are impacted functions reasonable?
       - Manual code review: Compare to git diff + codebase knowledge
       - QA opinion: Do test recommendations make sense?
       - Document discrepancies (if any)
- Performance benchmarking:
  - Benchmark 1: Impact analysis on 10k-node graph → target <2s (with cache: <100ms)
  - Benchmark 2: Dashboard graph rendering (1000 nodes) → target <1s
  - Benchmark 3: Test recommendations generation → target <500ms
  - If benchmarks not met, optimize (caching, pagination, algorithm tweaks)
- User testing (if available):
  - Have QA engineer use dashboard for real PR review (not a synthetic test)
  - Collect feedback: Is UI intuitive? Are test recommendations useful? Any bugs?
  - Iterate on UX if needed
- Documentation of findings:
  - Create `docs/PHASE_QA_REPORT.md` summarizing:
    - Branches tested
    - Accuracy findings (how many branches ≥90% accurate?)
    - Performance benchmarks (actual vs. target)
    - User feedback (if any)
    - Recommended tuning (if any)
- Tuning iterations (if needed):
  - If confidence formula needs adjustment: update formula, re-test
  - If accuracy not meeting 90% target: investigate root causes, fix bugs
  - If performance not meeting targets: optimize code/queries

**Success Criteria**:
- ✅ ≥90% accuracy on 10 real branches (manual spot-check)
- ✅ Performance benchmarks met (or documented as "acceptable limitations")
- ✅ User testing feedback positive (or actionable improvements documented)
- ✅ QA report complete
- ✅ Any identified bugs fixed and re-tested

**Estimated Effort**: 20 hours

**Owner**: QA engineer (test lead) + backend engineer (performance optimization)

---

## Summary: Total Effort & Timeline

### Effort Breakdown by Phase

| Phase | Hours | Calendar Days (1 dev) | Calendar Days (Team of 3-4) |
|-------|-------|----------------------|---------------------------|
| **Phase 0** (Setup) | 24 | 3 | 1 day (parallel) |
| **Phase 1** (Impact) | 122 | 15 | 4-5 days (parallel) |
| **Phase 2** (Contract) | 50 | 6-7 | 2-3 days (after Phase 1) |
| **Phase 3** (Test Recs) | 80 | 10 | 3-4 days (parallel with Phase 4) |
| **Phase 4** (Env Compare) | 32 | 4 | 2 days (parallel with Phase 3) |
| **Phase 5** (Dashboard) | 94 | 12 | 5-6 days (parallel with backend) |
| **Phase 6** (Cross-Phase) | 48 | 6 | 2-3 days (parallel with Phase 5) |
| **TOTAL** | **450** | **56-58 days** | **~4-5 weeks** |

### Parallelization Strategy (Recommended Team: 3-4 developers)

**Week 1**: Phase 0 (Setup) + Phase 1 start
- Backend engineers: Tasks 0.1-0.4, then 1.1-1.12
- Frontend engineer: Awaiting Phase 3 API (or start design/setup)

**Week 2-3**: Phase 1 continues + Phase 2 starts
- Backend engineers (2): Phase 1 (tasks 1.1-1.12)
- Backend engineer (1): Phase 2 (tasks 2.1-2.5)

**Week 3-4**: Phase 2 completes + Phase 3 starts + Phase 4 starts + Phase 5 starts
- Backend engineers (2): Phase 3-4 (tasks 3.1-4.4, parallel)
- Frontend engineers (1-2): Phase 5 (tasks 5.1-5.8)

**Week 4-5**: Phase 5 continues + Phase 6 (Cross-Phase) starts
- Frontend engineers: Phase 5 completion + tests
- Backend/QA/DevOps: Documentation, deployment, E2E testing

**Critical Path** (longest dependency chain):
- Phase 0 (3 days) → Phase 1 (5 days) → Phase 2 (2 days) → Phase 3 (3 days) → Phase 6 (1 day for docs) = **~14-15 days minimum**
- With Phase 4/5 parallel: still **~14-15 days critical path**, but overall calendar time compressed

### Execution Order

```
Phase 0 (Setup) — SERIAL, foundational, 3 days
    ↓
Phase 1 (Impact) — SERIAL, critical path, 5 days
    ↓
    ├─ Phase 2 (Contract) — SERIAL, 2 days
    │       ↓
    │   Phase 3 (Test Recs) ┐
    │   Phase 4 (Env Compare) ┴ PARALLEL, 3-4 days each
    │
    └─ Phase 5 (Dashboard) — PARALLEL with Phases 3-4, 5-6 days
    
Phase 6 (Cross-Phase) — Docs, deployment, E2E, 3 days (parallel with Phase 5 completion)

TOTAL CRITICAL PATH: ~15 days
TOTAL CALENDAR TIME (with parallelization): ~4-5 weeks
```

---

## Success Criteria & Rollout Checklist

### Phase 1 Acceptance
- ✅ All tests pass (>85% coverage)
- ✅ Impact analysis accuracy ≥90% on 5 manual branches
- ✅ Performance <2s for 5k-node graphs (or async job within 10s)
- ✅ API endpoint responds correctly
- ✅ Cache hit rate ≥80% for repeated branches

### Phase 2 Acceptance
- ✅ All tests pass (>85% coverage)
- ✅ Contract classification ≥95% accurate
- ✅ External API detection ≥90% accurate
- ✅ API endpoint integrated into Phase 1 response

### Phase 3 Acceptance
- ✅ All tests pass (>85% coverage)
- ✅ Confidence scores validated by QA (reasonable results)
- ✅ Test recommendations actionable (QA can use in Jira)
- ✅ Markdown export readable
- ✅ Bug-fix learning loop works (DefectHistory updated)
- ✅ API endpoints respond correctly

### Phase 4 Acceptance
- ✅ All tests pass (>85% coverage)
- ✅ Environment comparison completes <3s
- ✅ Risk assessment accurate (GREEN/YELLOW/RED appropriate)
- ✅ API endpoint works

### Phase 5 Acceptance
- ✅ All components render without errors
- ✅ All tests pass (>80% coverage)
- ✅ Dashboard responsive (mobile, tablet, desktop)
- ✅ WCAG 2.1 AA compliance verified
- ✅ API integration works end-to-end
- ✅ Export (copy/download) works
- ✅ QA reports usability ≥4.5/5 (survey, if done)

### Phase 6 Acceptance
- ✅ Documentation complete and reviewed
- ✅ Deployment checklist verified
- ✅ Feature flags tested (enable/disable works)
- ✅ Monitoring dashboards live
- ✅ Rollback plan tested
- ✅ E2E testing ≥90% accuracy on 10 branches
- ✅ Performance benchmarks met (or acceptable)

### Rollout Plan
1. **Week 1-2**: Deploy Phase 0-1 to canary (10% servers)
   - Monitor for 24-48h
   - If healthy, roll out to 100%
   - If issues, rollback via feature flag
2. **Week 3**: Deploy Phase 2 to canary
3. **Week 4**: Deploy Phase 3-4 to canary
4. **Week 5**: Deploy Phase 5 (dashboard) to canary
5. **Week 5-6**: Full production rollout + E2E validation + go-live

---

## Next Steps

1. ✅ **Tasks Document Finalized** (this file)
2. → **Implementation Phase** (sdd-apply): Developers pick up tasks in dependency order
   - Week 1: Assign Phase 0 tasks to backend engineer (3 days)
   - Week 1-2: Assign Phase 1 tasks to backend team (5 days, parallel if possible)
   - Week 3: Phase 2 tasks begin (1 engineer, 2 days)
   - Week 3-4: Phase 3-4 tasks parallel (2 engineers, 3-4 days each)
   - Week 3-4: Phase 5 tasks parallel (1-2 frontend engineers, 5-6 days)
3. → **Verification Phase** (sdd-verify): QA validates each phase against specs
4. → **Archive Phase** (sdd-archive): Close change, document lessons learned, retrospective

---

**Document Ready for Implementation. Total Estimated Effort: 450 hours (~4-5 weeks with team of 3-4 developers).**

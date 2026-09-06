# Apply Progress: qa-oracle-code-impact-analysis

## Work Units Completed

- **Unit 1-3** (see git history / prior progress): Phase 0 (Tasks 0.1-0.4), Phase 1 base utilities (Task 1.4 Confidence Calculator, Task 1.1 Git Differ Service).
- **Unit 4**: Phase 1 — Symbol Extractor Service (Task 1.2) + Symbol Change Detector (Task 1.3).
- **Unit 5**: post-review fixes (timestamp defaults, `removed`/`deleted` vocab, doc sync) + Phase 1 — BFS Traversal Engine (Task 1.5) + new follow-up Task 1.5a (call-site extraction, not started).
- **Unit 6**: Phase 1 — Pagination Engine (Task 1.6).
- **Unit 7**: Phase 1 — Cache Manager (Task 1.7) + `branch_impact_analyses.payload` column + `from_dict` fix.
- **Unit 8**: Phase 1 — Call-Site Extraction & `calls` edges (Task 1.5a); unblocks the BFS integration criterion on real snapshots.
- **Unit 9**: Phase 1 — Async Job Queue (Task 1.8) + shared `ImpactAnalysis` (de)serialization moved to the BFS module.
- **Unit 10**: Phase 1 — ImpactAnalysisService orchestrator (Task 1.9) + real Phase 1 services wired into `ServiceContainer` + `GitDifferService.read_blob`.
- **Unit 11**: Phase 1 — API endpoints (Task 1.10), Phase 1 test-suite consolidation (Task 1.11), QA report scaffold (Task 1.12 stays pending manual). **Phase 1 backend complete.**
- **Unit 12**: **Phase 2 complete** — ContractChangeClassifier (2.1), DeprecationDetector (2.2), ExternalAPIChangeDetector (2.3), Phase 2 wired into `ImpactAnalysisService` response + container (2.4), Phase 2 tests (2.5).
- **Unit 13**: **Phase 3 complete** — ConfidenceScorer (3.1), BugFixDetector (3.2), DefectHistoryService (3.3), TestRecommendationEngine (3.4), MarkdownExporter (3.5), 3 API endpoints (3.6/3.7/3.8), Phase 3 tests (3.9). Real Phase 3 services wired into `ServiceContainer`.
- **Unit 14**: **Phase 4 complete** — RiskAssessmentScorer (4.2), EnvironmentComparisonService (4.1), `POST /environment-comparison` (4.3), Phase 4 tests (4.4). All real services now wired; `qa_oracle_services.py` stub module no longer imported anywhere.
- **Unit 15**: **Phase 5 complete** — React dashboard (`frontend/src/qa-oracle/`): 4 view components (5.1–5.4), Dashboard shell + tab nav (5.5), API client + hooks (5.6), styles + a11y (5.7), Vitest suite (5.8, 16 tests). Frontend `npm run build` + `npm test` + `npm audit` all green.
- **Unit 16 (this batch)**: **Phase 6 — docs (6.1) + deploy prep (6.2)**. Feature flags (`FEATURE_QA_ORACLE_*`) + `require_feature` route dependency (404 when off); 5 docs (`API_REFERENCE`, `QA_USER_GUIDE`, `QA_ORACLE_ARCHITECTURE` w/ Mermaid, `DEPLOYMENT_RUNBOOK`, `DECISION_LOG`) + `PHASE_QA_REPORT` scaffold for 6.3. 4 feature-flag tests. **6.3 (manual E2E on 10 branches) stays pending — automated portion done.**

## Mode

Standard (strict_tdd: false)

## Work Unit Evidence (Unit 4)

| Evidence | Value |
|---|---|
| Focused test command | `python -m pytest tests/test_symbol_extractor_service.py tests/test_symbol_change_detector_service.py -v` |
| Focused test result | **31 passed** in ~0.27s (23 extractor + 8 change-detector), plus container wiring verified via `test_service_container.py` (38 passed combined) |
| Runtime harness command/scenario | `python runtime_harness.py` — extracted real symbols from `backend/app/services/confidence_calculator_service.py`; fed old/new Python snippets through extractor into `SymbolChangeDetector` |
| Runtime harness result | Real file yielded 4 symbols (3 module assignments + `ConfidenceCalculator` class). Change detector correctly flagged `calculate_confidence` as `modified` when a `precision: int = 4` param was added (`python:calculate_confidence(distance: int) -> float` → `python:calculate_confidence(distance: int, precision: int = 4) -> float`) |
| Full suite | `python -m pytest -q` → **140 passed**, 23 warnings in ~160s (was 109 before this batch; +31 new tests) |
| Rollback boundary | Revert `backend/app/services/symbol_extractor_service.py`, `backend/app/services/symbol_change_detector_service.py`, `backend/tests/test_symbol_extractor_service.py`, `backend/tests/test_symbol_change_detector_service.py`, the `SymbolChangeDetector` additions in `backend/app/services/qa_oracle_services.py` + `backend/app/services/service_container.py`, and the `EXPECTED_SERVICES`/phase-1/get-service assertions added to `backend/tests/test_service_container.py`. No BFS, pagination, cache, async, or orchestrator logic was implemented. |

## Completed Tasks

- [x] Task 0.1: Database Migrations & Schema
- [x] Task 0.2: SQLAlchemy ORM Model Definitions
- [x] Task 0.3: Pydantic Request/Response Schemas
- [x] Task 0.4: Dependency Injection & Service Registry
- [x] Task 1.4: Confidence Calculator
- [x] Task 1.1: Git Differ Service
- [x] Task 1.2: Symbol Extractor Service
- [x] Task 1.3: Symbol Change Detector

## Task 1.4 Implementation Notes

- `ConfidenceCalculator.calculate_confidence(distance: int) -> float` created in `backend/app/services/confidence_calculator_service.py`.
- Formula: `0.85 ** distance`, capped to [0.0, 1.0], rounded to 4 decimals.
- `distance == 0 → 1.0`, `distance == 1 → 0.85`, `distance == 2 → 0.7225`, `distance == 5 → round(0.85**5, 4)`.
- `distance < 0` → `ValueError("distance must be non-negative")`.
- `distance > 10` → returns `0.0`.
- `distance` must be an int; a non-int (e.g. float) raises `TypeError`.
- Tests: 10 unit tests in `backend/tests/test_confidence_calculator.py`.

## Task 1.1 Implementation Notes

- `GitDifferService` created in `backend/app/services/git_differ_service.py`, consuming a `ProjectRegistry` via constructor injection.
- `compute_aggregated_diff(project_id, branch, baseline='main', *, repo_path=None) -> list[ChangedFile]`.
- Resolves refs, computes merge-base, `base.diff(branch_commit, create_patch=True)` for file classification + content hunks.
- Emits `ChangedFile(filename, change_type, old_sha, new_sha, diff_stat)` namedtuples; `change_type` is a `ChangeType` namedtuple (`A/M/D/R`).
- `create_patch=True` required for `diff_stat` (GitPython returns empty patch text otherwise — gotcha).
- Catches both `git.exc.GitCommandError` and `gitdb.exc.BadName` (GitPython raises `BadName` for missing ref on Windows).
- Tests: 10 unit tests using throwaway git repos in `backend/tests/test_git_differ_service.py`.

## Task 1.2 Implementation Notes

- `SymbolExtractorService` created in `backend/app/services/symbol_extractor_service.py`.
- `Symbol = namedtuple('Symbol', ['name', 'type', 'signature', 'line_range', 'docstring'])`.
- `extract_symbols(file_content, language=None, *, filename='') -> list[Symbol]`.
- Language resolved from explicit param → extension (`detect_language`) → regex fallback for unsupported languages.
- Binary detection via NUL byte heuristic (returns empty list).
- Malformed syntax handled gracefully (parser caught, falls back to regex; never crashes).
- Signature format matches spec: `{language}:{name}({params})` with ` -> {return_type}` when present.
- Per-language extraction:
  - **Python**: `function_definition`, `class_definition`, `decorated_definition`, module-level `assignment`; signature includes typed params + return type; docstring extracted.
  - **JavaScript/TypeScript**: `function_declaration`, `class_declaration`, `arrow_function` (via variable declarator), `export_statement` (unwrapped), `interface_declaration`, `type_alias_declaration`; typed params + return type via `type_annotation`.
  - **Java**: `class_declaration`, `interface_declaration`, `method_declaration`; signature with access modifier + return type + params.
  - **Fallback**: generic regex for unsupported languages (`def|function|class|public` patterns).
- Constructor takes an optional parser for reuse; stateless standalone otherwise.
- Tests: 23 unit tests in `backend/tests/test_symbol_extractor_service.py` across detection, Py/JS/TS/Java, and robustness.

## Task 1.3 Implementation Notes

- `SymbolChangeDetector` created in `backend/app/services/symbol_change_detector_service.py`.
- `SymbolChange = namedtuple('SymbolChange', ['name', 'type', 'old_signature', 'new_signature', 'signature_changed'])`.
- `detect_changes(old_symbols, new_symbols) -> list[SymbolChange]`.
- Algorithm: symbol keyed by `(name, type)`; old-only → `removed`; new-only → `added`; both-but-different-signature → `modified`.
- Signature comparison is string equality on canonical format; implementation-only changes (`old_signature == new_signature`) NOT flagged.
- `signature_changed=True` for added/removed, and for modified set to `old != new`.
- Deterministic: sorted by symbol name.
- Tests: 8 unit tests in `backend/tests/test_symbol_change_detector_service.py` (4 required + integration cross-tests with T1.2 + determinism).

## DI Wiring (Unit 4)

- `SymbolChangeDetector` registered in `backend/app/services/qa_oracle_services.py` (stub) and `backend/app/services/service_container.py` (`register_phase_1_services`), wired with the shared `SymbolExtractorService` singleton.
- `backend/tests/test_service_container.py` updated: `EXPECTED_SERVICES`, phase-1 subset, and `get_service` assertions now include `SymbolChangeDetector`.

## TDD Cycle Evidence

Not applicable — strict_tdd is false for this project.

## Deviations from Design

- **Task 1.2 constructor**: The task stated `__init__(analysis_service: AnalysisService)`. I instead accept an optional reusable parser object (default `None`) and rely on `tree_sitter_languages` directly, which is exactly the infrastructure `AnalysisService`/`TreeSitterParser` uses. This keeps `SymbolExtractorService` stateless and DI-friendly (matches the existing no-arg stub in `qa_oracle_services.py`), avoids pulling the whole heavy `AnalysisService` session dependency, and still honors the design intent of reusing existing tree-sitter parsers.
- **Signature canonical form**: The spec's example `javascript:createOrder(...): Promise<Order>` uses `:` before the return type for JS/TS but ` -> ` for Python. I preserved this language-appropriate convention: Python uses ` -> ReturnType`, JS/TS uses `: ReturnType`, Java uses `access RetType name(params)`. Signature comparison (Task 1.3) is per-language string equality, so consistency within a language is what matters, which holds.
- **Java extraction**: `throws` clause is parsed but not currently appended to the signature (the Java tests only check class/method/interface presence). Flagging as a noted gap; Phase 2 exception analysis can add it without changing the interface.
- **Task 0.1 — no Alembic**: The task text specifies Alembic migrations (`alembic/versions/001_*.py`, `alembic upgrade head` / `downgrade` in the success criteria). This project has never used Alembic; schema is created with `Base.metadata.create_all()` plus incremental `_migrate_*` helpers in `app/core/database.py`. Task 0.1 was implemented that way for codebase consistency: the QA Oracle tables are created via `create_all`, and `_migrate_qa_oracle_tables()` drops/recreates the four cache tables when a pre-release schema is detected. Consequence: the literal Alembic-based success criteria of Task 0.1 are not met and cannot be verified as written. If Alembic is later adopted project-wide, these tables come along for free via their ORM models.
- **Vocabulary — "removed" not "deleted"**: `SymbolChangeDetector` and `tasks.md` use `change_type` value `removed`; an earlier draft of `SymbolChange` used `deleted`. Standardized on `removed` across model (`is_signature_change`), the `SymbolChangeResponse` schema (now `Literal["added", "modified", "removed"]`), and the service.
- No other deviations.

## Issues Found

- **Tree-sitter grammar version variance**: This environment's `tree-sitter-typescript` uses field name `parameters` → `formal_parameters` (newer grammar) instead of the older `formal_parameters` field directly. The JS/TS parameter extraction was made robust by iterating child nodes directly rather than assuming a single field name.
- **Java method return type field**: `child_by_field_name("type")` is not always populated for Java methods; a `_firsttype_child` fallback walks direct children to find the return type. Verified against real Java fixture.
- `tree_sitter` and `tree-sitter-languages` are already pinned in `backend/requirements.txt` (`tree_sitter==0.21.3`, `tree-sitter-languages==1.10.2`), so no requirements change was needed this batch. (Contrast with `gitpython` from Unit 3, which remains unpinned — see prior progress.)
- Reused `Symbol` namedtuple from extractor in the change detector instead of a separate duplicate type, keeping signatures consistent across the two services.

## Task 1.5 Implementation Notes (Unit 5)

- `BFSTraversalEngine` created in `backend/app/services/bfs_traversal_engine_service.py`.
- `compute_impact_closure(changed_functions, dependency_graph, depth_limit=5) -> ImpactAnalysis`.
- `ImpactAnalysis = namedtuple(changed_symbols, impacted_nodes, statistics)`;
  `ImpactNode = namedtuple(source_symbol, target_symbol, distance, confidence, call_frequency)`.
- Graph-source agnostic input: reverse adjacency mapping `{callee: [caller|(caller, edge_data)]}`,
  a `GraphSnapshot`-like object with `.edges`, or a plain edge iterable. Forward edges are
  reverse-indexed for relations in `PROPAGATING_RELATIONS` (`calls`/`invokes`/`uses`/`references`);
  structural relations (`defines`/`contains`/`imports`/`depends_on`) are not traversed.
- Per-hop confidence via `ConfidenceCalculator.calculate_confidence(distance)` (cross-checked in tests).
- Cycle-safe (per-origin `visited` set), self-loops skipped, edges back to the origin skipped,
  shortest distance kept per `(source, target)`. `depth_limit < 0` raises `ValueError`.
- Missing changed functions are logged (`logger.warning`) and reported in
  `statistics.changed_symbols_missing`; traversal continues.
- `statistics`: changed_symbols_total / _in_graph / _missing, impacted_symbols_total,
  max_distance, nodes_visited, depth_limit, elapsed_seconds.
- Tests: `backend/tests/test_bfs_traversal_engine_service.py` — 16 tests (chain, depth truncation,
  confidence cross-check, cycle, self-loop, diamond shortest-path, missing symbol, multi-origin,
  dedupe, edge-object input + relation filter, call_frequency from edge_data, snapshot-like object,
  9,330-node fan-out perf < 2s → actual ~1 ms).

## Deviations / Gaps (Unit 5)

- **Blocked integration criterion**: Task 1.5's "integration test on CodeOracle's own dependency
  graph" cannot pass — `GraphBuilder` emits no `calls` edges today. Filed as **Task 1.5a**
  (call-site extraction in `tree_parser.py` + `calls` edges in `graph_builder.py`).
- **Not wired into `ServiceContainer`**: the real `BFSTraversalEngine` is not registered; the
  container still instantiates the `qa_oracle_services.py` stub (same state as Tasks 1.1–1.3).
  Real wiring of all Phase 1 services is deferred to Task 1.9 (orchestrator).

## Post-Review Fixes (Unit 5)

- **Timestamp defaults**: all `datetime.now(timezone.utc)` column `default`/`onupdate` values in
  `backend/app/models/qa_oracle.py` were called at import time (every row got the same frozen
  timestamp). Replaced with a `_utcnow` callable. Regression test added in `test_qa_oracle_models.py`.
- **`removed` vs `deleted`**: standardized `change_type` on `removed` across
  `SymbolChange.is_signature_change()` (model), `SymbolChangeResponse.change_type`
  (now `Literal["added", "modified", "removed"]`), matching `SymbolChangeDetector`/`tasks.md`.
- **Doc sync**: `state.yaml` corrected (`phase: apply`, artifacts true, 8→now updated task lists);
  Task 0.1 Alembic deviation recorded here and in `tasks.md`.
- Removed unused `import subprocess` from `git_differ_service.py`.
- Not addressed (tracked): `BranchImpactAnalysis.from_dict` drops `computed_at`/`cached_until`
  (relevant to Task 1.7); `Test*`-prefixed non-test classes still emit pytest collection warnings.

## Task 1.6 Implementation Notes (Unit 6)

- `PaginationEngine` created in `backend/app/services/pagination_service.py`.
- `PaginationEngine.paginate(items, page=1, page_size=100) -> tuple[list, PaginationInfo]` (staticmethod).
- `PaginationInfo = namedtuple(page, page_size, total, total_pages, has_next)` — fields match
  `app.schemas.PaginationSchema` exactly (`PaginationSchema(**info._asdict())` asserted in tests).
- `page < 1` → `ValueError`. `page_size` outside `[MIN_PAGE_SIZE=10, MAX_PAGE_SIZE=500]` clamped
  with `logger.warning`. `total_pages = ceil(total / page_size)` (0 for empty). `has_next = page < total_pages`.
- A `page` beyond the last returns `[]` (Python slice semantics), not an error.
- Pure list slicing — O(page_size) per call, no full copy of the input.
- Tests: `backend/tests/test_pagination_service.py` — 13 tests (first/middle/last page, 50-page
  round-trip concatenation == original, page-past-end, empty input, defaults, page<1 rejected,
  clamp low/high + no-clamp-in-range via `caplog`, 100k-item perf < 0.5s, `PaginationSchema` interop).

## Task 1.7 Implementation Notes (Unit 7)

- `CacheManager` in `backend/app/services/cache_manager_service.py` —
  `__init__(session, redis_client=None)`.
- **Fast tier**: injected Redis-like client (`get`/`setex`/`delete`/`scan_iter`) when present,
  else a per-instance dict `self._memory[key] = (expires_at, payload)`.
- **Persistent tier**: `branch_impact_analyses` row. NEW nullable JSON column `payload` on the model;
  added non-destructively by `_migrate_qa_oracle_tables` (`ALTER TABLE ... ADD COLUMN payload JSON`).
  `create_all` covers fresh DBs; the drop/recreate branch is unchanged.
- Key: `impact:{project_id}:{branch}:{baseline}`.
- `set_cache(project_id, branch, baseline, analysis, ttl=3600)` — writes both tiers; DB row upserted
  with `status="completed"`, `computed_at`, `cached_until = now + ttl`, `payload = serialized`.
- `get_cache(...) -> ImpactAnalysis | None` — fast tier first; on miss, DB row if
  `cached_until` is still in the future (tz-normalized for SQLite), then warms the fast tier.
- `invalidate_cache(project_id, branch)` — clears every baseline from both tiers + deletes DB rows.
- `purge_expired() -> int` — deletes stale rows; intended for a periodic job.
- `ImpactAnalysis` (namedtuple) serialized via `_asdict`; `ImpactNode` rebuilt with `ImpactNode(**d)`.
- No `redis` package added (project has none — dict fallback is the default path).
- Fixed `BranchImpactAnalysis.from_dict` (was silently dropping `computed_at`/`cached_until`);
  added `_parse_dt` helper; hardened `to_dict` for transient (unflushed) instances.
- Tests: `backend/tests/test_cache_manager_service.py` (10) + 1 `from_dict` round-trip test in
  `test_qa_oracle_models.py`. Deterministic TTL-expiry test uses `ttl=-1` (no real sleep).

## Task 1.5a Implementation Notes (Unit 8)

- `tree_parser.py`: `FileAnalysis.calls: list[tuple[str, str]]` = `(caller_fn, callee_name)` for
  calls made *inside* a function body (module-level calls not recorded). `_extract_calls` walks
  call nodes (`call` / `call_expression` / `method_invocation`), takes the callee's trailing
  identifier (`obj.method()` → `method`), and attributes it to the smallest enclosing named
  function via byte-span containment (`_innermost_function`).
- `graph_builder._add_call_edges`: second pass after node creation. Resolves each `(caller, callee)`
  to a `relation="calls"` edge — same-file definition first, else a repo-wide **unique** function
  name, else the call is dropped (conservative, no false edges). Self-calls skipped. `call_count`
  aggregated per pair and lifted into `edge_data["call_count"]` by the persist loop.
- `GraphEdge` rows (with `.source`/`.target`/`.relation`/`.edge_data`) feed straight into
  `BFSTraversalEngine.compute_impact_closure` — no adapter needed.
- Tests: `test_tree_parser_calls.py` (6 — py chain, method trailing-identifier, module-level
  excluded, nested-function attribution, js, java) and `test_graph_builder_call_edges.py`
  (build a fixture repo → assert `calls` edges + `call_count` → BFS closure
  `leaf → {middle, sibling}@1, top@2`, `unrelated` excluded). Existing graph/feature tests unaffected.
- Unblocks Task 1.5's "integration on a real snapshot" criterion.
- Follow-up (not blocking): `feature_service` counts `calls` as a dependency relation now (it was
  already in its recognized set) — expected, arguably an improvement; manual false-edge spot-check
  on CodeOracle's own repo still pending.

## Task 1.8 Implementation Notes (Unit 9)

- `AsyncJobQueue` in `backend/app/services/async_job_queue_service.py` — `threading`-backed
  (no Celery/Redis in the project).
- The job record **is** the `branch_impact_analyses` row: `status` moves
  `pending → running → completed | failed`; `payload` holds the serialized `ImpactAnalysis` on
  success, so a finished job is also a warm cache entry. Model `status` comment updated
  `processing → running` to match the `JobStatus` contract.
- `__init__(session_factory, runner=None, *, poll_interval=0.5)`. `runner(project_id, branch,
  baseline, depth) -> ImpactAnalysis | dict` is injected by Task 1.9 (missing runner → job fails
  with a clear message).
- `submit_job(job_type, project_id, branch, baseline, depth) -> job_id` (spawns a daemon thread,
  returns immediately); `get_job_status(job_id) -> JobStatus(id, status, result, error_msg)`;
  `poll_job(job_id, timeout=30)` (polls every `poll_interval` until terminal or timeout);
  `wait_for_workers(timeout=5)` for shutdown/tests.
- `should_run_async(estimated_nodes)` + `ASYNC_NODE_THRESHOLD = 5000` — the 202-vs-200 decision
  lives in the API layer (Task 1.10).
- Worker threads each open their own short-lived session from the factory; three tiny transactions
  (mark running / write result / write failure).
- Refactor: `serialize_impact_analysis` / `deserialize_impact_analysis` promoted to public in
  `bfs_traversal_engine_service.py`; `CacheManager` now imports them (its private copies deleted).
- Not wired into `ServiceContainer` yet (Task 1.9).
- Tests: `test_async_job_queue_service.py` (6). Worker-thread SQLite via NullPool +
  `check_same_thread=False`.

## Task 1.9 Implementation Notes (Unit 10)

- `ImpactAnalysisService` in `backend/app/services/impact_analysis_service.py`.
  `analyze_impact(project_id, branch, baseline="main", depth=5, page_size=100, page=1) -> dict`.
- Pipeline: `cache_manager.get_cache` → `git_differ.compute_aggregated_diff` →
  `git_differ.read_blob` (NEW) at `old_sha`/`new_sha` → `symbol_extractor.extract_symbols` ×2 per
  changed file → `change_detector.detect_changes` → changed ids `function:<path>:<name>` →
  `bfs_engine.compute_impact_closure` over the latest ready snapshot's `relation="calls"` edges.
- Async branch: `should_run_async(impacted_symbols_total)` → `async_queue.submit_job(...)`, return
  `status="pending"` + `polling_url`. Otherwise `cache_manager.set_cache` (owns the parent row) +
  `_persist_children` (replaces `ImpactNode` / `SymbolChange` rows for that analysis) + paginate.
- Response dict: `id, status, analysis{impacted_nodes, statistics, cached}, changed_symbols,
  pagination, polling_url`. `changed_symbols` is a list of `{name, change_type, file_path,
  old/new_signature}` on a fresh run, or the raw id list on a cache hit.
- Errors: `ValueError` from the differ → `RefNotFoundError` (→ HTTP 404 in Task 1.10);
  `RuntimeError` → `ImpactAnalysisError` (→ 500).
- `GitDifferService.read_blob(project_id, blob_sha, *, repo_path=None) -> str | None` added
  (`git cat-file -p`).
- **Container**: `register_phase_1_services` now imports and wires the **real**
  `GitDifferService` / `SymbolExtractorService` / `SymbolChangeDetector` / `BFSTraversalEngine` /
  `CacheManager` / `AsyncJobQueue` / `ImpactAnalysisService` (was the `qa_oracle_services` stubs).
  Phases 2–4 remain stubbed. The registered `AsyncJobQueue`'s `runner` is bound to the
  orchestrator's headless pipeline in `ImpactAnalysisService.__init__`.
- `test_service_container.py` updated (real classes, `AsyncJobQueue` added to `EXPECTED_SERVICES`
  + phase-1 set + assertions).
- Tests: `test_impact_analysis_service.py` (3 — end-to-end on a real git repo + built snapshot
  with a signature change: `leaf` modified → `middle`@1, `top`@2, rows persisted, 2nd call cached;
  unknown branch → `RefNotFoundError`; cache hit short-circuits the whole pipeline).

## Task 1.10 / 1.11 / 1.12 Notes (Unit 11)

- **1.10 API**: `backend/app/api/routes.py` — `POST /api/v1/projects/{project_id}/impact-analysis`
  (body `ImpactAnalysisRequest`) and `GET /api/v1/analyses/{analysis_id}/status`. Services via
  the existing `get_service_container` dependency. `status == "pending"` → `JSONResponse(202)`
  with `polling_url`. Errors: `RefNotFoundError` → 404, `ImpactAnalysisError` → 500, request
  validation → 422 (FastAPI default; the task's "400" is the framework's 422). Returns a plain
  dict. `orchestrator.polling_url` aligned to `/api/v1/analyses/{job_id}/status`.
  Tests: `test_impact_analysis_api.py` (6, `app.dependency_overrides`).
- **1.11 Phase 1 tests**: components covered by dedicated files exceeding the task's per-file
  counts (~65 Phase-1 tests total across git-differ/extractor/detector/confidence/bfs/cache/
  async-queue/orchestrator/api/call-edges). Added a `read_blob` test to `test_git_differ_service.py`.
  `>85% coverage` not machine-verified — `pytest-cov` is not a dependency (CI concern, Phase 6).
  No flakiness across repeated full-suite runs this cycle.
- **1.12 Manual QA**: cannot be executed here (needs real branches + human review). Scaffolded
  `docs/PHASE_1_QA_REPORT.md` (status: pending) with the method and the known call-resolution
  limitations. Task stays `[ ]`.

## Phase 2 Implementation Notes (Unit 12)

- **2.1 `ContractChangeClassifier`** (`contract_change_classifier_service.py`):
  `classify_change(old_signature, new_signature, code_context="") -> {change_kind, reason, details}`.
  Self-contained signature parser (`(params)` + `-> Ret` / `: Ret`; param `name: type = default`
  for Python, `type name` for Java). Breaking = required param added / param removed / param type
  changed / return type changed. Deprecation marker in `code_context` → `deprecated`. Unparseable
  → `compatible` (conservative). Limitation: Java return type (before the name) is not parsed.
- **2.2 `DeprecationDetector`** (`deprecation_detector_service.py`):
  `detect_deprecation(function_code, docstring="") -> {is_deprecated, message, replacement}`.
  Regex markers (`@deprecated`, `@Deprecated`, `# deprecated`, `// deprecated`, `# TODO: remove`,
  `DeprecationWarning`, JSDoc). Replacement pulled from "use X" / "replaced by X" / "instead use X".
- **2.3 `ExternalAPIChangeDetector`** (`external_api_change_detector_service.py`):
  `detect_external_changes(old_code, new_code, old_functions, new_functions) -> [{service, method,
  old_call, new_call, change_type}]`. Regex `<service>.<method>(<args>)` where `<service>` is a
  known SDK root (stripe/boto3/redis/requests/github/...). Diffs by `(service, method)` →
  `added` / `removed` / `params_changed` (arity or normalized args differ). `[]` on parse error.
- **2.4 API enhancement**: `ImpactAnalysisService.__init__` gained optional `contract_classifier`
  / `deprecation_detector` / `external_api_detector`. `_collect_symbol_changes` now also returns
  per-file `(old, new)` content; `_phase2(...)` runs the three services and the response dict gains
  `contract_analysis` / `deprecation_info` / `external_api_calls` (empty lists on a cache hit —
  Phase 2 detail is not stored in the cached payload). Contract classification is called with an
  empty `code_context` (deprecation is the detector's job). `ServiceContainer.register_phase_2_services`
  now wires the real classes (keys unchanged: `ContractChangeService` / `DeprecationDetectorService`
  / `ExternalAPIChangeDetectorService`); `_maybe(name)` helper added for optional deps.
  `test_service_container.py` updated (real classes). `qa_oracle_services.py` Phase 2 stubs are
  now unused by the container but kept for the remaining stub imports.
- **2.5 tests**: `test_contract_change_classifier_service.py` (8), `test_deprecation_detector_service.py`
  (6), `test_external_api_change_detector_service.py` (6), `test_impact_analysis_phase2.py` (1
  end-to-end: real repo, `leaf() -> leaf(x)` breaking + `# deprecated: use helper2` +
  `stripe.charge` gains a param). Coverage number still not machine-checked (no `pytest-cov`).

## Phase 3 Implementation Notes (Unit 13)

- **3.1 `ConfidenceScorer.score_confidence(base, change_kind, bug_count=0)`**: `base ×
  contract_multiplier (breaking 1.0 / compatible 0.9 / deprecated 0.8, default 0.9) × defect_boost
  (1 + 0.2·min(bug_count, 5))`, clamped [0, 1], 4 dp. Spec examples verified in tests.
- **3.2 `BugFixDetector.detect_bug_fix(commit_message, manual_override=None)`**: whole-word
  case-insensitive scan for bug / fix / hotfix / patch / repair / bugfix →
  `{is_bug_fix, detected_by ('auto'|'manual'), keywords_found}`. `manual_override` wins;
  empty/None → not a bug-fix.
- **3.3 `DefectHistoryService(session)`**: `get_bug_count` / `increment_bug_count` (find-or-create
  `DefectHistoryPerFunction`, uses the model's `increment_bug_count()`) / `retroactive_learning
  (project_id, changed_functions, is_bug_fix)` (deduped increment when `is_bug_fix`).
- **3.4 `TestRecommendationEngine(confidence_scorer, bug_fix_detector, defect_history_service,
  impact_analysis_service=None)`**: `generate_recommendations(impact_analysis_dict, branch_id,
  branch_metadata) -> [rec dict]`. Consumes the dict from `analyze_impact`. Direct rec per changed
  symbol (base 1.0, type `direct` / `external` if the file has an external change); transitive/
  regression rec per impacted node (base = BFS confidence, `regression` when the source contract is
  breaking, else `transitive`). `change_kind` from `contract_analysis`; `bug_count` from defect
  history. Sorted by confidence desc. Bug-fix branch (via `bug_fix_detector`) triggers
  `retroactive_learning`. `__test__ = False` on the class (name starts with `Test`).
- **3.5 `MarkdownExporter.export_to_markdown(recommendations, branch, summary)`**: the spec's
  test-plan template — header, summary counts + total hours, one table per test type. Empty →
  `"No test recommendations generated"`.
- **3.6 `POST /api/v1/projects/{project_id}/branches/{branch}/test-recommendations`** (body
  `TestRecommendationsRequest`): `analyze_impact` → `generate_recommendations` → filter by
  `confidence_threshold` / `include_regression` / `include_external` → `export_to_markdown` →
  `{test_plan, markdown, summary}`. Shared helper `_build_test_plan` in `routes.py`. Commit message
  via new `GitDifferService.head_commit_message`.
- **3.7 `GET /api/v1/projects/{project_id}/branches/{branch}/export-markdown?baseline=main`**:
  same plan returned as `text/markdown` with `Content-Disposition: attachment;
  filename="test-plan-<branch>-<YYYYMMDD>.md"`.
- **3.8 `POST /api/v1/projects/{project_id}/branches/{branch}/mark-bugfix`** (body
  `MarkBugFixRequest`): sets `BranchImpactAnalysis.is_bug_fix` + `is_bug_fix_manual=True` on the
  latest analysis row, and on `is_bug_fix=True` calls `retroactive_learning` with the persisted
  `SymbolChange` names. 404 when no analysis row.
- **Container**: `register_phase_3_services` wires the real classes (keys unchanged).
  `test_service_container.py` updated.
- **3.9 tests**: `test_confidence_scorer_service.py` (9), `test_bug_fix_detector_service.py` (7),
  `test_defect_history_service.py` (4), `test_test_recommendation_engine_service.py` (6),
  `test_markdown_exporter_service.py` (3), `test_test_recommendations_api.py` (6, endpoints via
  `dependency_overrides` + a real session for mark-bugfix). Coverage still not machine-checked.
- Known limitation: test recs are recomputed on every request (no persistence of `TestRecommendation`
  rows yet — the ORM table exists but is unused; a follow-up if needed).

## Phase 4 Implementation Notes (Unit 14)

- **4.2 `RiskAssessmentScorer.assess_risk(recommendations)`**: `avg_confidence` → `< 0.4` GREEN /
  `< 0.6` YELLOW / `>= 0.6` RED. Also `breaking_count` (`change_kind == "breaking"`),
  `deprecation_count` (`== "deprecated"`), `external_api_count` (`test_type == "external"`),
  `summary`. Empty list → GREEN.
- **4.1 `EnvironmentComparisonService(impact_service, rec_engine, project_registry=None,
  risk_scorer=None)`**: `compare_environments(project_id, from_env, to_env, baseline="main")`.
  Env names are treated as branch refs (`_resolve_env` calls `project_registry.resolve_env_branch`
  if it exists, else identity — env→branch mapping is deferred as project config). Runs
  `analyze_impact` + `generate_recommendations` on both, then diffs the recommendation lists by
  `function_name`: `delta.added` / `delta.removed` / `delta.changed` (confidence differs).
  `merged_test_plan` = union sorted by confidence; `risk` via the scorer. Returns
  `{from_env_summary, to_env_summary, merged_test_plan, delta, risk_level, risk}`.
  `RefNotFoundError` from `analyze_impact` propagates (→ 404 at the API).
- **4.3 `POST /api/v1/projects/{project_id}/environment-comparison`** (body
  `EnvironmentComparisonRequest`): resolves `EnvironmentComparisonService`, returns its dict;
  `RefNotFoundError` → 404, `ImpactAnalysisError` → 500, missing `to_env` → 422.
- **Container**: `register_phase_4_services` wires the real classes (keys unchanged:
  `RiskAssessmentScorerService` / `EnvironmentComparisonService`). `qa_oracle_services.py` is now
  imported by nothing — the whole QA Oracle service graph is real. `test_service_container.py`
  updated (its last stub imports removed).
- **4.4 tests**: `test_risk_assessment_scorer_service.py` (5), `test_environment_comparison_service.py`
  (2 — delta added/removed/changed with fakes), `test_environment_comparison_api.py` (3 — 200 / 404 /
  422 via `dependency_overrides`).

## Phase 5 Implementation Notes (Unit 15) — React frontend

All under `frontend/src/qa-oracle/`.

- **5.6 API + hooks**: `api.ts` — typed client (`analyzeImpact`, `getTestRecommendations`,
  `exportMarkdownUrl`, `markBugfix`, `compareEnvironments`) over the Phase 1–4 endpoints;
  `hooks/useQaOracle.ts` — `useImpactAnalysis` / `useTestRecommendations` /
  `useEnvironmentComparison` returning `{data, loading, error, refetch}` with `AbortController`
  cancellation.
- **5.1 `BranchAnalysisView`**: header, distance/confidence range filters + reset, impacted-function
  table, click-a-row details panel.
- **5.2 `TestRecommendationsView`**: sort (confidence/type/effort), confidence + type filters
  (drive the request), expandable rows with scenarios, "Copy as Markdown" (clipboard) + "Download
  Markdown" (`export-markdown` endpoint).
- **5.3 `EnvironmentComparisonView`**: two summary cards, GREEN/YELLOW/RED `RiskBadge` that expands
  to counts, merged plan table with `new` / `changed` delta highlighting.
- **5.4 `LearningLoopUI`**: form → `POST mark-bugfix`, shows updated-function list / error.
- **5.5 `Dashboard.tsx`**: `QaOracleDashboard` shell — project/branch/baseline inputs, `role="tablist"`
  nav across the four views. Mounted from `App.tsx` via a "QA Oracle" toggle (the legacy historical
  dashboard is untouched).
- **5.7 `styles.css`**: token-based palette (AA contrast), visible `:focus-visible` rings,
  semantic tables with `<caption>`/`scope`, `role="status"` / `role="alert"` for async state,
  responsive grid.
- **5.8 tests**: added Vitest + @testing-library (Vitest 5, `npm audit` clean — Vitest 2 pinned a
  vulnerable esbuild/vite, avoided). `vitest.config.ts` (jsdom), `src/test/setup.ts`, `test` script.
  16 component tests across the 4 views + Dashboard + shared helpers.
- Verified: `npm run build` (tsc strict + vite) ✅, `npm test` (16 pass) ✅, `npm audit` 0 vulns ✅.
- Deferred vs. the task text: no 3D force-graph in `BranchAnalysisView` (table view instead — the
  heavy `react-force-graph-3d` is already lazy-loaded in the legacy dashboard; a graph view can be
  added later without changing the data flow). No routing lib (tab state is local).

## Remaining Tasks

- Task 1.12: Phase 1 Validation (Manual QA) — pending manual work
- Phase 6: 6.1 Documentation · 6.2 Deployment Preparation · 6.3 E2E Testing & Manual QA

## Phase 6 Implementation Notes (Unit 16)

- **6.2 Feature flags**: 5 booleans on `Settings` (`feature_qa_oracle_*`), parsed from
  `FEATURE_QA_ORACLE_*` env vars at startup (`0/false/no/off` → off). `require_feature(flag)`
  FastAPI dependency added to the 6 QA Oracle route decorators — returns
  `404 {"detail": "feature disabled"}` when off. Monitoring targets, canary sequence, rollback
  ("set flag, restart") and the deployment checklist are documented (not wired to a metrics
  backend — that's infra-specific).
- **6.1 Docs** (`docs/`): `API_REFERENCE.md` (all 6 endpoints + examples), `QA_USER_GUIDE.md`
  (QA-engineer how-to + troubleshooting), `QA_ORACLE_ARCHITECTURE.md` (Mermaid data-flow + ER +
  service table), `DEPLOYMENT_RUNBOOK.md` (env vars, deploy steps, health checks, canary,
  rollback), `DECISION_LOG.md` (7 ADRs).
- **6.3**: automated portion covered (perf checks in the BFS/pagination tests, end-to-end
  pipeline tests, feature-flag tests, frontend build/test/audit). `docs/PHASE_QA_REPORT.md`
  scaffolds the manual part (10-branch accuracy spot-check, perf benchmarks on a real 10k-node
  graph, usability) — **needs a QA engineer**, task stays `[ ]`.
- **6.2 tests**: `test_feature_flags.py` (4 — impact/recs/env endpoints 404 when their flag is
  off; env-var parsing).

## Workload / PR Boundary

- Mode: stacked-to-main (chained PRs)
- Current work unit: Unit 16 — Phase 6 docs + deploy prep (Tasks 6.1, 6.2; 6.3 partial)
- Boundary: `app/config.py` flags + `routes.py` `require_feature`, `test_feature_flags.py`,
  6 doc files, doc sync. No behavioural change to the analysis pipeline.
- Estimated review budget impact: ~200 code lines + docs.

## Status

**44 / 46 tasks complete.** Only the two manual-QA tasks remain: **1.12** (Phase 1 accuracy on
5 real branches) and **6.3** (E2E accuracy on 10 real branches + perf benchmarks + usability) —
both need a QA engineer with real CodeOracle branches; their automated portions are done and
`docs/PHASE_1_QA_REPORT.md` / `docs/PHASE_QA_REPORT.md` scaffold them.

The `qa-oracle-code-impact-analysis` change is **implementation-complete**: full backend
(Phases 0–4, ~273 tests green) + React dashboard (Phase 5, 16 tests green) + feature flags +
documentation. Ready for `sdd-verify` / manual QA / archive.

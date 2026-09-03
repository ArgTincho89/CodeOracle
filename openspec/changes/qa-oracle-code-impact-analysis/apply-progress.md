# Apply Progress: qa-oracle-code-impact-analysis

## Work Units Completed

- **Unit 1-3** (see git history / prior progress): Phase 0 (Tasks 0.1-0.4), Phase 1 base utilities (Task 1.4 Confidence Calculator, Task 1.1 Git Differ Service).
- **Unit 4 (this batch)**: Phase 1 — Symbol Extractor Service (Task 1.2) + Symbol Change Detector (Task 1.3).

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
- No other deviations.

## Issues Found

- **Tree-sitter grammar version variance**: This environment's `tree-sitter-typescript` uses field name `parameters` → `formal_parameters` (newer grammar) instead of the older `formal_parameters` field directly. The JS/TS parameter extraction was made robust by iterating child nodes directly rather than assuming a single field name.
- **Java method return type field**: `child_by_field_name("type")` is not always populated for Java methods; a `_firsttype_child` fallback walks direct children to find the return type. Verified against real Java fixture.
- `tree_sitter` and `tree-sitter-languages` are already pinned in `backend/requirements.txt` (`tree_sitter==0.21.3`, `tree-sitter-languages==1.10.2`), so no requirements change was needed this batch. (Contrast with `gitpython` from Unit 3, which remains unpinned — see prior progress.)
- Reused `Symbol` namedtuple from extractor in the change detector instead of a separate duplicate type, keeping signatures consistent across the two services.

## Remaining Tasks

- Task 1.5: BFS Traversal Engine
- Task 1.6: Pagination Engine
- Task 1.7: Cache Manager
- Task 1.8: Async Job Queue
- Task 1.9: ImpactAnalysisService (Orchestrator)
- Task 1.10: API Endpoint (Impact Analysis)
- Task 1.11: Unit + Integration Tests (Phase 1)
- Task 1.12: Phase 1 Validation (Manual QA)
- Phase 2-5 tasks

## Workload / PR Boundary

- Mode: stacked-to-main (chained PRs)
- Current work unit: Unit 4 — Phase 1 symbol extraction + change detection (Tasks 1.2 + 1.3)
- Boundary: This PR slice contains only the two AST-analysis modules (tree-sitter symbol extraction + canonical-signature change detector) plus their unit tests and DI wiring. No BFS, pagination, cache, async, or orchestrator is included.
- Estimated review budget impact: ~450 authored lines (2 service files + 2 test files + small wiring deltas in `qa_oracle_services.py`, `service_container.py`, `test_service_container.py`).

## Status

8 / 45 tasks complete for the change. 0.1-0.4 done (Phase 0 complete); 1.1, 1.2, 1.3, 1.4 done (Phase 1 symbol analysis). Ready for next batch (Phase 1, Task 1.5 BFS Traversal Engine).

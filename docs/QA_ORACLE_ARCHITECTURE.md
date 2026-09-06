# QA Oracle — Technical Architecture

Layered on top of the existing CodeOracle MVP (dependency graph, history,
risk). This document covers the `qa-oracle-code-impact-analysis` change only.
See `docs/ARCHITECTURE.md` for the base system.

## Data flow

```mermaid
flowchart TD
  A[POST impact-analysis\nproject, branch, baseline] --> C{CacheManager\nget_cache}
  C -- hit --> R[paginated response]
  C -- miss --> D[GitDifferService\ncompute_aggregated_diff]
  D --> B[read_blob at old/new sha]
  B --> S[SymbolExtractorService x2]
  S --> SC[SymbolChangeDetector\nadded/modified/removed]
  SC --> IDS[changed function ids]
  IDS --> BFS[BFSTraversalEngine\ncompute_impact_closure]
  G[GraphSnapshot.calls edges] --> BFS
  BFS --> P2[Phase 2:\nContractChangeClassifier\nDeprecationDetector\nExternalAPIChangeDetector]
  P2 --> AJ{impacted > 5000?}
  AJ -- yes --> Q[AsyncJobQueue.submit_job\n202 + polling_url]
  AJ -- no --> W[CacheManager.set_cache\n+ persist ImpactNode / SymbolChange rows]
  W --> PG[PaginationEngine] --> R

  R --> TR[TestRecommendationEngine\ngenerate_recommendations]
  TR --> CS[ConfidenceScorer\nbase x contract x defect boost]
  TR --> BF[BugFixDetector] --> DH[DefectHistoryService\nretroactive_learning]
  TR --> MD[MarkdownExporter]
  TR --> EC[EnvironmentComparisonService] --> RA[RiskAssessmentScorer\nGREEN/YELLOW/RED]
```

## Service layer

| Service | File | Responsibility |
|---|---|---|
| `GitDifferService` | `git_differ_service.py` | ref → merge-base diff, blob reads, commit message |
| `SymbolExtractorService` | `symbol_extractor_service.py` | tree-sitter symbols + canonical signatures |
| `SymbolChangeDetector` | `symbol_change_detector_service.py` | added / modified / removed symbols |
| `BFSTraversalEngine` | `bfs_traversal_engine_service.py` | transitive impact closure over `calls` edges, `0.85^d` confidence |
| `ConfidenceCalculator` | `confidence_calculator_service.py` | per-hop decay |
| `CacheManager` | `cache_manager_service.py` | fast tier (dict/Redis) + `branch_impact_analyses.payload`, TTL |
| `AsyncJobQueue` | `async_job_queue_service.py` | threading worker, job record = the analysis row |
| `PaginationEngine` | `pagination_service.py` | slice large result sets |
| `ImpactAnalysisService` | `impact_analysis_service.py` | Phase 1+2 orchestrator |
| `ContractChangeClassifier` | `contract_change_classifier_service.py` | breaking / compatible / deprecated |
| `DeprecationDetector` | `deprecation_detector_service.py` | `@deprecated` markers + replacement |
| `ExternalAPIChangeDetector` | `external_api_change_detector_service.py` | SDK call diff |
| `ConfidenceScorer` | `confidence_scorer_service.py` | multi-factor score |
| `BugFixDetector` | `bug_fix_detector_service.py` | commit keyword / manual override |
| `DefectHistoryService` | `defect_history_service.py` | per-function bug counts, learning loop |
| `TestRecommendationEngine` | `test_recommendation_engine_service.py` | ranked recommendations |
| `MarkdownExporter` | `markdown_exporter_service.py` | QA test-plan markdown |
| `EnvironmentComparisonService` | `environment_comparison_service.py` | two-env diff |
| `RiskAssessmentScorer` | `risk_assessment_scorer_service.py` | risk level roll-up |

All wired through `ServiceContainer` (`service_container.py`, lazy singletons),
built once at startup in `app.main`.

## Database (SQLite via `Base.metadata.create_all` + incremental `_migrate_*` — no Alembic)

```mermaid
erDiagram
  branch_impact_analyses ||--o{ symbol_changes : has
  branch_impact_analyses ||--o{ impact_nodes : has
  branch_impact_analyses ||--o{ test_recommendations : has
  branch_impact_analyses {
    int id PK
    string project_id
    string branch
    string baseline
    string status
    bool is_bug_fix
    bool is_bug_fix_manual
    datetime computed_at
    datetime cached_until
    json payload
  }
  symbol_changes { int id PK; int analysis_id FK; string symbol_name; string file_path; string change_type; text old_signature; text new_signature }
  impact_nodes { int id PK; int analysis_id FK; string source_symbol_name; string target_symbol_name; int distance; float confidence }
  test_recommendations { int id PK; int analysis_id FK; string function_name; string test_type; float confidence; json test_scenarios }
  defect_history_per_function { int id PK; string project_id; string function_name; int bug_count; datetime last_bug_date }
```

`test_recommendations` is currently generated on demand and not persisted.

## Deployment shape

Single FastAPI process (`app.main:app`) + static frontend build. SQLite file DB
under `data/`. No Redis required — `CacheManager` and `AsyncJobQueue` degrade to
in-process. Docker/compose files in the repo root run backend + frontend; scale
horizontally only with an external DB and a shared cache (not in scope here).

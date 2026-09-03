# Proposal: CodeOracle QA Oracle — Code Impact Analysis & Test Recommendation System

**Change ID**: `qa-oracle-code-impact-v1`  
**Status**: Formal Proposal (Ready for Specs)  
**Date**: 2026-09-01  
**Vision**: Transform QA from guessing to intelligent impact-driven test planning

---

## Executive Summary

CodeOracle QA Oracle is an intelligent system that detects which functions change in a PR/MR, propagates impact transitively through the codebase dependency graph, and generates ranked test recommendations for QA engineers. When QA merges a PR with 47 commits affecting payment processing, they get a precise answer: "These 5 functions directly changed. These 23 others are transitively affected because they call the changed functions. Historical defect patterns suggest testing Y,Z regression suites. Here's the prioritized test plan." The system is advisory only (no PR blocking), learns from bug fix patterns automatically, detects breaking vs. compatible API changes, tracks external service impacts, and supports multi-environment comparison (INT→PRE→PRO). All five phases ship integrated in v1.0. QA teams gain 40-60% efficiency in test planning by replacing guesswork with algorithmic precision.

---

## Intent & User Story

**As a** QA Engineer after a large PR merge  
**I want to** know exactly what code changed and what it impacts transitively  
**So that** I can test intelligently instead of blindly retesting everything or missing critical regressions  

**Example**: "I see 'payment module refactor' merged. I know checkout() changed, but did it break order creation? Do subscriptions still renew? What about Stripe integration? Which test suites SHOULD I run?"

---

## Problem Statement

### Current Reality
- QA receives: "Branch feature/checkout-refactor has 47 commits"
- QA tests: the files that changed + hopes they found everything
- QA misses: transitive dependencies (functions that call changed functions), external API changes, historical patterns
- QA waste: 20% testing unnecessary code paths, 10% of regressions slip through

### Root Cause
- CodeOracle already builds dependency graphs (functions, classes, imports, external calls)
- But that knowledge isn't QA-actionable; there's no bridge from "code changed" to "here's what to test"
- No memory of past bugs and their cascading effects

### Why Solve It Now
- Codebase complexity is growing; guesswork doesn't scale
- QA teams are stretched; automating test planning frees capacity
- PR volume is high; each merge should have a precise test plan, not manual decisions

---

## Solution: Five Integrated Phases

### Phase 1: Branch Diff Analysis & Impact Propagation

**Goal**: For a given branch, compute what functions changed and what's transitively impacted.

**Input**: 
- `branch`: feature/checkout-refactor
- `baseline`: main (default)
- `depth`: 5 (max hops in impact graph)
- `page_size`: 100 (pagination for large graphs)

**Process**:
1. **Git Diff**: Compute aggregated diff between branch and baseline (all commits in branch)
2. **AST-Level Symbol Detection**: For each changed file, parse with tree-sitter (language-aware)
   - Identify which functions, classes, methods were added/modified/removed
   - Extract function signatures (params, return types)
   - Build `SymbolChange` records
3. **Transitive Impact (BFS)**: For each changed function, traverse dependency graph
   - Start at changed function, find all direct callers (distance=1)
   - For each caller, find their callers (distance=2)
   - Continue up to `depth=5`
   - Track `impact_distance` and `impact_confidence` (based on call frequency in code)
   - Handle pagination: if 1000+ impacted functions, return first N, provide cursor for next page
4. **Confidence Scoring**:
   - Direct change: confidence = 1.0
   - Distance 1: confidence = 0.95 (direct caller is very likely affected)
   - Distance 2: confidence = 0.95 × 0.85 = 0.81 (diminishing confidence with hops)
   - Distance N: confidence = 1.0 × (0.85^N)

**Output** (`ImpactAnalysis`):
```json
{
  "project_id": "payment-service",
  "branch": "feature/checkout-refactor",
  "baseline": "main",
  "timestamp": "2026-09-01T10:00:00Z",
  "status": "completed",
  "analysis": {
    "changed_files": 8,
    "changed_functions": 5,
    "changed_external_calls": 2,
    "total_impacted_within_depth": 43,
    "depth_breakdown": {
      "distance_1": 12,
      "distance_2": 18,
      "distance_3": 9,
      "distance_4": 4,
      "distance_5": 0
    }
  },
  "changed_symbols": [
    {
      "name": "checkout_process",
      "type": "function",
      "file": "payment/checkout.py",
      "change_type": "modified",
      "old_signature": "checkout_process(user_id: int, amount: float) -> OrderId",
      "new_signature": "checkout_process(user_id: int, amount: float, currency: str) -> OrderId",
      "impacted_callers": [
        {
          "name": "create_order",
          "file": "order/service.py",
          "distance": 1,
          "confidence": 0.95,
          "call_frequency": "high"
        },
        {
          "name": "process_subscription",
          "file": "subscription/service.py",
          "distance": 2,
          "confidence": 0.81,
          "call_frequency": "medium"
        },
        // ... (paginated; see pagination.next_page for more)
      ],
      "pagination": {
        "total_impacted": 23,
        "returned": 3,
        "page": 1,
        "page_size": 3,
        "has_next": true,
        "next_page": 2
      }
    },
    // ... (other changed functions)
  ],
  "pagination": {
    "total_changed": 5,
    "returned": 1,
    "has_next": false
  }
}
```

**API Endpoint**:
```
POST /api/projects/{project_id}/branches/{branch}/impact-analysis
  ?baseline=main
  &depth=5
  &page_size=100
  &page=1
```

**Data Model**:
- `BranchImpactAnalysis`: Cache per branch (project_id, branch, baseline, computed_at, status)
- `SymbolChange`: Track individual symbol changes (project_id, branch, symbol_name, change_type, old_sig, new_sig)
- `ImpactNode`: Relationship records (source_symbol, target_symbol, distance, confidence, call_frequency)

**Algorithm Complexity**: O(V + E) BFS with depth limit; manageable for graphs with thousands of nodes

---

### Phase 2: Contract & Deprecation Detection

**Goal**: Classify what KIND of change each symbol represents (breaking, compatible, deprecated).

**Input**: `ImpactAnalysis` from Phase 1

**Process**:
1. **Breaking Change Detection**:
   - Compare old_signature vs new_signature
   - Breaking if: parameter added (required), parameter type changed, return type changed, exceptions changed
   - Compatible if: implementation changed but public interface identical

2. **Deprecation Detection**:
   - AST scan: look for `@deprecated` / `# deprecated` / `TODO: remove in v2.0` markers
   - Mark symbol as deprecated
   - Extract deprecation message and suggested replacement

3. **External API Changes**:
   - Trace calls: if changed function now calls external service differently
   - Example: `stripe.charge()` now passes `currency` parameter (wasn't required before)
   - Flag: "External API dependency changed"

**Output** (extends Phase 1 response):
```json
{
  "changed_symbols": [
    {
      "name": "checkout_process",
      "contract_analysis": {
        "change_kind": "breaking",  // or "compatible" or "deprecation"
        "breaking_reason": "Required parameter 'currency' added",
        "breaking_impact": "All existing callers must be updated",
        "signature_changed": true,
        "params_added": ["currency"],
        "params_removed": [],
        "return_type_changed": false
      },
      "external_calls_changed": [
        {
          "external_service": "stripe-api",
          "old_call": "charge(amount=100, card_id='xxx')",
          "new_call": "charge(amount=100, card_id='xxx', currency='USD')",
          "change": "new_required_param",
          "affected_by": ["checkout_process"]
        }
      ],
      "deprecation_info": {
        "is_deprecated": false,
        "message": null,
        "replacement": null
      }
    }
  ]
}
```

**API Endpoint**: Extends Phase 1 endpoint; same call returns enhanced data

---

### Phase 3: QA Test Recommendations

**Goal**: Generate ranked, actionable test recommendations for QA.

**Input**: 
- Phase 1 (impact graph) + Phase 2 (contracts)
- Historical defect database: which functions were involved when bugs were fixed

**Process**:
1. **Direct Tests**: "Test changed functions directly"
   - For each changed function, confidence = 1.0
   - Reason: "Function directly modified"

2. **Transitive Tests**: "Test functions that call changed functions"
   - For each impacted function at distance D, confidence = 1.0 × (0.85^D)
   - Reason: "Calls changed function at distance {D}"

3. **Regression Tests** (Learning Loop):
   - Query `DefectHistory`: "How many bugs were found in this module before?"
   - If module has 3+ historical bugs, boost confidence by +0.2 (up to 1.0 max)
   - Reason: "Historical: 3 bugs found in this module (2023-Q1, 2023-Q3, 2024-Q2)"
   - Apply ONLY if current PR contains "bug" / "fix" / "hotfix" keywords (or manually marked as bug-fix)

4. **External API Tests**:
   - If changed function now calls external service differently
   - Recommend: "Test external API integration"
   - Confidence: 0.85 (external changes may not cascade, but must verify)

5. **Confidence Sorting**:
   ```
   confidence_final = base_confidence 
                    × (1 - distance_penalty) 
                    × (1 + historical_defect_boost)
   ```
   - Example: distance 2 (0.81) × 1 (no defect history) = 0.81
   - Example: distance 1 (0.95) × 1.2 (3 historical bugs) = 1.14 → capped at 1.0

**Output** (`TestRecommendations`):
```json
{
  "project_id": "payment-service",
  "branch": "feature/checkout-refactor",
  "branch_type": "feature",  // or "bug-fix" (auto-detected or manual)
  "is_bug_fix": false,
  "bug_fix_detection": {
    "auto_detected": false,
    "keywords_found": [],
    "manual_override": false
  },
  "test_plan": [
    {
      "priority": 1,
      "test_type": "direct",
      "function": "checkout_process",
      "file": "payment/checkout.py",
      "confidence": 1.0,
      "reason": "Function directly modified",
      "change_kind": "breaking",
      "test_scenarios": [
        "Test new 'currency' parameter (required, added)",
        "Test backward compat if legacy callers exist",
        "Test new payment flow with currency conversion"
      ],
      "estimated_effort_minutes": 15
    },
    {
      "priority": 2,
      "test_type": "transitive",
      "function": "create_order",
      "file": "order/service.py",
      "confidence": 0.95,
      "distance": 1,
      "reason": "Direct caller of checkout_process()",
      "change_kind": "breaking (cascading)",
      "test_scenarios": [
        "Order creation with new checkout signature",
        "Currency defaults when not provided"
      ],
      "estimated_effort_minutes": 10
    },
    {
      "priority": 3,
      "test_type": "external",
      "external_service": "stripe-api",
      "confidence": 0.88,
      "reason": "checkout_process() now passes 'currency' to stripe.charge()",
      "test_scenarios": [
        "Charge with currency param succeeds",
        "Webhook handling for new charge format"
      ],
      "estimated_effort_minutes": 20
    }
  ],
  "summary": {
    "total_recommendations": 12,
    "by_type": {
      "direct": 1,
      "transitive": 8,
      "regression": 0,
      "external": 3
    },
    "total_estimated_effort_minutes": 60,
    "critical_path": ["checkout_process", "create_order", "stripe.charge"],
    "export_markdown": true,
    "export_jira": false
  }
}
```

**API Endpoint**:
```
POST /api/projects/{project_id}/branches/{branch}/test-recommendations
  ?baseline=main
  &confidence_threshold=0.6
  &include_regression=true
```

**Data Model**:
- `TestRecommendation`: Cache recommendations per branch
- Extend `DefectRecord` to track which functions were affected when bug was introduced

---

### Phase 4: Multi-Environment Comparison

**Goal**: Compare accumulated changes across environment promotions (INT→PRE→PRO).

**Input**: Two environment branches (e.g., PRE/main vs PRO/main)

**Process**:
1. Compute `ImpactAnalysis` for each branch (same as Phase 1)
2. Compute `TestRecommendations` for each
3. Merge results: union of all recommendations
4. Highlight what's new in PRE that wasn't in PRO (delta)

**Output**:
```json
{
  "comparison": {
    "from_environment": "INT",
    "to_environment": "PRE",
    "from_branch": "INT/main",
    "to_branch": "PRE/main",
    "commits_in_delta": 23,
    "summary": {
      "files_changed": 47,
      "functions_changed": 18,
      "functions_impacted": 95,
      "external_apis_touched": 3,
      "breaking_changes": 1,
      "deprecations": 2
    },
    "risk_assessment": "MEDIUM: 1 breaking change in payment module requires QA validation",
    "deployment_readiness": "✅ Ready with full test coverage"
  },
  "merged_test_recommendations": {
    // Same as Phase 3, but union of both environments
    "total_recommendations": 47,
    "estimated_effort_minutes": 180
  },
  "environment_delta": {
    "new_in_to_environment": [
      {
        "symbol": "new_checkout_v2",
        "file": "payment/checkout.py",
        "reason": "Introduced in PRE but not in INT"
      }
    ],
    "removed_in_to_environment": [],
    "divergence_summary": "PRE has 2 additional changes; INT has 0 extra"
  }
}
```

**API Endpoint**:
```
POST /api/projects/{project_id}/environment-comparison
  ?from_env=INT
  &to_env=PRE
```

---

### Phase 5: Dashboard UI & Markdown Export

**Components**:
1. **Branch Analysis View**:
   - Input: Select branch + baseline
   - Display: Changed files (yellow highlight) + impacted functions (purple highlight)
   - Show dependency graph: changed → impacted → impacted (transitive)
   - Sidebar: Symbol details, change kind (breaking/compatible), confidence scores

2. **Test Recommendations View**:
   - Sorted by priority (confidence)
   - Filterable by type (direct/transitive/regression/external)
   - Grouped by affected module
   - Estimated effort summary
   - "Copy as Markdown" button for Jira/Confluence

3. **Environment Comparison View**:
   - Side-by-side: INT/main vs PRE/main
   - Delta view: what's new in PRE
   - Risk badge: GREEN/YELLOW/RED
   - Export comparison as markdown

4. **Learning Loop UI**:
   - When QA finds a bug, mark it in the UI: "Bug found in checkout_process due to this branch"
   - System learns: next time we see similar changes, boost confidence for that module

5. **Markdown Export Template**:
```markdown
# QA Test Plan for Feature Branch: feature/checkout-refactor

**Status**: ✅ Ready for Testing  
**Branch**: feature/checkout-refactor vs main  
**Date**: 2026-09-01  

## Summary
- Files Changed: 8
- Functions Changed: 5
- Functions Impacted: 43
- Estimated Testing Time: 60 minutes

## Test Recommendations (by priority)

### 1. Direct Tests (High Priority - Confidence: 1.0)
- `checkout_process()` in payment/checkout.py
  - Change Kind: Breaking (new required param 'currency')
  - Test scenarios:
    - Test new 'currency' parameter (required, added)
    - Test backward compat if legacy callers exist
    - Test new payment flow with currency conversion
  - Est. time: 15 min

### 2. Transitive Tests (Medium Priority - Confidence: 0.81-0.95)
- `create_order()` - Distance 1, Confidence: 0.95
- `process_subscription()` - Distance 2, Confidence: 0.81
... (continue for all)

## External API Testing
- Stripe API: new 'currency' param in charge()
  - Test charge with currency succeeds
  - Test webhook handling for new charge format

## Critical Path
checkout_process() → create_order() → stripe.charge()
```

**Tech Stack**:
- Frontend: React components for graph visualization (reuse existing 3D force-graph)
- Export: Generate markdown on backend, send as download
- Backend: Controller endpoints for UI

---

## Learning Loop & Bug Fix Auto-Detection (P2)

**Auto-Detection**: 
- System scans commit message for keywords: "bug", "fix", "hotfix", "patch", "repair", "bugfix"
- If found → classify PR as `is_bug_fix = true`
- In Phase 3, boost historical regression test recommendations

**Manual Override**:
- QA checkbox in UI: "Mark this branch as a bug fix"
- Overrides auto-detection
- Stores in `BranchImpactAnalysis.is_bug_fix` for future reference

**Learning**:
- When PR is marked as bug-fix, system retroactively updates `DefectHistory`
- For each function in `changed_symbols`, increment bug count
- Next time same functions are touched, boost test confidence by historical weight

---

## Success Criteria (Measurable)

1. ✅ **API Response Time**: P(response_time < 2 sec) ≥ 95% for repos with 5k functions
2. ✅ **Impact Accuracy**: QA validates 20 random branches; precision ≥ 90% (correctly identified affected functions)
3. ✅ **Test Recommendation Adoption**: ≥ 80% of QA use exported markdown for test planning
4. ✅ **Learning Loop Engagement**: ≥ 60% of bug-fix PRs are correctly classified (auto or manual)
5. ✅ **Confidence Override Frequency**: ≤ 5% of tests require QA confidence override (scores are trustworthy)
6. ✅ **Multi-Env Comparison**: INT→PRE comparison completed in <3 sec for typical sprint (50 commits)
7. ✅ **External API Detection**: 100% of external calls detected and flagged in test recommendations
8. ✅ **UI Usability**: QA reports "test plan is clearer than before" (survey ≥ 4.5/5 rating)

---

## Data Model

**New Tables**:
- `BranchImpactAnalysis` (project_id, branch, baseline, computed_at, status, is_bug_fix, is_bug_fix_manual)
- `SymbolChange` (project_id, branch, symbol_name, file, change_type, old_signature, new_signature, change_kind)
- `ImpactNode` (source_symbol_id, target_symbol_id, distance, confidence, call_frequency)
- `TestRecommendation` (project_id, branch, function_name, recommendation_type, confidence, reason)
- `DefectHistory` (project_id, function_name, bug_count, last_bug_date, affected_functions) — EXTEND existing `DefectRecord`

**Schema Changes**: Minimal; reuse existing `GraphSnapshot`, `CodeNode`, `GraphEdge`

---

## Phase Breakdown & Effort Estimate

| Phase | Description | Effort | Deliverables |
|-------|-------------|--------|--------------|
| **1** | Branch diff + BFS impact | 4-5 days | ImpactAnalysis endpoint + algorithm + DB schema |
| **2** | Contract detection + deprecations | 2-3 days | Signature diffing + contract change classification |
| **3** | Test recommendations + learning | 3-4 days | Scoring algorithm + learning loop + export |
| **4** | Environment comparison | 1-2 days | Orchestration endpoint |
| **5** | Dashboard + UI + Markdown export | 4-5 days | React components + export logic |
| **TOTAL** | | **14-19 days** | **Production-ready v1.0** |

---

## API Endpoints Summary

1. `POST /api/projects/{id}/branches/{branch}/impact-analysis` — Phase 1
2. `POST /api/projects/{id}/branches/{branch}/test-recommendations` — Phase 3
3. `POST /api/projects/{id}/environment-comparison` — Phase 4
4. `GET /api/projects/{id}/branches/{branch}/export-markdown` — Phase 5
5. `POST /api/projects/{id}/learning/mark-bugfix` — Learning loop (manual override)
6. `GET /api/projects/{id}/learning/status` — Check if branch was classified as bug-fix
7. Dashboard view routes — Phase 5

---

## Risks & Mitigations

| Risk | Severity | Mitigation |
|------|----------|-----------|
| AST parser accuracy varies by language | Medium | Start with Python, validate manually, expand incrementally |
| BFS explosion in large codebases | Medium | Depth limit (D=5), pagination, caching, async job queue |
| Confidence formula tuning | Medium | Empirical validation on 20 branches, QA override available |
| External API detection brittleness | Low | Conservative approach; flag edge cases for manual review |
| False negatives (missed impacts) | Medium | Learning loop feedback improves over time |
| Performance on large graphs | Medium | Caching strategy, async scoring, monitoring |

---

## Out of Scope (Future Phases)

- Automated test generation (requires framework integration)
- ML-based confidence prediction (need historical data + training period)
- Runtime instrumentation & call tracing
- PR review blockers / CI/CD gates
- Integration with Jira / TestRail (Markdown export sufficient for v1)

---

## Decision Locks (User Confirmed)

✅ **P1 (Scope)**: Full 5-phase system (no MVP cutdown)  
✅ **P2 (Learning)**: Auto-detect bug-fix PRs + manual QA override  
✅ **P3 (External APIs)**: Detect changes + recommend tests (advisory)  
✅ **P4 (Confidence)**: QA can override scores manually  
✅ **P5 (Integration)**: No PR blocking; Markdown export sufficient  

---

## Next Steps

1. ✅ **Formal Proposal Approved** (this document)
2. → **Specs Phase**: Detailed requirements for each phase + capability breakdown
3. → **Design Phase**: Architecture decisions, algorithms, API contracts, DB schema DDL
4. → **Tasks Phase**: Implementation breakdown by phase + sprint planning
5. → **Phase 1 Implementation**: Branch diff + BFS impact propagation
6. → **Phases 2-5 Implementation**: Incremental rollout with validation gates

**Ready to move to Specs phase without direction changes.**

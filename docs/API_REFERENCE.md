# QA Oracle — API Reference

Base URL: `http://<host>:8000/api`. FastAPI also serves the live spec at
`/docs` (Swagger) and `/openapi.json`.

All QA Oracle endpoints are gated by feature flags (see the runbook). A disabled
feature returns `404 {"detail": "feature disabled"}`.

| Method | Path | Flag |
|---|---|---|
| POST | `/v1/projects/{project_id}/impact-analysis` | `FEATURE_QA_ORACLE_IMPACT_ANALYSIS` |
| GET | `/v1/analyses/{analysis_id}/status` | `FEATURE_QA_ORACLE_IMPACT_ANALYSIS` |
| POST | `/v1/projects/{project_id}/branches/{branch}/test-recommendations` | `FEATURE_QA_ORACLE_TEST_RECOMMENDATIONS` |
| GET | `/v1/projects/{project_id}/branches/{branch}/export-markdown` | `FEATURE_QA_ORACLE_TEST_RECOMMENDATIONS` |
| POST | `/v1/projects/{project_id}/branches/{branch}/mark-bugfix` | `FEATURE_QA_ORACLE_TEST_RECOMMENDATIONS` |
| POST | `/v1/projects/{project_id}/environment-comparison` | `FEATURE_QA_ORACLE_ENV_COMPARISON` |

---

## POST `/v1/projects/{project_id}/impact-analysis`

Compute the transitive impact closure for a branch (Phase 1) plus contract /
deprecation / external-API analysis (Phase 2).

**Request body**

```json
{ "branch": "feature/checkout", "baseline": "main", "depth": 5, "page": 1, "page_size": 100 }
```

`depth` 1–10, `page_size` 10–500.

**200 response**

```json
{
  "id": "12",
  "status": "completed",
  "analysis": {
    "impacted_nodes": [
      { "source_symbol": "function:m.py:leaf", "target_symbol": "function:m.py:mid",
        "distance": 1, "confidence": 0.85, "call_frequency": 3 }
    ],
    "statistics": { "impacted_symbols_total": 2, "max_distance": 2, "...": "..." },
    "cached": false
  },
  "changed_symbols": [
    { "name": "leaf", "change_type": "modified", "file_path": "m.py",
      "old_signature": "leaf()", "new_signature": "leaf(x)" }
  ],
  "contract_analysis": [
    { "symbol": "leaf", "file_path": "m.py", "change_kind": "breaking",
      "reason": "required parameter(s) added: x", "details": { "...": "..." } }
  ],
  "deprecation_info": [],
  "external_api_calls": [
    { "file_path": "m.py", "service": "stripe", "method": "charge",
      "old_call": "stripe.charge(amount=1)", "new_call": "stripe.charge(amount=1, currency='usd')",
      "change_type": "params_changed" }
  ],
  "pagination": { "page": 1, "page_size": 100, "total": 2, "total_pages": 1, "has_next": false },
  "polling_url": null
}
```

When the impact set exceeds 5,000 nodes the response is `202` with
`status: "pending"` and `polling_url: "/api/v1/analyses/{id}/status"`.

**Errors** — `404` unknown branch/baseline/project · `422` invalid body ·
`500` git backend failure.

## GET `/v1/analyses/{analysis_id}/status`

Poll a background job. `200 { "id", "status", "result", "error_msg" }`;
`status` ∈ `pending | running | completed | failed`. `404` for an unknown id.

## POST `/v1/projects/{project_id}/branches/{branch}/test-recommendations`

**Request body**

```json
{ "baseline": "main", "confidence_threshold": 0.5, "include_regression": true, "include_external": true }
```

**200 response** — `{ "test_plan": [...], "markdown": "…", "summary": {...} }`.
Each `test_plan` item: `function_name, file_path, test_type
(direct|transitive|regression|external), distance, confidence, change_kind,
bug_count, reason, scenarios[], estimated_effort_minutes, priority`.

## GET `/v1/projects/{project_id}/branches/{branch}/export-markdown?baseline=main`

Returns the same plan as `text/markdown` with
`Content-Disposition: attachment; filename="test-plan-<branch>-<YYYYMMDD>.md"`.

## POST `/v1/projects/{project_id}/branches/{branch}/mark-bugfix`

**Request body** — `{ "is_bug_fix": true, "reason": "was a regression" }`.
Sets the flag on the latest `BranchImpactAnalysis` and, when `true`, increments
the per-function defect history for every changed symbol. `404` if no analysis
exists for that branch.

**200 response**

```json
{ "id": "12", "project_id": "p", "branch": "feature/x", "is_bug_fix": true,
  "detected_by": "manual", "defect_history_updated": ["leaf", "mid"] }
```

## POST `/v1/projects/{project_id}/environment-comparison`

**Request body** — `{ "from_env": "INT", "to_env": "PRE", "baseline": "main" }`
(env names are branch refs).

**200 response**

```json
{
  "from_env_summary": { "env": "INT", "branch": "INT", "num_changed": 2, "num_impacted": 3, "num_recommendations": 4 },
  "to_env_summary": { "env": "PRE", "...": "..." },
  "merged_test_plan": [ /* TestRecommendation[] */ ],
  "delta": { "added": [...], "removed": [...], "changed": [ { "function_name": "a", "from_confidence": 0.5, "to_confidence": 0.9 } ] },
  "risk_level": "RED",
  "risk": { "risk_level": "RED", "avg_confidence": 0.85, "breaking_count": 2, "deprecation_count": 0, "external_api_count": 1, "summary": "…" }
}
```

**Errors** — `404` unknown env branch · `422` missing `from_env`/`to_env` ·
`500` git backend failure.

# QA Oracle — Deployment Runbook

## Prerequisites

- Python 3.11+ (`backend/requirements.txt`), Node 20+ (`frontend/`).
- Git available on `PATH` (the differ shells out to it).
- Read access to the repositories being analysed, under a path in
  `CODEORACLE_ALLOWED_REPOSITORY_ROOTS`.

## Environment variables

| Var | Default | Purpose |
|---|---|---|
| `CODEORACLE_CORS_ORIGINS` | localhost:5173/5174 | comma-separated allowed origins |
| `CODEORACLE_ALLOWED_REPOSITORY_ROOTS` | *(unset)* | `os.pathsep`-separated roots. **Opt-in**: when unset (local-first default) any existing git repo path is accepted; when set, only paths under these roots are. |
| `FEATURE_QA_ORACLE_IMPACT_ANALYSIS` | `true` | gate Phase 1/2 endpoints |
| `FEATURE_QA_ORACLE_CONTRACT_ANALYSIS` | `true` | reserved (Phase 2 is folded into the impact response) |
| `FEATURE_QA_ORACLE_TEST_RECOMMENDATIONS` | `true` | gate Phase 3 endpoints |
| `FEATURE_QA_ORACLE_ENV_COMPARISON` | `true` | gate Phase 4 endpoint |
| `FEATURE_QA_ORACLE_DASHBOARD` | `true` | informational (frontend build gate) |

A flag is **off** for values `0 / false / no / off` (case-insensitive); anything
else (or unset) is **on**. Flags are read on process start — toggling one needs
a process restart (or a config-service restart), not a redeploy.

## Deploy

```bash
# backend
cd backend
python -m pip install -r requirements.txt
python -c "from app.core.database import initialize_database; initialize_database()"   # create_all + _migrate_*
uvicorn app.main:app --host 0.0.0.0 --port 8000

# frontend
cd ../frontend
npm ci
npm run build          # -> frontend/dist, serve statically
```

There is no Alembic. Schema is created by `initialize_database()` and evolved by
the `_migrate_*` helpers in `app/core/database.py` (e.g. the non-destructive
`ALTER TABLE branch_impact_analyses ADD COLUMN payload`).

## Health checks

- `GET /health` → `{ "status": "ok", "service": "CodeOracle" }`.
- Smoke: `POST /api/v1/projects/<id>/impact-analysis` with a known branch → `200`.
- Feature-flag check: set a flag off, restart, hit its endpoint → `404
  {"detail": "feature disabled"}`; set back on, restart, → `200`.

## Monitoring (targets)

| Signal | Target | Alert |
|---|---|---|
| P95 impact-analysis latency | < 2 s (cache hit < 100 ms) | > 5 s → page |
| P95 other endpoints | < 1 s | > 3 s → investigate |
| Cache hit rate | ≥ 80 % | < 50 % → investigate |
| Error rate (5xx) | < 0.1 % | > 1 % → page |
| DB query P95 | < 100 ms | > 500 ms → investigate |
| OOM | 0 | any → immediate rollback |

Emit structured JSON logs (timestamp, request id, service, operation, outcome).
INFO for endpoint calls / cache hit-miss / job transitions; DEBUG for BFS steps
and symbol extraction. Ship to the central log store; build the P95/hit-rate/
error dashboards from those + request metrics.

## Canary + rollout

1. Deploy with all `FEATURE_QA_ORACLE_*` **off**.
2. Enable `FEATURE_QA_ORACLE_IMPACT_ANALYSIS` on ~10 % of instances; watch 24–48 h
   against the targets above.
3. Healthy → enable fleet-wide. Then repeat per phase:
   `TEST_RECOMMENDATIONS` → `ENV_COMPARISON` → `DASHBOARD`.

## Rollback

- **Bad behaviour in one phase**: set that phase's flag to `false`, restart —
  its endpoints return `404`, the rest keep working. No redeploy.
- **Schema problem**: this feature only *adds* a nullable column and 4 cache
  tables; drop `branch_impact_analyses`, `symbol_changes`, `impact_nodes`,
  `test_recommendations`, `defect_history_per_function` and restart to recreate
  clean (the tables are cache/learning state, safe to drop).
- **Frontend problem**: redeploy the previous `frontend/dist` from the prior git
  tag; the "QA Oracle" toggle simply won't be present.

## Deployment checklist

- [ ] `pytest` green in `backend/`; `npm run build && npm test && npm audit`
      green in `frontend/`.
- [ ] Env vars set; flags start **off** for a fresh rollout.
- [ ] `initialize_database()` run; `/health` returns ok.
- [ ] Dashboards + alerts live.
- [ ] Rollback (flag off → 404) verified in staging.
- [ ] Post-deploy: smoke test + QA spot-check on one real branch.

# QA Oracle — End-to-End QA Report (Task 6.3)

**Status:** ⏳ Pending manual validation.

Automated coverage is complete (see below); the human parts — accuracy
spot-checks on 10 real branches, dashboard usability testing — still need to be
run by a QA engineer.

## Automated verification (done)

| Area | Evidence |
|---|---|
| Backend unit + integration | `pytest backend/` — full suite green (~290 tests) after every phase |
| BFS performance | `test_bfs_traversal_engine_service.py` — 9,330-node fan-out closure in ~1 ms (target < 2 s) |
| Pagination at scale | `test_pagination_service.py` — 100k items sliced in < 0.5 s |
| End-to-end pipeline | `test_impact_analysis_service.py`, `test_impact_analysis_phase2.py` — real git repo → snapshot → impact + contract + deprecation + external-API on a signature change |
| API contract | endpoint tests for impact / status / recommendations / export / mark-bugfix / environment-comparison, incl. 404/422/500 mapping |
| Feature flags | `test_feature_flags.py` — each phase's endpoints return 404 when its flag is off |
| Frontend | `npm run build` (tsc strict + vite) ✅, `npm test` (16 component tests) ✅, `npm audit` 0 vulns ✅ |

## Manual validation (to do)

Pick 10 diverse branches (features, hotfixes, refactors, dependency changes).
For each: run the analysis via the API/dashboard, export the markdown, then
compare against the real `git diff` and codebase knowledge.

| # | Branch | Changed files | Accuracy verdict | Notes |
|---|---|---|---|---|
| 1 | _tbd_ | | ⏳ | |
| … | | | | |
| 10 | _tbd_ | | ⏳ | |

Score each branch: are all directly changed functions found? are the impacted
functions real callers? any false negatives / false positives? are the
confidence scores sensible? **Acceptance: ≥ 90 % of impacts correct on ≥ 9/10
branches.**

### Performance benchmarks (measure on a real 10k-node graph)

| Benchmark | Target | Actual |
|---|---|---|
| Impact analysis (cold) | < 2 s | ⏳ |
| Impact analysis (cache hit) | < 100 ms | ⏳ |
| Test-recommendation generation | < 500 ms | ⏳ |
| Dashboard render (1,000 rows) | < 1 s | ⏳ |

### Usability (optional)

Have a QA engineer use the dashboard for one real PR review. Capture: is the UI
clear? are the recommendations useful? bugs?

## Known limitations to weigh during review

- Call-edge resolution is conservative (same-file → repo-wide-unique → drop):
  cross-file calls to a non-unique name yield no edge.
- Method calls resolve by trailing identifier only (`obj.method()` → `method`).
- Implementation-only changes (identical signatures) are not flagged.
- Java return-type changes are not detected by the contract classifier.
- Phase 2 detail is not stored in the cache — it is absent on a cache-hit
  response.
- Test recommendations are recomputed per request (not persisted).

## Outcome

_Pending manual validation._

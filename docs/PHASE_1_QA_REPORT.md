# Phase 1 QA Report — Code Impact Analysis

**Status:** ⏳ Pending manual validation
**Change:** `qa-oracle-code-impact-analysis` — Phase 1 (Task 1.12)

## Scope

Manual accuracy spot-check of `POST /api/v1/projects/{id}/impact-analysis` on
five real branches. Automated coverage lives in `backend/tests/` (see Task 1.11);
this report covers the parts that need human judgement.

## Method

For each branch: run the analysis via the API, export JSON + Markdown, read the
actual diff, and score:

1. Are all directly changed functions identified? (compare against the diff)
2. Are the impacted functions real callers of the changed ones?
3. Missed impacts (false negatives)?
4. False positives (marked impacted but not actually dependent)?
5. Are confidence scores sane (1.0 at distance 0, `0.85^d` decay)?

**Acceptance:** ≥ 90 % of impacts correct on ≥ 4 of 5 branches.

## Branches

| # | Branch | Changed files | Result | Notes |
|---|--------|---------------|--------|-------|
| 1 | _tbd_ | | ⏳ | |
| 2 | _tbd_ | | ⏳ | |
| 3 | _tbd_ | | ⏳ | |
| 4 | _tbd_ | | ⏳ | |
| 5 | _tbd_ | | ⏳ | |

## Known limitations to weigh during review

- Call-edge resolution is conservative: same-file first, then a **repo-wide
  unique** function name, otherwise the call is dropped. Cross-file calls to a
  non-unique name produce **no edge** (possible false negatives).
- Method calls are resolved by the **trailing identifier** only
  (`obj.method()` → `method`), so unrelated same-named methods can collide.
- Implementation-only changes (identical signature) are **not** flagged as
  changed symbols by design.

## Discrepancies

_None recorded yet._

## Outcome

_Pending._

# QA Oracle — Decision Log (ADRs)

Short architecture decision records for `qa-oracle-code-impact-analysis`.
Status of all: **Accepted**.

## ADR-1 — Cache impact analyses in the DB, not Redis-only

**Context.** Impact analyses are expensive to compute and re-requested often for
the same branch. The design sketched Redis + PostgreSQL.

**Decision.** Two tiers: a fast tier (an injected Redis-like client *if present*,
otherwise a per-process dict) plus a persistent tier — the `payload` JSON column
on `branch_impact_analyses`, with `cached_until` for TTL. No `redis` dependency
is added; the project ships without Redis.

**Consequences.** Survives restarts and warms the fast tier from the DB. A
finished async job *is* a warm cache entry (same row). Multi-instance sharing
requires an external cache/DB, which is out of scope.

## ADR-2 — Confidence = exponential decay × contract multiplier × defect boost

**Decision.** `base = 0.85^distance` (BFS). Final score
`= base × {breaking 1.0, compatible 0.9, deprecated 0.8} × (1 + 0.2·min(bugs, 5))`,
clamped to `[0, 1]`, 4 dp.

**Rationale.** Distance decay models "further away = less certain to break".
Compatible/deprecated changes are lower risk, hence a <1 multiplier. Functions
with a history of bugs are worth testing harder, hence the boost — capped so it
can't run away.

## ADR-3 — Async job queue for large graphs; threading, not Celery

**Context.** Very large impact sets would make a synchronous request slow.

**Decision.** `AsyncJobQueue` is a `threading` wrapper over a DB job record (the
`branch_impact_analyses` row). `should_run_async(nodes > 5000)` decides; the API
returns `202` + a polling URL. No Celery/Redis.

**Consequences.** Good enough for a single-process local/pilot deployment. In
practice the BFS is fast (≈1 ms for a 9k-node fan-out) so the async path rarely
triggers; it exists as a guard.

## ADR-4 — Bug-fix detection by commit keyword, with manual override

**Decision.** Scan the tip commit message for whole words
`bug|fix|hotfix|patch|repair|bugfix` (case-insensitive). A `mark-bugfix` endpoint
lets QA override either way; the override wins.

**Rationale.** Zero configuration, works across teams, and the learning signal
only needs to be roughly right — QA can correct it, and the correction is itself
a stronger signal.

## ADR-5 — Function-call edges added to the existing graph (Task 1.5a)

**Context.** The BFS needs caller→callee edges; `GraphBuilder` only had
structural edges.

**Decision.** `tree_parser` now extracts in-body call names; `graph_builder`
emits `relation="calls"` edges with conservative resolution (same-file →
repo-wide-unique → drop). No schema change (the `relation` column is free-form).

**Consequences.** Cross-file calls to a non-unique name produce no edge (possible
false negatives) — deliberately conservative to avoid false edges.

## ADR-6 — No Alembic (Task 0.1 deviation)

**Decision.** Keep the project's existing pattern: `Base.metadata.create_all()`
plus hand-written `_migrate_*` helpers in `app/core/database.py`.

**Rationale.** The whole codebase uses it; introducing Alembic for one feature
would be a larger, riskier change than the feature itself. The cache/learning
tables are safe to drop-and-recreate.

## ADR-7 — Feature flags via env vars, read at startup

**Decision.** Five `FEATURE_QA_ORACLE_*` booleans on `Settings`; a
`require_feature` FastAPI dependency returns `404` when off.

**Rationale.** Simple, per-phase kill switch with no redeploy (restart only).
Rollback for a misbehaving phase is "set the flag, restart".

## ADR-8 — Repository-path allowlist is opt-in

**Context.** Registration originally rejected any repo path outside a small
built-in allowlist (the CodeOracle checkout + `data/repos`). For a local
single-user tool that means moving your repos somewhere artificial.

**Decision.** The allowlist is enforced only when
`CODEORACLE_ALLOWED_REPOSITORY_ROOTS` is set. Unset (the default) accepts any
existing Git repo path. The "is it a git repo / does it exist" checks always run.

**Rationale.** CodeOracle is local-first, no telemetry, runs on the user's
machine against the user's repos — the allowlist adds friction with no benefit
there. Anyone running it as a shared service can still lock it down with the env
var.


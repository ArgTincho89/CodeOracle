"""TTL cache for branch impact-analysis results (QA Oracle Phase 1, Task 1.7).

Two tiers:

* **fast tier** - an injected Redis-like client (``get`` / ``setex`` / ``delete``,
  optional ``scan_iter``) when one is available, otherwise a per-instance dict.
  Survives only within the process (or Redis' own lifetime).
* **persistent tier** - the ``branch_impact_analyses`` table. The serialized
  ``ImpactAnalysis`` is stored in its ``payload`` JSON column with
  ``cached_until`` = now + ttl. Survives restarts and warms the fast tier on the
  next read.

Expiration is lazy (checked on read). ``purge_expired`` removes stale rows and is
meant to be called from a periodic job.
"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.models.qa_oracle import BranchImpactAnalysis
from app.services.bfs_traversal_engine_service import ImpactAnalysis, ImpactNode

logger = logging.getLogger(__name__)

DEFAULT_TTL_SECONDS = 3600
_KEY_PREFIX = "impact"


def _cache_key(project_id: str, branch: str, baseline: str) -> str:
    return f"{_KEY_PREFIX}:{project_id}:{branch}:{baseline}"


def _as_aware(value: datetime) -> datetime:
    """SQLite drops tzinfo on read; normalize comparisons to UTC."""
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


class CacheManager:
    """Set / get / invalidate cached :class:`ImpactAnalysis` results."""

    def __init__(self, session: Session, redis_client: Any = None) -> None:
        self.session = session
        self.redis = redis_client
        self._memory: dict[str, tuple[datetime, dict[str, Any]]] = {}

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def set_cache(
        self,
        project_id: str,
        branch: str,
        baseline: str,
        analysis: ImpactAnalysis | dict[str, Any],
        ttl: int = DEFAULT_TTL_SECONDS,
    ) -> None:
        now = datetime.now(timezone.utc)
        cached_until = now + timedelta(seconds=ttl)
        payload = _serialize(analysis)
        key = _cache_key(project_id, branch, baseline)

        self._fast_set(key, payload, ttl)
        self._persist(project_id, branch, baseline, payload, now, cached_until)

    def get_cache(
        self, project_id: str, branch: str, baseline: str
    ) -> ImpactAnalysis | None:
        key = _cache_key(project_id, branch, baseline)

        cached = self._fast_get(key)
        if cached is not None:
            return _deserialize(cached)

        row = self._row(project_id, branch, baseline)
        if row is None or not self._is_fresh(row.cached_until):
            return None

        payload = row.payload or {}
        # Warm the fast tier for subsequent hits within this process.
        remaining = int((_as_aware(row.cached_until) - datetime.now(timezone.utc)).total_seconds())
        if remaining > 0:
            self._fast_set(key, payload, remaining)
        return _deserialize(payload)

    def invalidate_cache(self, project_id: str, branch: str) -> None:
        """Drop every cached baseline for ``(project_id, branch)`` from both tiers."""
        prefix = f"{_KEY_PREFIX}:{project_id}:{branch}:"
        for key in [k for k in self._memory if k.startswith(prefix)]:
            self._memory.pop(key, None)
        self._redis_delete_prefix(prefix)

        rows = (
            self.session.query(BranchImpactAnalysis)
            .filter_by(project_id=project_id, branch=branch)
            .all()
        )
        for row in rows:
            self.session.delete(row)
        if rows:
            self.session.commit()

    def purge_expired(self) -> int:
        """Delete persisted rows whose TTL has passed. Returns the row count."""
        now = datetime.now(timezone.utc)
        rows = (
            self.session.query(BranchImpactAnalysis)
            .filter(BranchImpactAnalysis.cached_until.isnot(None))
            .all()
        )
        stale = [r for r in rows if _as_aware(r.cached_until) <= now]
        for row in stale:
            self.session.delete(row)
        if stale:
            self.session.commit()
        return len(stale)

    # ------------------------------------------------------------------
    # Fast tier
    # ------------------------------------------------------------------

    def _fast_set(self, key: str, payload: dict[str, Any], ttl: int) -> None:
        if ttl <= 0:
            return
        if self.redis is not None:
            try:
                self.redis.setex(key, ttl, json.dumps(payload))
                return
            except Exception:  # pragma: no cover - defensive; fall back to memory
                logger.warning("redis setex failed for %s; using in-memory tier", key)
        self._memory[key] = (
            datetime.now(timezone.utc) + timedelta(seconds=ttl),
            payload,
        )

    def _fast_get(self, key: str) -> dict[str, Any] | None:
        if self.redis is not None:
            try:
                raw = self.redis.get(key)
            except Exception:  # pragma: no cover - defensive
                raw = None
            if raw is not None:
                return json.loads(raw.decode() if isinstance(raw, bytes) else raw)

        entry = self._memory.get(key)
        if entry is None:
            return None
        expires_at, payload = entry
        if expires_at <= datetime.now(timezone.utc):
            self._memory.pop(key, None)
            return None
        return payload

    def _redis_delete_prefix(self, prefix: str) -> None:
        if self.redis is None:
            return
        try:
            if hasattr(self.redis, "scan_iter"):
                keys = list(self.redis.scan_iter(match=f"{prefix}*"))
                if keys:
                    self.redis.delete(*keys)
        except Exception:  # pragma: no cover - defensive
            logger.warning("redis invalidation failed for prefix %s", prefix)

    # ------------------------------------------------------------------
    # Persistent tier
    # ------------------------------------------------------------------

    def _row(
        self, project_id: str, branch: str, baseline: str
    ) -> BranchImpactAnalysis | None:
        return (
            self.session.query(BranchImpactAnalysis)
            .filter_by(project_id=project_id, branch=branch, baseline=baseline)
            .one_or_none()
        )

    def _persist(
        self,
        project_id: str,
        branch: str,
        baseline: str,
        payload: dict[str, Any],
        now: datetime,
        cached_until: datetime,
    ) -> None:
        row = self._row(project_id, branch, baseline)
        if row is None:
            row = BranchImpactAnalysis(
                project_id=project_id, branch=branch, baseline=baseline
            )
            self.session.add(row)
        row.status = "completed"
        row.error_message = None
        row.computed_at = now
        row.cached_until = cached_until
        row.payload = payload
        self.session.commit()

    @staticmethod
    def _is_fresh(cached_until: datetime | None) -> bool:
        if cached_until is None:
            return False
        return _as_aware(cached_until) > datetime.now(timezone.utc)


# ----------------------------------------------------------------------
# (De)serialization
# ----------------------------------------------------------------------

def _serialize(analysis: ImpactAnalysis | dict[str, Any]) -> dict[str, Any]:
    if isinstance(analysis, dict):
        return analysis
    return {
        "changed_symbols": list(analysis.changed_symbols),
        "impacted_nodes": [dict(node._asdict()) for node in analysis.impacted_nodes],
        "statistics": dict(analysis.statistics),
    }


def _deserialize(payload: dict[str, Any]) -> ImpactAnalysis:
    return ImpactAnalysis(
        changed_symbols=list(payload.get("changed_symbols", [])),
        impacted_nodes=[
            ImpactNode(**node) for node in payload.get("impacted_nodes", [])
        ],
        statistics=dict(payload.get("statistics", {})),
    )


__all__ = ["CacheManager", "DEFAULT_TTL_SECONDS"]

from __future__ import annotations

import fnmatch

import pytest

from app.models.qa_oracle import BranchImpactAnalysis
from app.services.bfs_traversal_engine_service import BFSTraversalEngine, ImpactAnalysis
from app.services.cache_manager_service import CacheManager

PROJECT = "proj-1"
BRANCH = "feature/checkout"
BASELINE = "main"


def _analysis() -> ImpactAnalysis:
    graph = {"f0": ["f1"], "f1": ["f2"]}
    return BFSTraversalEngine().compute_impact_closure(["f0"], graph, depth_limit=5)


class FakeRedis:
    def __init__(self) -> None:
        self.store: dict[str, str] = {}

    def setex(self, key: str, ttl: int, value: str) -> None:
        self.store[key] = value

    def get(self, key: str):
        return self.store.get(key)

    def delete(self, *keys: str) -> None:
        for key in keys:
            self.store.pop(key, None)

    def scan_iter(self, match: str | None = None):
        return [k for k in self.store if match is None or fnmatch.fnmatch(k, match)]


@pytest.fixture
def session(sqlite_session_factory):
    with sqlite_session_factory() as s:
        yield s


class TestCacheRoundTrip:
    def test_cache_hit_returns_equivalent_analysis(self, session) -> None:
        manager = CacheManager(session)
        expected = _analysis()
        manager.set_cache(PROJECT, BRANCH, BASELINE, expected)

        got = manager.get_cache(PROJECT, BRANCH, BASELINE)
        assert got == expected

    def test_cache_miss_returns_none(self, session) -> None:
        manager = CacheManager(session)
        assert manager.get_cache(PROJECT, "nope", BASELINE) is None

    def test_expired_entry_is_not_returned(self, session) -> None:
        manager = CacheManager(session)
        manager.set_cache(PROJECT, BRANCH, BASELINE, _analysis(), ttl=-1)
        assert manager.get_cache(PROJECT, BRANCH, BASELINE) is None

    def test_manual_invalidation_clears_all_baselines(self, session) -> None:
        manager = CacheManager(session)
        manager.set_cache(PROJECT, BRANCH, "main", _analysis())
        manager.set_cache(PROJECT, BRANCH, "develop", _analysis())

        manager.invalidate_cache(PROJECT, BRANCH)

        assert manager.get_cache(PROJECT, BRANCH, "main") is None
        assert manager.get_cache(PROJECT, BRANCH, "develop") is None
        assert (
            session.query(BranchImpactAnalysis)
            .filter_by(project_id=PROJECT, branch=BRANCH)
            .count()
            == 0
        )

    def test_survives_a_fresh_manager_via_the_persistent_tier(self, session) -> None:
        writer = CacheManager(session)
        expected = _analysis()
        writer.set_cache(PROJECT, BRANCH, BASELINE, expected)

        reader = CacheManager(session)  # cold in-memory tier
        assert reader.get_cache(PROJECT, BRANCH, BASELINE) == expected

    def test_purge_expired_removes_only_stale_rows(self, session) -> None:
        manager = CacheManager(session)
        manager.set_cache(PROJECT, "fresh", BASELINE, _analysis(), ttl=3600)
        manager.set_cache(PROJECT, "stale", BASELINE, _analysis(), ttl=-1)

        purged = manager.purge_expired()

        assert purged == 1
        assert manager.get_cache(PROJECT, "fresh", BASELINE) is not None
        assert (
            session.query(BranchImpactAnalysis).filter_by(branch="stale").count() == 0
        )


class TestRedisFastTier:
    def test_redis_is_used_when_provided(self, session) -> None:
        redis = FakeRedis()
        manager = CacheManager(session, redis_client=redis)
        expected = _analysis()

        manager.set_cache(PROJECT, BRANCH, BASELINE, expected)
        assert f"impact:{PROJECT}:{BRANCH}:{BASELINE}" in redis.store

        # A fresh manager sharing the same Redis reads from the fast tier.
        other = CacheManager(session, redis_client=redis)
        assert other.get_cache(PROJECT, BRANCH, BASELINE) == expected

    def test_redis_invalidation_removes_keys(self, session) -> None:
        redis = FakeRedis()
        manager = CacheManager(session, redis_client=redis)
        manager.set_cache(PROJECT, BRANCH, "main", _analysis())
        manager.set_cache(PROJECT, BRANCH, "develop", _analysis())

        manager.invalidate_cache(PROJECT, BRANCH)

        assert redis.store == {}

    def test_falls_back_to_memory_when_no_redis(self, session) -> None:
        manager = CacheManager(session, redis_client=None)
        manager.set_cache(PROJECT, BRANCH, BASELINE, _analysis())
        assert f"impact:{PROJECT}:{BRANCH}:{BASELINE}" in manager._memory

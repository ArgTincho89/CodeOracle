from __future__ import annotations

from app.services.external_api_change_detector_service import ExternalAPIChangeDetector


def _e() -> ExternalAPIChangeDetector:
    return ExternalAPIChangeDetector()


def test_stripe_call_params_changed() -> None:
    old = "def pay():\n    return stripe.charge(amount=100)\n"
    new = "def pay():\n    return stripe.charge(amount=100, currency='usd')\n"
    changes = _e().detect_external_changes(old, new, None, None)
    assert any(
        c["service"] == "stripe" and c["change_type"] == "params_changed"
        for c in changes
    )


def test_method_changed_shows_removed_and_added() -> None:
    old = "def read():\n    return redis.get('k')\n"
    new = "def read():\n    return redis.mget('k1', 'k2')\n"
    changes = _e().detect_external_changes(old, new, None, None)
    kinds = {(c["method"], c["change_type"]) for c in changes}
    assert ("get", "removed") in kinds
    assert ("mget", "added") in kinds


def test_connection_params_changed() -> None:
    old = "conn = redis.connect(host='a')\n"
    new = "conn = redis.connect(host='a', port=6379)\n"
    changes = _e().detect_external_changes(old, new, None, None)
    assert changes and changes[0]["change_type"] == "params_changed"


def test_new_external_call_added() -> None:
    old = "def f():\n    return 1\n"
    new = "def f():\n    return github.get_repo('org/repo')\n"
    changes = _e().detect_external_changes(old, new, None, None)
    assert any(
        c["service"] == "github" and c["change_type"] == "added" for c in changes
    )


def test_no_external_calls_returns_empty() -> None:
    assert _e().detect_external_changes("a = 1", "a = 2", None, None) == []


def test_unknown_library_is_ignored() -> None:
    changes = _e().detect_external_changes(
        "myhelper.do(1)", "myhelper.do(1, 2)", None, None
    )
    assert changes == []

from __future__ import annotations

from app.services.bug_fix_detector_service import BugFixDetector


def test_fix_keyword_detected():
    result = BugFixDetector.detect_bug_fix("fix: payment processing bug")
    assert result["is_bug_fix"] is True
    assert result["detected_by"] == "auto"
    assert "fix" in result["keywords_found"]
    assert "bug" in result["keywords_found"]


def test_non_bugfix_message():
    result = BugFixDetector.detect_bug_fix("refactor: internal structure")
    assert result["is_bug_fix"] is False
    assert result["keywords_found"] == []


def test_hotfix_keyword():
    result = BugFixDetector.detect_bug_fix("hotfix for critical stripe timeout")
    assert result["is_bug_fix"] is True
    assert result["keywords_found"] == ["hotfix"]


def test_manual_override_true():
    result = BugFixDetector.detect_bug_fix("chore: whatever", manual_override=True)
    assert result == {"is_bug_fix": True, "detected_by": "manual", "keywords_found": []}


def test_manual_override_false_beats_keywords():
    result = BugFixDetector.detect_bug_fix("fix the bug", manual_override=False)
    assert result["is_bug_fix"] is False
    assert result["detected_by"] == "manual"


def test_empty_message():
    assert BugFixDetector.detect_bug_fix("")["is_bug_fix"] is False
    assert BugFixDetector.detect_bug_fix(None)["is_bug_fix"] is False


def test_keyword_must_be_whole_word():
    # "prefix" / "suffix" contain "fix" but should not match
    result = BugFixDetector.detect_bug_fix("add prefix and suffix handling")
    assert result["is_bug_fix"] is False

#!/usr/bin/env python3
"""Decision tests for scan_issues.py and issue_common.py. No network, no gh calls."""

import datetime as dt
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import issue_common as common  # noqa: E402
import scan_issues as scan  # noqa: E402


def raw_issue(**kw):
    data = {
        "number": 10,
        "title": "[Bug] something broke",
        "body": "### RAGFlow version\n\n0.27.2\n\nsteps...",
        "state": "open",
        "user": {"login": "alice"},
        "created_at": "2026-01-01T00:00:00Z",
        "updated_at": "2026-12-29T00:00:00Z",
        "html_url": "https://github.com/o/r/issues/10",
        "labels": [{"name": "bug"}],
        "comments": 3,
        "reactions": {"total_count": 5},
    }
    data.update(kw)
    return data


def test_issue_kind():
    assert common.issue_kind("[Bug] crash") == "bug"
    assert common.issue_kind("bug: [BUG] crash") == "bug"
    assert common.issue_kind("[Question] how do I") == "question"
    assert common.issue_kind("Feature Request: add X") == "feature"
    assert common.issue_kind("feature request - add X") == "feature"
    assert common.issue_kind("Other things") == "other"
    assert common.issue_kind(None) == "other"


def test_structured_version_field():
    mentions = common.extract_versions("[Bug] x", "### RAGFlow version\n\nv.0.17.2\n")
    assert [m["token"] for m in mentions] == ["v.0.17.2"]
    assert mentions[0]["in_version_field"] is True
    assert common.reported_versions(mentions) == ["v.0.17.2"]


def test_inline_version_field():
    mentions = common.extract_versions("x", "**RAGFlow Version**: 0.26.4-slim\n")
    assert mentions[0]["token"] == "0.26.4-slim"
    assert mentions[0]["in_version_field"] is True
    assert common.version_bucket(mentions[0]["token"]) == "0.26.x"


def test_version_body_context_and_other_components():
    mentions = common.extract_versions("[Bug] crash", "Using RAGFlow 0.17.2 on docker it crashes")
    assert common.reported_versions(mentions) == ["0.17.2"]
    assert mentions[0]["context_has_keyword"] is True

    other = common.extract_versions("[Bug] crash", "dependency pdf_oxide v0.3.78 failed")
    assert common.reported_versions(other) == []
    assert other and other[0]["context_has_keyword"] is False

    mixed = common.extract_versions("[Bug] x", "RAGFlow v0.27.2 & v1.0.0rc1")
    assert common.reported_versions(mixed) == ["v0.27.2"]

    decimals = common.extract_versions("[Bug] x", "RAGFlow version 0.553 score 0.033 in Ollama 0.40.16")
    assert common.reported_versions(decimals) == []


def test_keyword_occurrence_wins_over_earlier_bare_mention():
    body = "0.27.2 saw it. Later: RAGFlow version 0.27.2 on docker."
    mentions = common.extract_versions("", body)
    assert len(mentions) == 1
    assert mentions[0]["context_has_keyword"] is True
    assert common.reported_versions(mentions) == ["0.27.2"]


def test_later_keyword_occurrence_wins_over_earlier_bare_mention():
    body = "title 0.27.2 then later running RAGFlow 0.27.2"
    mentions = common.extract_versions("", body)
    assert len(mentions) == 1
    assert mentions[0]["context_has_keyword"] is True


def test_version_buckets():
    assert common.version_bucket("v.0.8") == "0.8–0.19"
    assert common.version_bucket("v0.18.0-slim") == "0.8–0.19"
    assert common.version_bucket("v.0.19.1") == "0.8–0.19"
    assert common.version_bucket("0.20.3") == "0.20–0.25"
    assert common.version_bucket("v0.25.6") == "0.20–0.25"
    assert common.version_bucket("0.26.4") == "0.26.x"
    assert common.version_bucket("v0.27.2") == "0.27.x"
    assert common.version_bucket("0.28.1") == "0.28.x"
    assert common.version_bucket("weird") == "unknown"


def test_subtract_months_and_parse_time():
    day = dt.datetime(2026, 12, 30, 7, 36, tzinfo=dt.timezone.utc)
    assert common.subtract_months(day, 6) == dt.datetime(2026, 6, 30, 7, 36, tzinfo=dt.timezone.utc)
    assert common.subtract_months(dt.datetime(2026, 3, 31, tzinfo=dt.timezone.utc), 1).day == 28
    assert common.subtract_months(dt.datetime(2026, 1, 31, tzinfo=dt.timezone.utc), 1) == dt.datetime(2025, 12, 31, tzinfo=dt.timezone.utc)
    assert common.parse_time("2026-12-30T07:36:00Z") == day
    assert common.parse_time("bad") is None


def test_normalize_issue_inactive_window():
    now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
    recent = scan.normalize_issue(raw_issue(updated_at="2026-12-29T00:00:00Z"), now=now, inactive_months=6)
    assert recent["kind"] == "bug"
    assert recent["inactive"] is False
    assert recent["has_under_1_version"] is True
    assert recent["reported_versions"] == ["0.27.2"]
    assert recent["author"] == "alice"
    assert recent["comments_count"] == 3
    assert recent["reactions_total"] == 5

    old = scan.normalize_issue(raw_issue(updated_at="2026-06-29T23:59:59Z"), now=now, inactive_months=6)
    assert old["inactive"] is True

    boundary = scan.normalize_issue(raw_issue(updated_at="2026-06-30T00:00:00Z"), now=now, inactive_months=6)
    assert boundary["inactive"] is False


def test_normalize_issue_accepts_gh_list_shape():
    item = {
        "number": 2,
        "title": "Feature Request: x",
        "body": "RAGFlow 1.0.0",
        "state": "OPEN",
        "author": {"login": "bob"},
        "createdAt": "2026-01-01T00:00:00Z",
        "updatedAt": "2026-01-02T00:00:00Z",
        "url": "https://example/2",
        "labels": ["enhancement"],
        "comments": [{"body": "a"}, {"body": "b"}],
    }
    issue = scan.normalize_issue(item)
    assert issue["kind"] == "feature"
    assert issue["comments_count"] == 2
    assert issue["labels"] == ["enhancement"]
    assert issue["has_under_1_version"] is False
    assert issue["inactive"] is None


def test_summarize_and_build_report():
    raw = [
        raw_issue(number=1, title="[Bug] a", updated_at="2026-01-01T00:00:00Z"),
        raw_issue(number=2, title="Feature Request: b", updated_at="2026-12-01T00:00:00Z"),
        raw_issue(number=3, title="[Question] c", updated_at="2026-12-01T00:00:00Z"),
    ]
    now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
    report = scan.build_report(raw, "o/r", now=now, inactive_months=6)
    assert report["total"] == 3
    assert report["counts"] == {"bug": 1, "question": 1, "feature": 1, "other": 0}
    assert report["cutoff"] == "2026-06-30T00:00:00Z"
    assert [i["number"] for i in report["issues"]] == [1, 2, 3]

    bugs = scan.build_report(raw, "o/r", kind="bug", now=now, inactive_months=6)
    assert [i["number"] for i in bugs["issues"]] == [1]
    assert bugs["shown"] == 1

    text = scan.render_text(bugs)
    assert "inactive cutoff: 2026-06-30T00:00:00Z" in text
    assert "#1 [bug]" in text and "inactive=yes" in text


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")

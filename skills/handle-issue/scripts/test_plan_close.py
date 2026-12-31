#!/usr/bin/env python3
"""Decision tests for plan_close.py. No network, no gh calls."""

import datetime as dt
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import plan_close as pc  # noqa: E402


def scan_issue(number, title, kind, versions, inactive=False):
    mentions = [
        {"token": token, "under_1": True, "in_version_field": True,
         "context_has_keyword": True, "context": token}
        for token in versions
    ]
    return {
        "number": number,
        "title": title,
        "kind": kind,
        "url": f"https://github.com/o/r/issues/{number}",
        "reported_versions": versions,
        "version_mentions": mentions,
        "has_under_1_version": bool(versions),
        "inactive": inactive,
    }


def make_scan():
    return {
        "repo": "o/r",
        "issues": [
            scan_issue(1, "Feature Request: old", "feature", ["0.26.4"], inactive=True),
            scan_issue(2, "Feature Request: new", "feature", ["0.26.4"], inactive=False),
            scan_issue(3, "[Bug] old", "bug", ["v0.17.2"], inactive=False),
            scan_issue(4, "[Bug] old 27", "bug", ["v0.27.2"], inactive=False),
            scan_issue(5, "[Bug] recent", "bug", [], inactive=False),
        ],
    }


def test_select_under_1_and_stale_feature():
    scan = make_scan()
    assert [i["number"] for i in pc.select_issues(scan, criterion="under-1")] == [1, 2, 3, 4]
    assert [i["number"] for i in pc.select_issues(scan, criterion="stale-feature")] == [1]
    assert [i["number"] for i in pc.select_issues(scan, numbers=[4, 3, 4])] == [3, 4]
    assert [i["number"] for i in pc.select_issues(scan, criterion="under-1", numbers=[4])] == [4]
    try:
        pc.select_issues(scan, criterion="under-1", numbers=[999])
    except ValueError as exc:
        assert "not present" in str(exc)
    else:
        raise AssertionError("expected unknown issue error")


def test_stale_feature_requires_inactivity_flag():
    scan = make_scan()
    for issue in scan["issues"]:
        issue["inactive"] = None
    try:
        pc.select_issues(scan, criterion="stale-feature")
    except ValueError as exc:
        assert "inactive-months" in str(exc)
    else:
        raise AssertionError("expected inactive-months error")


def test_build_plan_template_and_digest():
    scan = make_scan()
    selected = pc.select_issues(scan, criterion="under-1", numbers=[3, 4])
    now = dt.datetime(2026, 12, 30, tzinfo=dt.timezone.utc)
    plan = pc.build_plan(
        scan, selected,
        reason="completed",
        comment_template="Reported on RAGFlow {version} (<1.0).",
        criterion="under-1", now=now,
    )
    assert [item["number"] for item in plan["issues"]] == [3, 4]
    assert plan["issues"][0]["comment"] == "Reported on RAGFlow v0.17.2 (<1.0)."
    assert plan["issues"][0]["version_bucket"] == "0.8–0.19"
    assert plan["issues"][1]["version_bucket"] == "0.27.x"
    assert len(plan["digest"]) == 64
    assert plan["created_at"] == "2026-12-30T00:00:00Z"

    same = pc.build_plan(scan, selected, reason="completed",
                         comment_template="Reported on RAGFlow {version} (<1.0).")
    assert same["digest"] == plan["digest"]
    different_reason = pc.build_plan(scan, selected, reason="not planned")
    assert different_reason["digest"] != plan["digest"]
    different_comment = pc.build_plan(scan, selected, reason="completed",
                                      comment_template="Different {version}")
    assert different_comment["digest"] != plan["digest"]

    markdown = pc.render_markdown_plan(plan)
    assert "Plan digest" in markdown
    assert "## 0.8–0.19 (1)" in markdown and "- #3 [v0.17.2] [Bug] old" in markdown
    assert "## 0.27.x (1)" in markdown
    assert "Example comment: Reported on RAGFlow v0.17.2 (<1.0)." in markdown


def test_per_issue_comments_override_template():
    scan = make_scan()
    selected = pc.select_issues(scan, numbers=[3, 4])
    plan = pc.build_plan(
        scan, selected, reason="completed",
        comment_template="template {version}",
        comments={3: "Specific answer for #3"},
    )
    assert plan["issues"][0]["comment"] == "Specific answer for #3"
    assert plan["issues"][1]["comment"] == "template v0.27.2"
    only_comments = pc.build_plan(scan, selected, reason="completed", comments={3: "a", 4: "b"})
    markdown = pc.render_markdown_plan(only_comments)
    assert "Comments: per-issue" in markdown


def test_apply_requires_matching_digest():
    scan = make_scan()
    plan = pc.build_plan(scan, pc.select_issues(scan, criterion="under-1", numbers=[3]),
                         reason="completed")
    try:
        pc.apply_plan(plan, "0" * 64, runner=lambda args: (0, "{}", ""))
    except ValueError as exc:
        assert "digest mismatch" in str(exc)
    else:
        raise AssertionError("expected digest mismatch")


class FakeGh:
    def __init__(self, initial, fail=None, verify_fail_numbers=()):
        self.states = dict(initial)
        self.calls = []
        self.fail = fail or {}
        self.verify_fail = set(verify_fail_numbers)
        self.close_attempts = {}

    def __call__(self, args):
        self.calls.append(list(args))
        number = int(args[2])
        if args[:2] == ["issue", "view"]:
            if self.states.get(number) is None:
                return 1, "", "not found"
            return 0, json.dumps({
                "number": number,
                "state": self.states[number],
                "stateReason": "COMPLETED" if self.states[number] == "CLOSED" else None,
            }), ""
        assert args[:2] == ["issue", "close"], args
        attempt = self.close_attempts.get(number, 0) + 1
        self.close_attempts[number] = attempt
        rule = self.fail.get(number)
        if rule and attempt <= rule:
            return 1, "", "GraphQL: was submitted too quickly (addComment)"
        self.states[number] = "CLOSED"
        return 0, "", ""


def test_apply_serial_retry_skip_and_verify():
    scan = make_scan()
    plan = pc.build_plan(scan, pc.select_issues(scan, numbers=[3, 4, 5]),
                         reason="not planned",
                         comment_template="Closing as old {version}")
    fake = FakeGh({3: "OPEN", 4: "OPEN", 5: "CLOSED"}, fail={4: 1})
    sleeps = []
    summary = pc.apply_plan(
        plan, plan["digest"], runner=fake, sleep_fn=sleeps.append,
        sleep=2.0, retry_sleep=5.0, max_attempts=3,
    )
    assert summary["closed"] == [3, 4]
    assert summary["skipped"] == [5]
    assert summary["failed"] == []
    assert fake.close_attempts == {3: 1, 4: 2}
    # 5 is already closed: no close call or duplicate comment.
    close_calls = [c for c in fake.calls if c[:2] == ["issue", "close"]]
    assert [int(c[2]) for c in close_calls] == [3, 4, 4]
    assert "--reason" in close_calls[0]
    assert close_calls[0][close_calls[0].index("--reason") + 1] == "not planned"
    assert close_calls[0][close_calls[0].index("--comment") + 1] == "Closing as old v0.17.2"
    assert 5.0 in sleeps  # retry backoff for issue 4
    assert sleeps.count(2.0) == 2  # sleep between issues (3 -> 4 -> 5)
    assert all(r["status"] != "failed" for r in summary["results"])


def test_apply_exhausted_retries_and_state_check_failure():
    scan = make_scan()
    plan = pc.build_plan(scan, pc.select_issues(scan, criterion="under-1", numbers=[3, 4]),
                         reason="completed")
    fake = FakeGh({3: "OPEN", 4: None}, fail={3: 5})
    sleeps = []
    summary = pc.apply_plan(
        plan, plan["digest"], runner=fake, sleep_fn=sleeps.append,
        sleep=2.0, retry_sleep=5.0, max_attempts=3,
    )
    assert summary["failed"] == [3, 4]
    results = {r["number"]: r for r in summary["results"]}
    assert results[3]["attempts"] == 3
    assert "too quickly" in results[3]["error"]
    assert results[4]["attempts"] == 0
    assert "state check failed" in results[4]["error"]
    assert sleeps.count(5.0) == 2


def test_cli_plan_writes_files():
    scan = make_scan()
    with tempfile.TemporaryDirectory() as tmp:
        scan_path = os.path.join(tmp, "scan.json")
        plan_path = os.path.join(tmp, "plan.json")
        md_path = os.path.join(tmp, "plan.md")
        with open(scan_path, "w", encoding="utf-8") as handle:
            json.dump(scan, handle)
        rc = pc.main([
            "plan", "--scan", scan_path, "--criterion", "stale-feature",
            "--reason", "not planned", "--output", plan_path, "--markdown", md_path,
        ])
        assert rc == 0
        plan = json.load(open(plan_path, encoding="utf-8"))
        assert [i["number"] for i in plan["issues"]] == [1]
        assert plan["reason"] == "not planned"
        assert "Reason: `not planned`" in open(md_path, encoding="utf-8").read()


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")

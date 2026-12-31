#!/usr/bin/env python3
"""Tests for linked_prs.py link parsing. No network, no gh calls."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import linked_prs as links  # noqa: E402


def pr_node(number, state="OPEN", merged=False, repo="o/r", author="alice", body="body"):
    return {
        "number": number,
        "state": state,
        "merged": merged,
        "mergedAt": "2026-01-01T00:00:00Z" if merged else None,
        "title": f"PR {number}",
        "url": f"https://github.com/{repo}/pull/{number}",
        "body": body,
        "author": {"login": author},
        "headRefName": f"branch-{number}",
        "baseRefName": "main",
        "repository": {"nameWithOwner": repo},
    }


def cross_node(number, typename="PullRequest", repo="o/r", body="Refs #1", actor="bob"):
    source = {"__typename": typename}
    if typename == "PullRequest":
        source.update(pr_node(number, repo=repo, body=body))
    return {
        "__typename": "CrossReferencedEvent",
        "createdAt": "2026-02-01T00:00:00Z",
        "actor": {"login": actor},
        "source": source,
    }


def test_link_union_and_dedup():
    result = links.parse_issue_link(
        1,
        [pr_node(10, state="MERGED", merged=True, body="Fixes #1"), pr_node(11)],
        [cross_node(10, body="Fixes #1"), cross_node(12, actor="carol"), cross_node(13, typename="Issue")],
        "o/r",
    )
    assert result["issue"] == 1
    assert result["has_linked_pr"] is True
    assert result["has_same_repo_pr"] is True
    assert [pr["number"] for pr in result["prs"]] == [10, 11, 12]
    ten = result["prs"][0]
    assert ten["sources"] == ["closed_by", "cross_referenced"]
    assert ten["merged"] is True
    assert ten["state"] == "merged"
    assert ten["closes_issue"] is True
    assert ten["cross_ref_events"] == [{
        "created_at": "2026-02-01T00:00:00Z", "actor": "bob",
    }]
    twelve = result["prs"][2]
    assert twelve["sources"] == ["cross_referenced"]
    assert twelve["author"] == "alice"
    assert twelve["closes_issue"] is False
    assert len(result["cross_ref_events"]) == 2


def test_no_links():
    result = links.parse_issue_link(2, [], [cross_node(20, typename="Issue")], "o/r")
    assert result["prs"] == []
    assert result["has_linked_pr"] is False
    assert result["has_same_repo_pr"] is False
    assert result["error"] is None


def test_closes_issue_requires_closing_keyword():
    result = links.parse_issue_link(
        1,
        [],
        [
            cross_node(10, body="Fixes #1"),
            cross_node(11, body="Refs #1 only"),
            cross_node(12, body="Closes o/r#1"),
            cross_node(13, body="Fixes #10"),
        ],
        "o/r",
    )
    closes = {pr["number"]: pr["closes_issue"] for pr in result["prs"]}
    assert closes == {10: True, 11: False, 12: True, 13: False}


def test_cross_repo_flagged():
    result = links.parse_issue_link(3, [], [cross_node(30, repo="other/repo")], "o/r")
    assert result["has_linked_pr"] is True
    assert result["has_same_repo_pr"] is False
    assert result["prs"][0]["same_repo"] is False
    assert result["prs"][0]["repository"] == "other/repo"


def test_parse_issue_numbers():
    assert links.parse_issue_numbers(["1,2", "#3 4", "2"]) == [1, 2, 3, 4]
    try:
        links.parse_issue_numbers(["abc"])
    except ValueError:
        pass
    else:
        raise AssertionError("expected ValueError")


def test_render_text():
    data = {
        "issues": [
            {
                "issue": 1, "error": None,
                "prs": [
                    {"number": 10, "state": "open", "merged": False, "author": "alice",
                     "sources": ["closed_by"], "same_repo": True, "repository": "o/r"},
                ],
            },
            {"issue": 2, "error": None, "prs": []},
            {"issue": 3, "error": "boom", "prs": []},
        ],
        "errors": [{"issue": 3, "error": "boom"}],
    }
    text = links.render_text(data)
    assert "#1 linked=1" in text and "#10 open by alice" in text
    assert "#2 no linked PRs" in text
    assert "#3 ERROR: boom" in text
    assert "ERRORS: 1" in text


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")

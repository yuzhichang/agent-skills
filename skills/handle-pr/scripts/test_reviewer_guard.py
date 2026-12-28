#!/usr/bin/env python3
"""Unit tests for reviewer_guard.py policy decisions (no subprocess calls)."""

import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import reviewer_guard as g  # noqa: E402


def allowed(name, argv):
    try:
        g.allow_argv(name, argv)
        return True
    except g.Denied:
        return False


cases = [
    ("git read-only diff", "git", ["-C", "/tree", "diff", "a..b"], True),
    ("git log -c safe color", "git", ["-c", "color.ui=false", "log", "-1"], True),
    ("git push denied", "git", ["push", "origin", "main"], False),
    ("git commit denied", "git", ["commit", "-m", "x"], False),
    ("git fetch origin allowed", "git", ["fetch", "origin", "main"], True),
    ("git fetch explicit refspec", "git", ["fetch", "origin", "main:refs/heads/x"], False),
    ("ocr git fetch url allowed", "git", [
        "--no-pager", "fetch", "--no-tags", "--no-write-fetch-head",
        "https://github.com/o/r.git", "abc123", "refs/pull/1/head"], True),
    ("git branch delete denied", "git", ["branch", "-D", "feature"], False),
    ("git branch list allowed", "git", ["branch", "--list"], True),
    ("git config injection denied", "git", ["-c", "alias.x=!sh", "x"], False),
    ("git hash-object write denied", "git", ["hash-object", "-w", "file"], False),
    ("gh api GET allowed", "gh", ["api", "repos/o/r/pulls/1"], True),
    ("gh api paginated GET allowed", "gh", ["api", "--paginate", "repos/o/r/issues/1/comments"], True),
    ("gh api arbitrary POST denied", "gh", ["api", "repos/o/r/issues/1", "-X", "POST"], False),
    ("gh api review POST allowed",
     "gh", ["api", "repos/o/r/pulls/1/reviews", "-X", "POST", "-f", "event=COMMENT", "-F", "body=@review.md"], True),
    ("gh api comment POST allowed",
     "gh", ["api", "repos/o/r/issues/1/comments", "-X", "POST", "-F", "body=@close.md"], True),
    ("gh api POST via fields defaults POST",
     "gh", ["api", "repos/o/r/pulls/1/reviews", "-f", "event=APPROVE"], True),
    ("gh api field POST arbitrary denied",
     "gh", ["api", "repos/o/r/merges", "-f", "base=main"], False),
    ("gh api DELETE denied", "gh", ["api", "repos/o/r/issues/1", "-X", "DELETE"], False),
    ("gh graphql query allowed", "gh", ["api", "graphql", "-f", "query={viewer{login}}"], True),
    ("gh graphql mutation denied",
     "gh", ["api", "graphql", "-f", "query=mutation { addLabelToLabelable }"], False),
    ("gh pr edit ci allowed",
     "gh", ["pr", "edit", "12", "--repo", "o/r", "--add-label", "ci"], True),
    ("gh pr edit other label denied",
     "gh", ["pr", "edit", "12", "--repo", "o/r", "--add-label", "merge_oss_ci"], False),
    ("gh pr edit title denied",
     "gh", ["pr", "edit", "12", "--repo", "o/r", "--title", "x"], False),
    ("gh pr close allowed", "gh", ["pr", "close", "12", "--repo", "o/r"], True),
    ("gh pr close delete branch denied",
     "gh", ["pr", "close", "12", "--repo", "o/r", "--delete-branch"], False),
    ("gh pr merge denied", "gh", ["pr", "merge", "12", "--repo", "o/r"], False),
    ("gh pr view allowed", "gh", ["pr", "view", "12", "--json", "state"], True),
    ("gh auth token denied", "gh", ["auth", "token"], False),
    ("gh issue comment denied", "gh", ["issue", "comment", "12", "--body", "hi"], False),
]

failed = 0
for name, tool, argv, expect in cases:
    got = allowed(tool, argv)
    ok = got == expect
    failed += 0 if ok else 1
    print(("PASS " if ok else "FAIL ") + name)
print(f"\n{len(cases) - failed}/{len(cases)} passed")
sys.exit(1 if failed else 0)

#!/usr/bin/env python3
"""Unit tests for screen_ci_failed.py. No network, no gh calls.

    python3 scripts/test_screen_ci_failed.py
"""

import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import screen_ci_failed as ci  # noqa: E402
import screen_common as common  # noqa: E402

IGNORE = re.compile(common.DEFAULT_IGNORE_CHECK)
results = []


def check(name, ok, detail=""):
    print(("PASS " if ok else "FAIL ") + name + detail)
    results.append(ok)


def checkrun(name, conclusion="FAILURE", status="COMPLETED", started="2026-01-01T00:00:00Z",
             completed="2026-01-01T00:01:00Z", url="https://github.com/o/r/actions/runs/10/job/20",
             app="github-actions", sid=1):
    return {
        "__typename": "CheckRun",
        "name": name,
        "conclusion": conclusion,
        "status": status,
        "startedAt": started,
        "completedAt": completed,
        "detailsUrl": url,
        "databaseId": sid,
        "checkSuite": {"app": {"slug": app}},
    }


def status_ctx(context, state, updated="2026-01-01T00:00:00Z"):
    return {
        "__typename": "StatusContext",
        "context": context,
        "state": state,
        "targetUrl": "https://ci.example/job",
        "updatedAt": updated,
    }


def rollup(*nodes):
    return {"contexts": {"nodes": list(nodes), "totalCount": len(nodes)}}


def graphql_pr(number=1, nodes=(), **kw):
    data = {
        "number": number,
        "title": "t",
        "url": f"https://github.com/o/r/pull/{number}",
        "isDraft": False,
        "updatedAt": "2026-01-01T00:00:00Z",
        "author": {"login": "author"},
        "headRefOid": "h1",
        "baseRefOid": "b1",
        "baseRefName": "main",
        "statusCheckRollup": rollup(*nodes),
    }
    data.update(kw)
    return data


# A PR with a failing check is emitted with run/job ids.
entry, reason = ci.summarize_pr(graphql_pr(nodes=[checkrun("tests")]), IGNORE)
check("failing check emits the PR", entry is not None, f" reason={reason}")
if entry:
    fc = entry["failed_checks"][0]
    check("failing check records run and job ids",
          fc["run_id"] == 10 and fc["job_id"] == 20 and fc["name"] == "tests")
    check("failing check is not yet marked retried", fc["run_attempt"] is None and fc["retried"] is None)
    check("failed count is reported", entry["checks"]["failed"] == 1 and entry["checks"]["passed"] == 0)

# Failed checks expose when the failure completed, for downstream timing.
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[checkrun("tests", completed="2026-01-03T04:05:06Z")]), IGNORE)
check("failing check records completed_at",
      entry is not None and entry["failed_checks"][0]["completed_at"] == "2026-01-03T04:05:06Z")
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[status_ctx("buildkite", "FAILURE", updated="2026-01-04T00:00:00Z")]), IGNORE)
check("legacy status failure records completed_at",
      entry is not None and entry["failed_checks"][0]["completed_at"] == "2026-01-04T00:00:00Z")

# Pending checks do not make the PR failing, and a PR with a pending check is
# skipped even when another check already failed.
entry, reason = ci.summarize_pr(
    graphql_pr(nodes=[checkrun("tests", conclusion=None, status="IN_PROGRESS")]), IGNORE)
check("pending check does not select the PR", entry is None, f" reason={reason}")
entry, reason = ci.summarize_pr(
    graphql_pr(nodes=[
        checkrun("tests", conclusion="FAILURE"),
        checkrun("lint", conclusion=None, status="IN_PROGRESS"),
    ]),
    IGNORE,
)
check("pending check skips a PR that also has a failure",
      entry is None and reason == "pending check", f" reason={reason}")

# Latest run per (app, name) wins: a newer success hides an older failure.
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[
        checkrun("tests", conclusion="FAILURE", started="2026-01-01T00:00:00Z"),
        checkrun("tests", conclusion="SUCCESS", started="2026-01-02T00:00:00Z"),
    ]),
    IGNORE,
)
check("superseded failure is ignored", entry is None)
# ... and a newer failure wins over an older success.
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[
        checkrun("tests", conclusion="SUCCESS", started="2026-01-01T00:00:00Z"),
        checkrun("tests", conclusion="FAILURE", started="2026-01-02T00:00:00Z"),
    ]),
    IGNORE,
)
check("latest failure is selected", entry is not None and entry["checks"]["failed"] == 1)
# Same name under different apps remains distinct.
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[
        checkrun("tests", conclusion="SUCCESS", app="other-app"),
        checkrun("tests", conclusion="FAILURE", app="github-actions"),
    ]),
    IGNORE,
)
check("same check name from another app is distinct", entry is not None)

# CodeRabbit and other ignored checks never fail the PR.
entry, _ = ci.summarize_pr(graphql_pr(nodes=[checkrun("CodeRabbit", conclusion="FAILURE")]), IGNORE)
check("ignored check does not select the PR", entry is None)

# Legacy status contexts behave like checks.
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[status_ctx("buildkite", "FAILURE")]), IGNORE)
check("legacy status failure is selected",
      entry is not None and entry["failed_checks"][0]["run_id"] is None)
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[status_ctx("buildkite", "PENDING")]), IGNORE)
check("legacy pending status does not select the PR", entry is None)
entry, _ = ci.summarize_pr(graphql_pr(nodes=[status_ctx("buildkite", "FAILURE")]), IGNORE)
check("legacy status failure has kind status-context",
      entry is not None and entry["failed_checks"][0]["kind"] == "status-context")
entry, _ = ci.summarize_pr(graphql_pr(nodes=[checkrun("tests")]), IGNORE)
check("check-run failure has kind check-run",
      entry is not None and entry["failed_checks"][0]["kind"] == "check-run")

# Multiple failed checks are listed in name order and share one run id cleanly.
entry, _ = ci.summarize_pr(
    graphql_pr(nodes=[
        checkrun("z-check", url="https://github.com/o/r/actions/runs/10/job/21"),
        checkrun("a-check", url="https://github.com/o/r/actions/runs/10/job/22"),
    ]),
    IGNORE,
)
names = [fc["name"] for fc in entry["failed_checks"]] if entry else []
check("failed checks are sorted by name", names == ["a-check", "z-check"])

# Enrichment attaches run_attempt and marks retried when the run was already retried.
class StubApi:
    calls = []

    def __call__(self, path, paginate=False):
        self.calls.append(path)
        if path.endswith("/actions/runs/10"):
            return {"run_attempt": 2}
        if path.endswith("/actions/runs/11"):
            return {"run_attempt": 1}
        if path.endswith("/actions/runs/12"):
            return {"run_attempt": None}
        raise AssertionError(path)


old_api = ci.api
try:
    stub = StubApi()
    ci.api = stub
    prs = [
        {
            "number": 1,
            "failed_checks": [
                {"run_id": 10, "run_attempt": None, "retried": None},
                {"run_id": 11, "run_attempt": None, "retried": None},
                {"run_id": None, "run_attempt": None, "retried": None},
                {"run_id": 12, "run_attempt": None, "retried": None},
            ],
        }
    ]
    ci.enrich_run_attempts("o/r", prs, 2)
    fcs = prs[0]["failed_checks"]
    check("enrichment records run_attempt", fcs[0]["run_attempt"] == 2 and fcs[1]["run_attempt"] == 1)
    check("enrichment flags retried after attempt 1", fcs[0]["retried"] is True and fcs[1]["retried"] is False)
    check("unknown run_attempt stays unknown, not false",
          fcs[3]["run_attempt"] is None and fcs[3]["retried"] is None)
    check("legacy check without run stays unknown",
          fcs[2]["run_attempt"] is None and fcs[2]["retried"] is None)
    check("enrichment deduplicates run reads",
          sorted(stub.calls) == [
              "repos/o/r/actions/runs/10",
              "repos/o/r/actions/runs/11",
              "repos/o/r/actions/runs/12",
          ])
finally:
    ci.api = old_api

# Context pagination: a truncated first page is completed from the next page.
old_gc = ci.graphql_contexts
try:
    pr = graphql_pr(nodes=[checkrun("a"), checkrun("b")])
    pr["statusCheckRollup"]["contexts"].update({
        "nodes": [checkrun("a")],
        "totalCount": 2,
        "pageInfo": {"hasNextPage": True, "endCursor": "c1"},
    })
    ci.graphql_contexts = lambda repo, number, cursor: {
        "nodes": [checkrun("b")], "totalCount": 2,
        "pageInfo": {"hasNextPage": False, "endCursor": None},
    }
    nodes, reason = ci.complete_contexts("o/r", pr)
    check("contexts pagination returns every context",
          nodes is not None and len(nodes) == 2 and reason == "")
    ci.graphql_contexts = lambda repo, number, cursor: (_ for _ in ()).throw(SystemExit(1))
    nodes, reason = ci.complete_contexts("o/r", pr)
    check("unreadable contexts page is inconclusive", nodes is None and "failed" in reason)
finally:
    ci.graphql_contexts = old_gc

print(f"\n{sum(results)}/{len(results)} passed")
sys.exit(0 if all(results) else 1)

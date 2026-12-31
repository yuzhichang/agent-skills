#!/usr/bin/env python3
"""Tests for scan_stale_refs.py. Uses a temporary Git repository; no network."""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import scan_stale_refs as stale  # noqa: E402


def git(repo, *args):
    env = dict(os.environ)
    env.update({
        "GIT_AUTHOR_NAME": "tester",
        "GIT_AUTHOR_EMAIL": "tester@example.com",
        "GIT_COMMITTER_NAME": "tester",
        "GIT_COMMITTER_EMAIL": "tester@example.com",
    })
    return subprocess.run(
        ["git", "-C", repo, *args], check=True, capture_output=True, text=True, env=env,
    )


def make_repo():
    tmp = tempfile.TemporaryDirectory()
    repo = tmp.name
    git(repo, "init", "-q")
    git(repo, "config", "user.name", "tester")
    git(repo, "config", "user.email", "tester@example.com")
    os.makedirs(os.path.join(repo, "api", "db"))
    os.makedirs(os.path.join(repo, "internal", "admin"))
    with open(os.path.join(repo, "api", "ragflow_server.py"), "w") as f:
        f.write("def init_superuser():\n    pass\n")
    with open(os.path.join(repo, "api", "db", "init_data.py"), "w") as f:
        f.write("DEFAULT_SUPERUSER_PASSWORD = 'admin'\n")
    with open(os.path.join(repo, "api", "old_util.py"), "w") as f:
        f.write("def helper():\n    pass\n")
    with open(os.path.join(repo, "internal", "admin", "service.go"), "w") as f:
        f.write(
            "func superuserPasswordForNewAdmin() { /* DEFAULT_SUPERUSER_PASSWORD */ }\n"
            '// flag: "init-superuser"\n'
        )
    git(repo, "add", ".")
    git(repo, "commit", "-q", "-m", "initial")
    first = git(repo, "rev-parse", "HEAD").stdout.strip()

    git(repo, "rm", "-q", "api/ragflow_server.py", "api/db/init_data.py", "api/old_util.py")
    os.makedirs(os.path.join(repo, "internal", "admin"), exist_ok=True)
    with open(os.path.join(repo, "internal", "old_util.py"), "w") as f:
        f.write("def helper():\n    pass\n")
    git(repo, "add", "internal/old_util.py")
    git(repo, "commit", "-q", "-m", "refactor: remove more python codes (#20306)")
    second = git(repo, "rev-parse", "HEAD").stdout.strip()
    return tmp, repo, first, second


def make_scan():
    return {
        "repo": "o/r",
        "issues": [
            {
                "number": 14862,
                "title": "[Bug]: Hardcoded default superuser credentials",
                "kind": "bug",
                "author": "alice",
                "created_at": "2026-05-12T21:36:38Z",
                "updated_at": "2026-10-24T16:29:01Z",
                "url": "https://github.com/o/r/issues/14862",
                "reported_versions": [],
                "body": (
                    "### RAGFlow workspace code commit ID\n\ne04a2a01e\n\n"
                    "### RAGFlow image version\n\ne04a2a01e\n\n"
                    "When `--init-superuser` is used (line 120 of `api/ragflow_server.py`), "
                    "the password comes from `api/db/init_data.py` via "
                    "`DEFAULT_SUPERUSER_PASSWORD` and `init_superuser`. "
                    "Also see `api/old_util.py` and `internal/admin/service.go`."
                ),
            },
            {
                "number": 20001,
                "title": "[Bug]: existing handler issue",
                "kind": "bug",
                "author": "bob",
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
                "url": "https://github.com/o/r/issues/20001",
                "reported_versions": [],
                "body": "See `internal/admin/service.go` and `superuserPasswordForNewAdmin`.",
            },
            {
                "number": 20002,
                "title": "[Question] old path",
                "kind": "question",
                "author": "carol",
                "created_at": "2026-12-01T00:00:00Z",
                "updated_at": "2026-12-01T00:00:00Z",
                "url": "https://github.com/o/r/issues/20002",
                "reported_versions": [],
                "body": "What is `api/ragflow_server.py`?",
            },
        ],
    }


def test_extract_paths_and_ignore_urls():
    body = (
        "See `api/ragflow_server.py`, `api/db/init_data.py`, "
        "POST /api/v1/datasets/foo, https://example.com/api/foo.py, "
        "and `internal/handler/auth.go:97`."
    )
    assert stale.extract_paths("", body) == [
        "api/ragflow_server.py",
        "api/db/init_data.py",
        "internal/handler/auth.go",
    ]
    assert stale.extract_paths("", "diff --git a/foo/bar.py b/foo/bar.py foo/bar.py") == ["foo/bar.py"]


def test_extract_symbols_and_headings():
    body = (
        "### RAGFlow workspace code commit ID\n\ne04a2a01e\n\n"
        "### RAGFlow image version\n\nv1.0.0\n\n"
        "Use `--init-superuser` with `DEFAULT_SUPERUSER_PASSWORD` and "
        "`superuserPasswordForNewAdmin` or `init_superuser`."
    )
    symbols = stale.extract_symbols("", body)
    pairs = [(s["symbol"], s["type"]) for s in symbols]
    assert ("--init-superuser", "flag") in pairs
    assert ("DEFAULT_SUPERUSER_PASSWORD", "env") in pairs
    assert ("superuserPasswordForNewAdmin", "identifier") in pairs
    assert ("init_superuser", "identifier") in pairs
    fields = stale.extract_heading_fields(body)
    assert fields == {"workspace_commit": "e04a2a01e", "image_version": "v1.0.0"}


def test_analyze_scan_reports_deletions_and_symbols():
    tmp, repo, first, second = make_repo()
    try:
        report = stale.analyze_scan(make_scan(), repo, "HEAD", kind="bug")
        assert report["total"] == 2
        assert report["candidates"] == 1
        by_number = {item["number"]: item for item in report["issues"]}
        item = by_number[14862]
        assert item["candidate"] is True
        assert item["workspace_commit"] == "e04a2a01e"
        assert item["image_version"] == "e04a2a01e"
        paths = {row["path"]: row for row in item["paths"]}
        assert paths["api/ragflow_server.py"]["exists_on_main"] is False
        deletion = paths["api/ragflow_server.py"]["deleted"]
        assert deletion["commit"] == second
        assert deletion["pr"] == 20306
        assert deletion["pr_url"] == "https://github.com/o/r/pull/20306"
        assert "remove more python codes" in deletion["subject"]
        assert paths["api/old_util.py"]["same_basename_paths"] == ["internal/old_util.py"]
        assert paths["internal/admin/service.go"]["exists_on_main"] is True

        symbols = {row["symbol"]: row for row in item["symbols"]}
        assert symbols["DEFAULT_SUPERUSER_PASSWORD"]["found_on_main"] is True
        assert symbols["--init-superuser"]["found_on_main"] is True
        assert symbols["init_superuser"]["found_on_main"] is False
        assert "missing_path" in item["signals"]
        assert "deleted_path" in item["signals"]
        assert "missing_symbol" in item["signals"]

        existing = by_number[20001]
        assert existing["candidate"] is False
        assert existing["missing_paths"] == []
        assert existing["missing_symbols"] == []
        existing_symbols = {row["symbol"]: row for row in existing["symbols"]}
        assert existing_symbols["superuserPasswordForNewAdmin"]["found_on_main"] is True

        filtered = stale.analyze_scan(make_scan(), repo, "HEAD", kind="bug", only_candidates=True)
        assert [issue["number"] for issue in filtered["issues"]] == [14862]
        assert filtered["candidates"] == 1

        all_kinds = stale.analyze_scan(make_scan(), repo, "HEAD", kind="all")
        assert all_kinds["total"] == 3
    finally:
        tmp.cleanup()


def test_cli_and_text_output():
    tmp, repo, first, second = make_repo()
    try:
        with tempfile.TemporaryDirectory() as work:
            scan_path = os.path.join(work, "scan.json")
            with open(scan_path, "w", encoding="utf-8") as f:
                json.dump(make_scan(), f)
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = stale.main([
                    "--scan", scan_path, "--repo-root", repo, "--ref", "HEAD",
                    "--format", "json", "--only-candidates",
                ])
            assert rc == 0
            payload = json.loads(out.getvalue())
            assert payload["candidates"] == 1
            assert payload["issues"][0]["number"] == 14862

            text_out = io.StringIO()
            with contextlib.redirect_stdout(text_out):
                rc = stale.main([
                    "--scan", scan_path, "--repo-root", repo, "--ref", "HEAD",
                    "--format", "text",
                ])
            assert rc == 0
            text = text_out.getvalue()
            assert "#14862 [CANDIDATE]" in text
            assert "MISSING; deleted" in text and "PR #20306" in text
            assert "same basename: internal/old_util.py" in text
    finally:
        tmp.cleanup()


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for test in tests:
        test()
        print(f"ok {test.__name__}")
    print(f"{len(tests)} tests passed")

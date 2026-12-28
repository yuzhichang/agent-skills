#!/usr/bin/env python3
"""Unit tests for reviewer_session.py helpers. No systemd, no network.

    python3 scripts/test_reviewer_session.py
"""

import os
import sys
import tempfile
from pathlib import Path

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import reviewer_session as rs  # noqa: E402


def test_unit_name_sanitizes():
    assert rs.unit_name("infiniflow_infinity-3681", "d16d84902abc") == (
        "pr-review-infiniflow_infinity-3681-d16d84902"
    )
    assert rs.unit_name("owner_repo-1", "a/b:c") == "pr-review-owner_repo-1-a-b:c"


def test_clean_env_strips_agent_namespaces():
    saved = dict(os.environ)
    try:
        os.environ.clear()
        os.environ.update(
            {
                "PATH": "/usr/bin",
                "HOME": "/home/u",
                "CODEBUDDY_JOB_DIR": "/x",
                "ORCA_PANE_KEY": "k",
                "CLAUDE_SESSION_ID": "s",
                "CLAUDECODE": "1",
                "WEZTERM_PANE": "1",
                "VSCODE_PID": "2",
                "TERM_PROGRAM": "WezTerm",
                "TMUX": "1",
                "TMUX_PANE": "%1",
                "ITERM_SESSION_ID": "x",
                "KEEP_ME": "yes",
            }
        )
        env = rs.clean_env()
        assert env["PATH"] == "/usr/bin"
        assert env["HOME"] == "/home/u"
        assert env["KEEP_ME"] == "yes"
        for k in (
            "CODEBUDDY_JOB_DIR",
            "ORCA_PANE_KEY",
            "CLAUDE_SESSION_ID",
            "CLAUDECODE",
            "WEZTERM_PANE",
            "VSCODE_PID",
            "TERM_PROGRAM",
            "TMUX",
            "TMUX_PANE",
            "ITERM_SESSION_ID",
        ):
            assert k not in env, k
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_codebuddy_invocation():
    saved = os.environ.copy()
    try:
        os.environ["HANDLE_PR_CODEBUDDY_BIN"] = "/opt/fake/codebuddy"
        exe, argv, stdin_path, sid = rs.agent_invocation(
            "codebuddy",
            key="k-1",
            head_sha="0123456789",
            state=Path("/tmp/state"),
            worktree=Path("/tmp/tree"),
            prompt=Path("/tmp/state/prompt.md"),
            model="m1",
            session_id=None,
        )
        assert exe == "/opt/fake/codebuddy"
        assert stdin_path is None
        assert sid and sid.startswith("r")
        assert "--print" in argv
        assert "--session-id" in argv and sid in argv
        assert "--dangerously-skip-permissions" in argv
        assert any(a.startswith("--allowedTools=") for a in argv)
        assert "--strict-mcp-config" in argv
        assert "--model" in argv and "m1" in argv
        # prompt is supplied by the launcher, not embedded in argv
        assert "/tmp/state/prompt.md" not in argv
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_codex_invocation():
    saved = os.environ.copy()
    try:
        os.environ["HANDLE_PR_CODEX_BIN"] = "/opt/fake/codex"
        exe, argv, stdin_path, sid = rs.agent_invocation(
            "codex",
            key="k-1",
            head_sha="0123456789",
            state=Path("/tmp/state"),
            worktree=Path("/tmp/tree"),
            prompt=Path("/tmp/state/prompt.md"),
            model=None,
            session_id=None,
        )
        assert exe == "/opt/fake/codex"
        assert stdin_path == Path("/tmp/state/prompt.md")
        assert sid is None
        assert argv[1] == "exec"
        assert "-C" in argv and "/tmp/tree" in argv
        assert "--dangerously-bypass-approvals-and-sandbox" not in argv
        assert "--sandbox" in argv and "workspace-write" in argv
        assert any("sandbox_workspace_write.network_access=true" in a for a in argv)
        assert any("sandbox_workspace_write.writable_roots=" in a for a in argv)
        assert argv[-1] == "-"
    finally:
        os.environ.clear()
        os.environ.update(saved)


def test_safe_cwd_handles_deleted_directory():
    saved = os.getcwd()
    with tempfile.TemporaryDirectory() as td:
        doomed = Path(td) / "gone"
        doomed.mkdir()
        os.chdir(doomed)
        try:
            os.rmdir(doomed)
            assert rs._safe_cwd() == "."
        finally:
            os.chdir(saved)


def test_launcher_passes_prompt_and_cleans_env():
    with tempfile.TemporaryDirectory() as td:
        state = Path(td)
        (state / "prompt.md").write_text("do the review\n")
        worktree = state / "pr"
        worktree.mkdir()
        launcher = rs.write_launcher(
            state=state,
            worktree=worktree,
            repo_root=state,
            agent="codebuddy",
            exe="/opt/fake/codebuddy",
            argv=["/opt/fake/codebuddy", "--print"],
            stdin_path=None,
            prompt_path=state / "prompt.md",
        )
        text = launcher.read_text()
        assert "unset" in text and "CODEBUDDY_" in text and "ORCA_" in text
        assert "cd " in text and str(worktree) in text
        assert "PROMPT=$(cat " in text
        assert "/opt/fake/codebuddy --print \"$PROMPT\"" in text
        assert "trap 'true' TERM INT" in text
        assert " finish --state-dir " in text
        assert "exit \"$rc\"" in text
        # finish runs after leaving the worktree it is about to remove
        assert text.index(f"cd {state} || cd /") < text.index(" finish --state-dir ")
        # gh/git shims are installed and come before the real tools in PATH.
        assert (state / "shims" / "gh").is_file()
        assert (state / "shims" / "git").is_file()
        assert str(state / "shims") in text

        launcher2 = rs.write_launcher(
            state=state,
            worktree=worktree,
            repo_root=state,
            agent="codex",
            exe="/opt/fake/codex",
            argv=["/opt/fake/codex", "exec", "-"],
            stdin_path=state / "prompt.md",
            prompt_path=state / "prompt.md",
        )
        text2 = launcher2.read_text()
        assert "< " in text2 and str(state / "prompt.md") in text2
        assert "PROMPT=" not in text2
        assert " finish --state-dir " in text2


def test_finish_records_outcome_and_cleans_state():
    import json
    from types import SimpleNamespace

    saved_root = rs.STATE_ROOT
    try:
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            rs.STATE_ROOT = root
            state = root / "owner_repo-7"
            state.mkdir()
            tree = state / "pr"
            (state / "dispatch.txt").write_text("abc123\n")
            (state / "status.txt").write_text(
                "7 published COMMENT url=https://x approve=yes label=yes "
                "worktree=removed incomplete=none\n"
            )
            (state / "identity.json").write_text(
                json.dumps(
                    {
                        "key": "owner_repo-7",
                        "agent": "codebuddy",
                        "unit": "pr-review-owner_repo-7-abc123",
                        "head": "abc123",
                        "worktree": str(tree),
                        "started": "2026-01-01T00:00:00Z",
                    }
                )
            )
            rc = rs.cmd_finish(
                SimpleNamespace(
                    state_dir=str(state), repo_root=None, key=None, exit_code=0
                )
            )
            assert rc == 0
            assert not state.exists()
            outcomes = rs._list_outcomes("owner_repo")
            assert len(outcomes) == 1
            assert outcomes[0]["status"].startswith("7 published COMMENT")
            assert outcomes[0]["key"] == "owner_repo-7"
            # ack removes the outcome record
            rc = rs.cmd_ack(SimpleNamespace(outcome=[outcomes[0]["outcome_path"]]))
            assert rc == 0
            assert rs._list_outcomes("owner_repo") == []
    finally:
        rs.STATE_ROOT = saved_root


def test_pid_alive():
    assert rs.pid_alive(os.getpid())
    assert not rs.pid_alive(99999999)


def test_reviewer_process_identity_rejects_reused_pid():
    me = os.getpid()
    identity = {
        "pid": me,
        "cgroup": rs.pid_cgroup(me),
        "pid_start": rs.pid_start_time(me),
    }
    assert rs.reviewer_process_matches(me, identity, "")
    stale = dict(identity, pid_start="1")
    assert not rs.reviewer_process_matches(me, stale, "")
    wrong_cgroup = dict(identity, cgroup="/user.slice/other.service")
    if identity["cgroup"]:
        assert not rs.reviewer_process_matches(me, wrong_cgroup, "")
    assert not rs.reviewer_process_matches(99999999, identity, "")
    no_start = dict(identity)
    no_start.pop("pid_start")
    assert not rs.reviewer_process_matches(me, no_start, "")


def test_reap_does_not_kill_reused_pid():
    # An identity whose pid matches a live process with a different start time
    # must never be signalled by reap.
    me = os.getpid()
    identity = {
        "key": "k-1",
        "pid": me,
        "pid_start": "1",
        "cgroup": rs.pid_cgroup(me),
        "worktree": "/tmp/nonexistent-worktree",
    }
    assert not rs.reviewer_process_matches(me, identity, "pr-review-k-1-deadbeef")


def main():
    tests = [v for k, v in sorted(globals().items()) if k.startswith("test_")]
    for t in tests:
        t()
        print(f"ok {t.__name__}")
    print(f"{len(tests)} tests passed")


if __name__ == "__main__":
    main()

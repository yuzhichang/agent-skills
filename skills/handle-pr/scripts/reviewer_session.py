#!/usr/bin/env python3
"""Dispatch, inspect and reap detached PR reviewer sessions.

Reviewers run as user-level transient systemd units (`systemd-run --user`), so
they live in their own cgroup under `user@<uid>.service/app.slice`, not in the
orchestrator's session/provider cgroup. A session started from the orchestrator
shell is killed with that shell's process tree (SIGTERM when the agent session
or its provider closes); a transient unit survives that.

The unit runs the agent CLI in the foreground for the whole review, so the unit
lifetime equals the reviewer lifetime. There is no watchdog or timeout loop: a
reviewer that stops making progress is stopped by the orchestrator's reap step,
not by the launcher. When the agent exits, the launcher runs the `finish` step,
which records the outcome and removes the reviewer's worktree and state
directory automatically, without waiting for the next round's dispatch.

Subcommands
    dispatch  start a reviewer unit for a prepared state directory
    status    local snapshot of live sessions and unreported outcomes
    ack       delete outcome records after they have been reported
    reap      stop a reviewer unit, confirm exit, remove its worktree and state
    finish    (run inside the unit) record the outcome and clean up after exit

The agent is selected with `--agent`; this script owns the per-agent
non-interactive command line and strips the orchestrator's agent/UI session
environment before exec.

Only the Python standard library, `systemctl --user` / `systemd-run --user` and
`git` are needed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import shutil
import signal
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

STATE_ROOT = Path(
    os.environ.get("HANDLE_PR_STATE_ROOT", str(Path.home() / "pr-review"))
)
OUTCOMES_DIRNAME = ".outcomes"
UNIT_PREFIX = "pr-review-"


def _safe_cwd() -> str:
    """Current directory, or a placeholder when cwd no longer exists.

    A reviewer's shell may have started inside a worktree that was removed by
    the time a later `reviewer_session.py` invocation imports this module (the
    launcher's `finish` step). Raising at import time would lose the outcome
    record and leave state behind.
    """
    try:
        return str(Path.cwd())
    except OSError:
        return "."


DEFAULT_REPO_ROOT = _safe_cwd()

# Environment namespaces that belong to the orchestrator's agent/UI session.
# Inherited by the reviewer, they tie it to the parent session (pane status,
# job directory, hook tokens). Strip them before exec.
STRIP_ENV_PREFIXES = (
    "CODEBUDDY_",
    "ORCA_",
    "CLAUDE_",
    "CLAUDECODE",
    "CLAUDE_CODE_",
    "WEZTERM_",
    "VSCODE_",
    "WINDSURF_",
    "CURSOR_",
)
STRIP_ENV_NAMES = {
    "TERM_PROGRAM",
    "TMUX",
    "TMUX_PANE",
    "ITERM_SESSION_ID",
}
STRIP_ENV_PATTERN = "^(" + "|".join(
    [re.escape(p) for p in STRIP_ENV_PREFIXES] + [re.escape(n) for n in STRIP_ENV_NAMES]
) + ")"

METRICS_HELPER = Path(__file__).resolve().with_name("review_metrics.py")
AGENT_DEFAULTS = {
    "codebuddy": {
        "tools": f"Bash(git:*),Bash(gh:*),Bash({METRICS_HELPER}:*),Bash(jq:*),Read,Grep,Glob,Write,Edit",
        "mcp_config": '{"mcpServers":{}}',
    },
    "codex": {
        "output": "last_message.md",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _systemd_env() -> dict:
    """Environment that reaches the user's systemd manager."""
    env = os.environ.copy()
    uid = os.getuid()
    env.setdefault("XDG_RUNTIME_DIR", f"/run/user/{uid}")
    bus = Path(env["XDG_RUNTIME_DIR"]) / "bus"
    env.setdefault("DBUS_SESSION_BUS_ADDRESS", f"unix:path={bus}")
    return env


def _run(argv, *, env=None, check=False, timeout=None):
    proc = subprocess.run(
        argv,
        env=env,
        text=True,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        timeout=timeout,
    )
    if check and proc.returncode != 0:
        raise RuntimeError(
            f"{' '.join(argv)} failed ({proc.returncode}): {proc.stderr.strip()}"
        )
    return proc


def _systemctl(*args, check=False):
    return _run(["systemctl", "--user", *args], env=_systemd_env(), check=check)


def unit_name(key: str, head_sha: str) -> str:
    raw = f"{UNIT_PREFIX}{key}-{head_sha[:9]}"
    return re.sub(r"[^A-Za-z0-9:_.-]", "-", raw)


def unit_props(unit: str) -> dict:
    proc = _systemctl(
        "show",
        unit,
        "--property=LoadState,ActiveState,SubState,MainPID,ExecMainStatus",
    )
    props = {}
    if proc.returncode != 0:
        return props
    for line in proc.stdout.splitlines():
        if "=" in line:
            k, v = line.split("=", 1)
            props[k.strip()] = v.strip()
    return props


def unit_active(unit: str) -> bool:
    props = unit_props(unit)
    return props.get("ActiveState") in {"active", "activating", "reloading"}


def pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    stat = Path(f"/proc/{pid}/stat")
    try:
        data = stat.read_text()
    except OSError:
        return False
    # state is the field after the parenthesised comm
    try:
        state = data[data.rindex(")") + 2]
    except (ValueError, IndexError):
        return False
    return state != "Z"


def pid_cgroup(pid: int) -> str:
    try:
        lines = Path(f"/proc/{pid}/cgroup").read_text().splitlines()
    except OSError:
        return ""
    for line in lines:
        if line.startswith("0::"):
            return line[3:]
    return lines[0] if lines else ""


def pid_start_time(pid: int) -> str:
    """Process start time from /proc/<pid>/stat (field 22), or "" if gone."""
    try:
        data = Path(f"/proc/{pid}/stat").read_text()
        rest = data[data.rindex(")") + 2 :].split()
    except (OSError, ValueError):
        return ""
    return rest[19] if len(rest) > 19 else ""


def reviewer_process_matches(pid: int, identity: dict, unit: str = "") -> bool:
    """Whether `pid` is still the reviewer recorded in `identity`.

    A recorded PID can be reused by an unrelated process after the reviewer
    exited. Require the same process start time for the recorded PID, and use
    the unit cgroup for any other PID. Without a verified identity the caller
    must not signal the process.
    """
    if pid <= 0 or not pid_alive(pid):
        return False
    start = pid_start_time(pid)
    if not start:
        return False
    recorded_pid = int(identity.get("pid") or 0)
    if pid == recorded_pid:
        recorded_start = identity.get("pid_start")
        if not recorded_start or str(recorded_start) != start:
            return False
        recorded_cgroup = str(identity.get("cgroup") or "")
        if recorded_cgroup:
            current = pid_cgroup(pid)
            if current and current != recorded_cgroup:
                return False
        return True
    if unit:
        current = pid_cgroup(pid)
        if f"{unit}.service" in current or unit in current:
            return True
    return False


def clean_env() -> dict:
    """Orchestrator environment with agent/UI session namespaces removed."""
    return {
        k: v
        for k, v in os.environ.items()
        if not re.match(STRIP_ENV_PATTERN, k)
    }


def resolve_agent_executable(agent: str, override: str | None = None) -> str:
    exe = override or shutil.which(agent)
    if not exe:
        raise RuntimeError(f"agent executable not found on PATH: {agent}")
    return str(Path(exe).resolve())


def _session_id(key: str, head_sha: str, agent: str) -> str:
    digest = hashlib.md5(f"{key}-{head_sha}-{agent}".encode()).hexdigest()[:7]
    return "r" + digest


def _pick_codebuddy_session_id(key: str, head_sha: str, agent: str) -> str:
    """Deterministic id; avoid colliding with a leftover job directory."""
    base = _session_id(key, head_sha, agent)
    jobs = Path.home() / ".codebuddy" / "jobs"
    candidate = base
    n = 2
    while (jobs / candidate).exists():
        digest = hashlib.md5(
            f"{key}-{head_sha}-{agent}-{n}".encode()
        ).hexdigest()[:7]
        candidate = "r" + digest
        n += 1
    return candidate


def agent_invocation(
    agent: str,
    *,
    key: str,
    head_sha: str,
    state: Path,
    worktree: Path,
    prompt: Path,
    model: str | None,
    session_id: str | None,
) -> tuple[str, list[str], Path | None, str | None]:
    """Return (executable, argv, stdin_path, session_id) for the unit script."""
    if agent == "codebuddy":
        exe = resolve_agent_executable(
            agent, os.environ.get("HANDLE_PR_CODEBUDDY_BIN")
        )
        sid = session_id or _pick_codebuddy_session_id(key, head_sha, agent)
        defaults = AGENT_DEFAULTS["codebuddy"]
        argv = [
            exe,
            "--print",
            "--session-id",
            sid,
            "--dangerously-skip-permissions",
            f"--allowedTools={defaults['tools']}",
            "--strict-mcp-config",
            "--mcp-config",
            defaults["mcp_config"],
        ]
        if model:
            argv += ["--model", model]
        return exe, argv, None, sid
    if agent == "codex":
        exe = resolve_agent_executable(agent, os.environ.get("HANDLE_PR_CODEX_BIN"))
        argv = [
            exe,
            "exec",
            "-C",
            str(worktree),
            "--sandbox",
            "workspace-write",
            "-c",
            'approval_policy="never"',
            "-c",
            "sandbox_workspace_write.network_access=true",
            "-c",
            "sandbox_workspace_write.writable_roots="
            + json.dumps([str(state)]),
            "--color",
            "never",
            "-o",
            str(state / AGENT_DEFAULTS["codex"]["output"]),
        ]
        if model:
            argv += ["--model", model]
        argv += ["-"]
        return exe, argv, prompt, None
    raise RuntimeError(f"unsupported agent: {agent}")


def write_launcher(
    *,
    state: Path,
    worktree: Path,
    repo_root: Path,
    agent: str,
    exe: str,
    argv: list[str],
    stdin_path: Path | None,
    prompt_path: Path | None,
) -> Path:
    """Write the unit's entry script: clean env, run the agent, then finish."""
    path = state / "launch_unit.sh"
    env = clean_env()
    path_env = env.get("PATH", "/usr/local/bin:/usr/bin:/bin")
    shim_dir = state / "shims"
    shim_dir.mkdir(parents=True, exist_ok=True)
    guard = Path(__file__).resolve().parent / "reviewer_guard.py"
    for name in ("gh", "git"):
        real = shutil.which(name, path=path_env) or name
        shim = shim_dir / name
        shim.write_text(
            "#!/bin/sh\n"
            f"exec {shlex.quote(sys.executable)} {shlex.quote(str(guard))} "
            f"{shlex.quote(name)} {shlex.quote(str(real))} \"$@\"\n"
        )
        shim.chmod(0o755)
    # Keep PATH order, drop duplicates; shims must win over the real tools.
    seen = []
    for entry in [str(shim_dir), str(Path(exe).parent), *path_env.split(":")]:
        if entry and entry not in seen:
            seen.append(entry)
    path_env = ":".join(seen)
    home = env.get("HOME", str(Path.home()))
    quoted = " ".join(shlex.quote(a) for a in argv)
    if stdin_path is not None:
        quoted += " < " + shlex.quote(str(stdin_path))
    elif prompt_path is not None:
        quoted += ' "$PROMPT"'
    lines = [
        "#!/bin/bash",
        f"# generated by reviewer_session.py ({agent})",
        "set -uo pipefail",
        f"export HOME={shlex.quote(home)}",
        f"export PATH={shlex.quote(path_env)}",
        "while IFS= read -r v; do unset \"${v%%=*}\"; done "
        f"< <(env | grep -E {shlex.quote(STRIP_ENV_PATTERN)})",
        f"cd {shlex.quote(str(worktree))} || exit 1",
    ]
    if prompt_path is not None and stdin_path is None:
        lines.append(f"PROMPT=$(cat {shlex.quote(str(prompt_path))})")
    # Keep the launcher alive through SIGTERM from `systemctl stop` so the
    # finish step still records the outcome and cleans up.
    lines += [
        "trap 'true' TERM INT",
        f"{quoted}",
        "rc=$?",
        "trap - TERM INT",
        # Leave the worktree before finish: it removes that directory, and a
        # process whose cwd is gone cannot spawn tools or import cleanly.
        f"cd {shlex.quote(str(repo_root))} || cd /",
        (
            f"{shlex.quote(sys.executable)} {shlex.quote(str(Path(__file__).resolve()))} "
            f"finish --state-dir {shlex.quote(str(state))} "
            f"--repo-root {shlex.quote(str(repo_root))} --exit-code \"$rc\" "
            f">> {shlex.quote(str(state / 'session.log'))} 2>&1 || true"
        ),
        "exit \"$rc\"",
    ]
    path.write_text("\n".join(lines) + "\n")
    path.chmod(0o755)
    return path


def _cleanup_state(
    state: Path, identity: dict, repo_root: Path | None
) -> list[str]:
    """Remove this reviewer's worktree if registered under the state root."""
    root = STATE_ROOT.expanduser().resolve()
    errors: list[str] = []
    tree = Path(identity.get("worktree") or (state / "pr")).expanduser().resolve()
    if tree.exists():
        try:
            tree.relative_to(root)
            under_root = True
        except ValueError:
            under_root = False
        if not under_root:
            errors.append(f"refusing to remove worktree outside {root}: {tree}")
        elif repo_root is None:
            errors.append("repo_root not given; cannot remove registered worktree")
        elif tree == repo_root.resolve():
            errors.append(f"refusing to remove the main checkout: {tree}")
        elif not _worktree_registered(repo_root, tree):
            errors.append(f"worktree not registered in {repo_root}: {tree}")
        else:
            proc = _run(
                ["git", "-C", str(repo_root), "worktree", "remove", "--force", str(tree)]
            )
            if proc.returncode != 0:
                errors.append(f"worktree remove failed: {proc.stderr.strip()}")
            else:
                _run(["git", "-C", str(repo_root), "worktree", "prune"])
    return errors


def _read_identity(state: Path) -> dict:
    id_path = state / "identity.json"
    if not id_path.exists():
        return {}
    try:
        return json.loads(id_path.read_text())
    except (OSError, json.JSONDecodeError):
        return {}


def _read_status(state: Path) -> str | None:
    p = state / "status.txt"
    if not p.exists():
        return None
    return p.read_text().strip() or None


def _read_head(state: Path) -> str | None:
    p = state / "dispatch.txt"
    if not p.exists():
        return None
    return p.read_text().strip() or None


def _log_tail(state: Path, lines: int = 20, limit: int = 4000) -> str:
    p = state / "session.log"
    if not p.exists():
        return ""
    try:
        text = p.read_text(errors="replace")
    except OSError:
        return ""
    tail = "\n".join(text.splitlines()[-lines:])
    return tail[-limit:]


def _outcomes_dir() -> Path:
    return STATE_ROOT.expanduser().resolve() / OUTCOMES_DIRNAME


def _list_outcomes(repo_slug: str | None = None) -> list[dict]:
    d = _outcomes_dir()
    if not d.is_dir():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            rec = json.loads(f.read_text())
        except (OSError, json.JSONDecodeError):
            continue
        if not isinstance(rec, dict):
            continue
        key = str(rec.get("key", ""))
        if repo_slug and not key.startswith(repo_slug + "-"):
            continue
        rec["outcome_path"] = str(f)
        out.append(rec)
    return out


def _write_outcome(record: dict) -> Path:
    d = _outcomes_dir()
    d.mkdir(parents=True, exist_ok=True)
    key = str(record.get("key", "unknown"))
    unit = str(record.get("unit") or "unit")
    name = f"{key}__{unit}__{time.time_ns()}.json"
    path = d / name
    tmp = d / (name + ".tmp")
    tmp.write_text(json.dumps(record, indent=2) + "\n")
    os.replace(tmp, path)
    return path


def cmd_finish(args) -> int:
    """Record the outcome of an exited reviewer and clean up its state."""
    state = Path(args.state_dir).expanduser().resolve()
    if not state.exists():
        return 0
    identity = _read_identity(state)
    key = args.key or identity.get("key") or state.name
    record = {
        "key": key,
        "agent": identity.get("agent"),
        "unit": identity.get("unit"),
        "session_id": identity.get("session_id"),
        "head": _read_head(state),
        "status": _read_status(state),
        "exit_code": args.exit_code,
        "started": identity.get("started"),
        "ended": _now(),
        "worktree": identity.get("worktree") or str(state / "pr"),
        "log_tail": _log_tail(state),
    }
    repo_root = Path(args.repo_root).expanduser().resolve() if args.repo_root else None
    errors = _cleanup_state(state, identity, repo_root)
    if errors:
        record["cleanup_errors"] = errors
        print(json.dumps(record, indent=2))
        return 1
    try:
        shutil.rmtree(state)
    except OSError as exc:
        record["cleanup_errors"] = [f"state remove failed: {exc}"]
        print(json.dumps(record, indent=2))
        return 1
    outcome_path = _write_outcome(record)
    record["outcome_path"] = str(outcome_path)
    print(json.dumps(record, indent=2))
    return 0


def cmd_dispatch(args) -> int:
    state = Path(args.state_dir).expanduser().resolve()
    worktree = (
        Path(args.worktree).expanduser().resolve()
        if args.worktree
        else state / "pr"
    )
    repo_root = Path(args.repo_root).expanduser().resolve()
    prompt = state / "prompt.md"
    if not prompt.is_file() or not prompt.read_text().strip():
        print(f"missing or empty prompt: {prompt}", file=sys.stderr)
        return 2
    if not worktree.is_dir():
        print(f"missing worktree: {worktree}", file=sys.stderr)
        return 2
    head = args.head_sha.strip()
    key = args.key or state.name
    unit = args.unit or unit_name(key, head)

    props = unit_props(unit)
    if props.get("ActiveState") in {"active", "activating", "reloading"}:
        print(
            f"unit {unit} is already {props.get('ActiveState')}; reap it first",
            file=sys.stderr,
        )
        return 3

    model = args.model
    if model is None and args.agent == "codebuddy":
        model = os.environ.get("CODEBUDDY_CURRENT_MODEL_ID") or None
    try:
        exe, argv, stdin_path, session_id = agent_invocation(
            args.agent,
            key=key,
            head_sha=head,
            state=state,
            worktree=worktree,
            prompt=prompt,
            model=model,
            session_id=args.session_id,
        )
    except RuntimeError as exc:
        print(str(exc), file=sys.stderr)
        return 2

    # Record the assignment before the launch so a crash leaves evidence.
    (state / "dispatch.txt").write_text(head + "\n")
    for stale in ("status.txt", "session.log"):
        p = state / stale
        if p.exists():
            p.unlink()
    launcher = write_launcher(
        state=state,
        worktree=worktree,
        repo_root=repo_root,
        agent=args.agent,
        exe=exe,
        argv=argv,
        stdin_path=stdin_path,
        prompt_path=None if stdin_path is not None else prompt,
    )
    log = state / "session.log"
    started = _now()
    identity = {
        "key": key,
        "agent": args.agent,
        "unit": unit,
        "head": head,
        "state_dir": str(state),
        "worktree": str(worktree),
        "repo_root": str(repo_root),
        "session_id": session_id,
        "launcher": str(launcher),
        "log": str(log),
        "started": started,
    }
    (state / "identity.json").write_text(json.dumps(identity, indent=2) + "\n")

    proc = _run(
        [
            "systemd-run",
            "--user",
            f"--unit={unit}",
            "--collect",
            f"--property=StandardOutput=append:{log}",
            f"--property=StandardError=append:{log}",
            "--property=NoNewPrivileges=yes",
            "--property=PrivateTmp=yes",
            "--property=ProtectSystem=full",
            "--property=ProtectKernelTunables=yes",
            "--property=ProtectKernelModules=yes",
            "--property=ProtectControlGroups=yes",
            "--property=RestrictSUIDSGID=yes",
            "--property=RestrictRealtime=yes",
            "--property=LockPersonality=yes",
            f"--description=handle-pr reviewer {key} ({args.agent})",
            "/bin/bash",
            str(launcher),
        ],
        env=_systemd_env(),
    )
    if proc.returncode != 0:
        print(
            f"systemd-run failed ({proc.returncode}): {proc.stderr.strip()}",
            file=sys.stderr,
        )
        return 4

    # Startup verification: the unit must be active with a live MainPID in its
    # own cgroup before this dispatch counts.
    deadline = time.time() + 15
    main_pid = 0
    while time.time() < deadline:
        props = unit_props(unit)
        if props.get("ActiveState") == "active" and int(props.get("MainPID") or 0) > 0:
            main_pid = int(props["MainPID"])
            break
        if props.get("ActiveState") in {"failed", "inactive"} and props.get("LoadState") != "not-found":
            break
        time.sleep(0.5)
    if not main_pid:
        tail = ""
        if log.exists():
            tail = "\n".join(log.read_text(errors="replace").splitlines()[-10:])
        print(
            f"reviewer unit {unit} did not start "
            f"(state={props.get('ActiveState')}, status={props.get('ExecMainStatus')})"
            + (f"\n{tail}" if tail else ""),
            file=sys.stderr,
        )
        return 5

    cgroup = pid_cgroup(main_pid)
    start_time = pid_start_time(main_pid)
    identity.update({
        "pid": main_pid,
        "pid_start": start_time,
        "cgroup": cgroup,
        "unit_state": "active",
    })
    (state / "identity.json").write_text(json.dumps(identity, indent=2) + "\n")
    result = {
        "key": key,
        "agent": args.agent,
        "unit": unit,
        "pid": main_pid,
        "pid_start": start_time,
        "session_id": session_id,
        "head": head,
        "cgroup": cgroup,
        "started": started,
        "state_dir": str(state),
        "worktree": str(worktree),
        "log": str(log),
        "warning": "unit cgroup still looks like the orchestrator's"
        if "orca" in cgroup.lower()
        else None,
    }
    print(json.dumps(result, indent=2))
    return 0


def _state_dirs(repo_slug: str | None) -> list[Path]:
    if not STATE_ROOT.is_dir():
        return []
    out = []
    for entry in sorted(STATE_ROOT.iterdir()):
        if not entry.is_dir():
            continue
        if entry.name.startswith("."):
            continue
        if repo_slug and not entry.name.startswith(repo_slug + "-"):
            continue
        if not (
            (entry / "identity.json").exists()
            or (entry / "dispatch.txt").exists()
            or (entry / "status.txt").exists()
            or (entry / "pr").is_dir()
        ):
            continue
        out.append(entry)
    return out


def _session_snapshot(state: Path) -> dict:
    identity = _read_identity(state)
    head = _read_head(state)
    status = _read_status(state)
    unit = identity.get("unit")
    if not unit:
        matching = _matching_units(state.name)
        if matching:
            unit = matching[0]
    props = unit_props(unit) if unit else {}
    main_pid = int(props.get("MainPID") or 0)
    recorded_pid = int(identity.get("pid") or 0)
    live = bool(
        props.get("ActiveState") in {"active", "activating", "reloading"}
        and main_pid > 0
        or pid_alive(recorded_pid)
    )
    started = identity.get("started")
    elapsed = None
    if live and started:
        try:
            t0 = datetime.strptime(started, "%Y-%m-%dT%H:%M:%SZ").replace(
                tzinfo=timezone.utc
            )
            elapsed = int((datetime.now(timezone.utc) - t0).total_seconds())
        except ValueError:
            elapsed = None
    return {
        "key": state.name,
        "state_dir": str(state),
        "agent": identity.get("agent"),
        "unit": unit,
        "head": head,
        "status": status,
        "live": live,
        "active_state": props.get("ActiveState"),
        "sub_state": props.get("SubState"),
        "main_pid": main_pid,
        "exec_status": props.get("ExecMainStatus"),
        "started": started,
        "elapsed_seconds": elapsed,
        "worktree": identity.get("worktree") or str(state / "pr"),
    }


def cmd_status(args) -> int:
    slug = args.repo_slug
    if slug is None:
        # Derive from the checkout like the screening scripts do.
        slug = _repo_slug_from_cwd()
    sessions = [_session_snapshot(p) for p in _state_dirs(slug)]
    outcomes = _list_outcomes(slug)
    if args.format == "json":
        print(
            json.dumps(
                {
                    "state_root": str(STATE_ROOT),
                    "sessions": sessions,
                    "outcomes": outcomes,
                },
                indent=2,
            )
        )
    else:
        if not sessions and not outcomes:
            print("no reviewer sessions or outcomes")
        for s in sessions:
            state = "running" if s["live"] else "exited"
            print(
                f"{s['key']} {state} unit={s['unit'] or '-'} "
                f"head={s['head'] or '-'} status={s['status'] or '-'}"
            )
        for o in outcomes:
            print(
                f"{o.get('key')} outcome status={o.get('status') or '-'} "
                f"head={o.get('head') or '-'} path={o.get('outcome_path')}"
            )
    return 0


def _repo_slug_from_cwd() -> str | None:
    proc = _run(["git", "rev-parse", "--show-toplevel"])
    if proc.returncode != 0:
        return None
    root = Path(proc.stdout.strip())
    # Prefer the upstream remote URL, else origin.
    for remote in ("upstream", "origin"):
        url = _run(["git", "-C", str(root), "remote", "get-url", remote])
        if url.returncode == 0:
            m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?$", url.stdout.strip())
            if m:
                return f"{m.group(1)}_{m.group(2)}"
    return None


def _matching_units(key: str) -> list[str]:
    proc = _systemctl(
        "list-units",
        "--all",
        "--type=service",
        "--plain",
        "--no-legend",
        f"{UNIT_PREFIX}{key}-*",
    )
    units = []
    if proc.returncode == 0:
        for line in proc.stdout.splitlines():
            parts = line.split()
            if parts and parts[0].startswith(f"{UNIT_PREFIX}{key}-"):
                units.append(parts[0])
    return units


def _wait_dead(unit: str, pid: int, timeout: float, identity: dict | None = None) -> bool:
    deadline = time.time() + timeout
    while time.time() < deadline:
        props = unit_props(unit) if unit else {}
        active = props.get("ActiveState") in {"active", "activating", "reloading"}
        alive = pid_alive(pid)
        if alive and identity is not None:
            alive = reviewer_process_matches(pid, identity, unit)
        if not active and not alive:
            return True
        time.sleep(0.5)
    return False


def _worktree_registered(repo_root: Path, tree: Path) -> bool:
    proc = _run(["git", "-C", str(repo_root), "worktree", "list", "--porcelain"])
    if proc.returncode != 0:
        return False
    for line in proc.stdout.splitlines():
        if line == f"worktree {tree}":
            return True
    return False


def cmd_reap(args) -> int:
    state = Path(args.state_dir).expanduser().resolve()
    root = STATE_ROOT.expanduser().resolve()
    try:
        state.relative_to(root)
    except ValueError:
        print(f"refusing to reap outside {root}: {state}", file=sys.stderr)
        return 2
    if not state.exists():
        print(json.dumps({"state_dir": str(state), "state_removed": True, "already_absent": True}))
        return 0
    key = args.key or state.name
    snapshot = _session_snapshot(state)
    identity = _read_identity(state)
    units = []
    if snapshot["unit"]:
        units.append(snapshot["unit"])
    for u in _matching_units(key):
        if u not in units:
            units.append(u)
    recorded_pid = int(identity.get("pid") or 0)
    was_active = snapshot["live"]
    errors = []
    outcomes_before = {
        o["outcome_path"] for o in _list_outcomes() if o.get("key") == key
    }

    for unit in units:
        props = unit_props(unit)
        if props.get("ActiveState") in {"active", "activating", "reloading"}:
            _systemctl("stop", unit)
    if units or recorded_pid:
        for unit in units:
            pid = int(unit_props(unit).get("MainPID") or 0) or recorded_pid
            if not _wait_dead(unit, pid, args.timeout, identity):
                # Direct termination if the unit stop did not reap it. Only
                # signal a PID whose start time/cgroup still identify this
                # reviewer; a reused PID must never be killed.
                killable = {
                    p
                    for p in {int(unit_props(unit).get("MainPID") or 0), recorded_pid}
                    if p > 0 and reviewer_process_matches(p, identity, unit)
                }
                for kill_pid in killable:
                    try:
                        os.kill(kill_pid, signal.SIGTERM)
                    except OSError:
                        pass
                deadline = time.time() + min(args.timeout, 10)
                while time.time() < deadline and any(
                    reviewer_process_matches(p, identity, unit) for p in killable
                ):
                    time.sleep(0.5)
                for kill_pid in killable:
                    if reviewer_process_matches(kill_pid, identity, unit):
                        try:
                            os.kill(kill_pid, signal.SIGKILL)
                        except OSError:
                            pass
                if not _wait_dead(unit, recorded_pid, 5, identity):
                    errors.append(f"session still alive after stop: unit={unit} pid={recorded_pid}")

    status = snapshot["status"]
    head = snapshot["head"]
    outcome = None
    outcome_path = None

    if not errors and state.exists():
        repo_root = (
            Path(args.repo_root).expanduser().resolve() if args.repo_root else None
        )
        errors = _cleanup_state(state, identity, repo_root)
        if not errors:
            try:
                shutil.rmtree(state)
            except OSError as exc:
                errors.append(f"state remove failed: {exc}")

    # Collect an outcome recorded while the unit was stopping (finish ran).
    new_outcomes = [
        o
        for o in _list_outcomes()
        if o.get("key") == key and o.get("outcome_path") not in outcomes_before
    ]
    if new_outcomes:
        outcome = new_outcomes[-1]
        outcome_path = outcome.get("outcome_path")
        if not status:
            status = outcome.get("status")
        if not head:
            head = outcome.get("head")

    state_removed = not state.exists()
    print(
        json.dumps(
            {
                "key": key,
                "state_dir": str(state),
                "status": status,
                "head": head,
                "was_active": was_active,
                "stopped": True,
                "worktree_removed": state_removed or not (state / "pr").exists(),
                "state_removed": state_removed,
                "outcome": outcome,
                "outcome_path": outcome_path,
                "errors": errors,
            },
            indent=2,
        )
    )
    return 0 if not errors else 1


def cmd_ack(args) -> int:
    outcomes_root = _outcomes_dir()
    removed = []
    errors = []
    for item in args.outcome:
        path = Path(item).expanduser().resolve()
        try:
            path.relative_to(outcomes_root)
        except ValueError:
            errors.append(f"not an outcome record: {path}")
            continue
        if path.exists():
            try:
                path.unlink()
                removed.append(str(path))
            except OSError as exc:
                errors.append(f"failed to remove {path}: {exc}")
    print(json.dumps({"acked": removed, "errors": errors}, indent=2))
    return 0 if not errors else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = p.add_subparsers(dest="cmd", required=True)

    d = sub.add_parser("dispatch", help="launch a reviewer unit")
    d.add_argument("--agent", required=True, choices=sorted(AGENT_DEFAULTS))
    d.add_argument("--state-dir", required=True)
    d.add_argument("--worktree", default=None)
    d.add_argument("--repo-root", default=str(DEFAULT_REPO_ROOT))
    d.add_argument("--key", default=None)
    d.add_argument("--head-sha", required=True)
    d.add_argument("--unit", default=None)
    d.add_argument("--model", default=None)
    d.add_argument("--session-id", default=None)
    d.set_defaults(func=cmd_dispatch)

    s = sub.add_parser("status", help="local snapshot of reviewer sessions")
    s.add_argument("--repo-slug", default=None)
    s.add_argument("--format", choices=("text", "json"), default="text")
    s.set_defaults(func=cmd_status)

    r = sub.add_parser("reap", help="stop and clean one reviewer session")
    r.add_argument("--state-dir", required=True)
    r.add_argument("--repo-root", default=None)
    r.add_argument("--key", default=None)
    r.add_argument("--timeout", type=float, default=30.0)
    r.set_defaults(func=cmd_reap)

    f = sub.add_parser("finish", help="record outcome and clean up an exited session")
    f.add_argument("--state-dir", required=True)
    f.add_argument("--repo-root", default=None)
    f.add_argument("--key", default=None)
    f.add_argument("--exit-code", type=int, default=0)
    f.set_defaults(func=cmd_finish)

    a = sub.add_parser("ack", help="delete outcome records after reporting")
    a.add_argument("--outcome", action="append", required=True)
    a.set_defaults(func=cmd_ack)
    return p


def main(argv=None) -> int:
    args = build_parser().parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Command guard for detached PR reviewers.

`gh` and `git` inside a reviewer unit are routed through this wrapper (see
`write_launcher` in reviewer_session.py). It allows the read-only evidence
collection and the narrow publication operations in the Reviewer contract,
and refuses arbitrary GitHub/Git write operations. It does not restrict the
reviewer's ordinary review commands: read-only `git`/`gh api` calls and the
documented review, comment, label and close commands pass through unchanged.

    reviewer_guard.py <name> <real-binary> [args...]

A denial prints a short message to stderr and exits 2.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

MUTATION = re.compile(r"(?i)\bmutation\b")
REVIEW_PATH = re.compile(
    r"^/?repos/[^/]+/[^/]+/(pulls/\d+/reviews|issues/\d+/comments)$"
)
SAFE_GIT_CONFIG_KEYS = {
    "core.quotepath",
    "core.autocrlf",
    "core.ignorecase",
    "color.ui",
    "color.diff",
    "color.status",
    "diff.noprefix",
    "diff.renames",
    "log.date",
    "log.showSignature",
}
GIT_READ_SUBCOMMANDS = {
    "blame",
    "cat-file",
    "check-ignore",
    "describe",
    "diff",
    "diff-index",
    "diff-tree",
    "for-each-ref",
    "grep",
    "hash-object",
    "log",
    "ls-files",
    "ls-remote",
    "ls-tree",
    "merge-base",
    "name-rev",
    "rev-list",
    "rev-parse",
    "show",
    "show-ref",
    "status",
    "whatchanged",
}
GIT_FETCH_ALLOWED_FLAGS = {
    "--quiet",
    "-q",
    "--prune",
    "--tags",
    "--no-tags",
    "--no-write-fetch-head",
    "--all",
    "--depth",
    "-v",
    "--verbose",
    "--no-progress",
}
GH_READ_TOPLEVEL = {"api", "issue", "pr", "repo", "run", "workflow", "release"}
GH_READ_SUBCOMMANDS = {
    "api": None,
    "pr": {"view", "diff", "list", "status", "checks"},
    "issue": {"view", "list", "status"},
    "repo": {"view", "list"},
    "run": {"view", "list", "watch"},
    "workflow": {"view", "list"},
    "release": {"view", "list"},
}


class Denied(Exception):
    pass


def _split_global_git(argv: list[str]) -> tuple[list[str], str, list[str]]:
    """Return (prefix, subcommand, rest) after validating git globals."""
    prefix: list[str] = []
    i = 0
    while i < len(argv):
        token = argv[i]
        if token == "-C":
            if i + 1 >= len(argv):
                raise Denied("git -C requires a directory")
            prefix += [token, argv[i + 1]]
            i += 2
            continue
        if token.startswith("-C") and token != "-C":
            prefix.append(token)
            i += 1
            continue
        if token in {"--no-pager", "--no-optional-locks", "--version"}:
            if token == "--version":
                return prefix + [token], "", []
            prefix.append(token)
            i += 1
            continue
        if token == "-c":
            if i + 1 >= len(argv):
                raise Denied("git -c requires a key=value")
            key = argv[i + 1].split("=", 1)[0].strip().lower()
            if key not in SAFE_GIT_CONFIG_KEYS:
                raise Denied(f"git -c {key}=... is not allowed")
            prefix += [token, argv[i + 1]]
            i += 2
            continue
        if token.startswith("--"):
            raise Denied(f"git global option {token} is not allowed")
        return prefix, token, argv[i + 1 :]
    raise Denied("missing git subcommand")


def check_git(argv: list[str]) -> list[str]:
    prefix, sub, rest = _split_global_git(argv)
    if not sub:
        return prefix
    if sub == "fetch":
        _check_git_fetch(rest)
        return [*prefix, sub, *rest]
    if sub == "branch":
        _check_git_branch(rest)
        return [*prefix, sub, *rest]
    if sub == "remote":
        if rest and any(token not in {"-v", "--verbose"} for token in rest):
            raise Denied("git remote modification is not allowed")
        return [*prefix, sub, *rest]
    if sub == "hash-object":
        if any(token in {"-w", "--literally"} or token.startswith("-w") for token in rest):
            raise Denied("git hash-object -w is not allowed")
        return [*prefix, sub, *rest]
    if sub not in GIT_READ_SUBCOMMANDS:
        raise Denied(f"git subcommand {sub!r} is not allowed in a reviewer")
    return [*prefix, sub, *rest]


def _check_git_branch(rest: list[str]) -> None:
    write_flags = {
        "-d",
        "-D",
        "--delete",
        "-m",
        "-M",
        "--move",
        "-c",
        "-C",
        "--copy",
        "-u",
        "--set-upstream-to",
        "--unset-upstream",
        "--edit-description",
    }
    if any(token in write_flags for token in rest):
        raise Denied("git branch modification is not allowed")


def _check_git_fetch(rest: list[str]) -> None:
    for token in rest:
        if token.startswith("-"):
            if token not in GIT_FETCH_ALLOWED_FLAGS:
                raise Denied(f"git fetch option {token} is not allowed")
        elif token.startswith(("file://", "ext::")) or "::" in token:
            raise Denied("git fetch transport is not allowed")
        elif ":" in token and not token.startswith(
            ("https://", "http://", "ssh://", "git@")
        ):
            raise Denied("git fetch refspec targets are not allowed")


def _gh_method_and_path(args: list[str]) -> tuple[str, str, list[str]]:
    method = None
    path = ""
    fields: list[str] = []
    i = 0
    while i < len(args):
        token = args[i]
        if token in {"-X", "--method"} and i + 1 < len(args):
            method = args[i + 1].upper()
            i += 2
            continue
        if token.startswith("--method="):
            method = token.split("=", 1)[1].upper()
            i += 1
            continue
        if token in {"-f", "--field", "-F", "--raw-field"} and i + 1 < len(args):
            fields += [token, args[i + 1]]
            i += 2
            continue
        if token.startswith(("-f", "-F", "--field=", "--raw-field=")):
            fields.append(token)
            i += 1
            continue
        if token == "--input" or token.startswith("--input="):
            i += 1
            if token == "--input" and i < len(args):
                i += 1
            continue
        if token in {"--paginate", "--slurp", "-i", "--include", "--silent"}:
            i += 1
            continue
        if token in {"--jq", "-q", "--template", "-t"} and i + 1 < len(args):
            i += 2
            continue
        if token.startswith("-"):
            # Unknown flags on a GET are harmless; on a write we reject below
            # because only the documented publication shape is accepted.
            i += 1
            continue
        if not path:
            path = token.lstrip("/")
        i += 1
    # gh api defaults to POST when any field/input is present, unless -X GET.
    inferred = method or ("POST" if fields else "GET")
    return inferred, path, args


def _check_gh_pr(sub: str, rest: list[str]) -> None:
    if sub in {"view", "diff", "list", "status", "checks"}:
        return
    if sub == "edit":
        allowed_flags = {"--repo", "-R"}
        i = 0
        saw_ci = False
        while i < len(rest):
            token = rest[i]
            if token in allowed_flags:
                i += 2
                continue
            if token == "--add-label" and i + 1 < len(rest) and rest[i + 1] == "ci":
                saw_ci = True
                i += 2
                continue
            if token == "--add-label=ci":
                saw_ci = True
                i += 1
                continue
            if token.isdigit():
                i += 1
                continue
            raise Denied(f"gh pr edit only supports --add-label ci ({token!r})")
        if not saw_ci:
            raise Denied("gh pr edit only supports --add-label ci")
        return
    if sub == "close":
        allowed_flags = {"--repo", "-R"}
        i = 0
        while i < len(rest):
            token = rest[i]
            if token in allowed_flags:
                i += 2
                continue
            if token.isdigit():
                i += 1
                continue
            raise Denied(f"gh pr close option {token!r} is not allowed")
        return
    raise Denied(f"gh pr {sub!r} is not allowed in a reviewer")


def check_gh(argv: list[str]) -> list[str]:
    if not argv:
        raise Denied("gh requires a subcommand")
    if argv[0] in {"--version", "version", "--help", "-h"}:
        return argv
    if argv[0] == "auth":
        if len(argv) >= 2 and argv[1] == "status":
            return argv
        raise Denied("gh auth is not allowed in a reviewer")
    top = argv[0]
    sub = argv[1] if len(argv) > 1 else ""
    if top == "api":
        method, path, original = _gh_method_and_path(argv[1:])
        if path == "graphql":
            joined = " ".join(original)
            if MUTATION.search(joined):
                raise Denied("GraphQL mutations are not allowed in a reviewer")
            return argv
        if method == "GET":
            return argv
        if method == "POST" and REVIEW_PATH.match(path):
            return argv
        raise Denied(f"gh api {method} {path or argv[1:]!r} is not allowed in a reviewer")
    if top in GH_READ_TOPLEVEL:
        allowed = GH_READ_SUBCOMMANDS.get(top)
        if top == "pr":
            if not sub:
                raise Denied("gh pr requires a subcommand")
            _check_gh_pr(sub, argv[2:])
            return argv
        if top == "issue":
            if sub not in GH_READ_SUBCOMMANDS["issue"]:
                raise Denied(f"gh issue {sub!r} is not allowed in a reviewer")
            return argv
        if allowed is not None and sub not in allowed:
            raise Denied(f"gh {top} {sub!r} is not allowed in a reviewer")
        if allowed is None:
            return argv
        return argv
    raise Denied(f"gh {top!r} is not allowed in a reviewer")


def allow_argv(name: str, argv: list[str]) -> list[str]:
    if name == "git":
        return check_git(argv)
    if name == "gh":
        return check_gh(argv)
    raise Denied(f"unsupported guard target: {name}")


def _git_env() -> dict[str, str]:
    env = os.environ.copy()
    for key in (
        "GIT_EXTERNAL_DIFF",
        "GIT_SSH",
        "GIT_SSH_COMMAND",
        "GIT_ASKPASS",
        "GIT_EXEC_PATH",
        "GIT_CONFIG",
        "GIT_CONFIG_GLOBAL",
        "GIT_CONFIG_SYSTEM",
        "GIT_OBJECT_DIRECTORY",
        "GIT_ALTERNATE_OBJECT_DIRECTORIES",
        "GIT_WORK_TREE",
        "GIT_DIR",
    ):
        env.pop(key, None)
    for key in list(env):
        if key.startswith("GIT_CONFIG_"):
            env.pop(key, None)
    return env


def main() -> int:
    if len(sys.argv) < 3:
        print("usage: reviewer_guard.py <gh|git> <real-binary> [args...]", file=sys.stderr)
        return 2
    name, real, args = sys.argv[1], sys.argv[2], sys.argv[3:]
    try:
        checked = allow_argv(name, args)
    except Denied as exc:
        print(f"reviewer guard: {exc}", file=sys.stderr)
        return 2
    env = _git_env() if name == "git" else os.environ.copy()
    try:
        proc = subprocess.run([real, *checked], env=env, check=False)
    except OSError as exc:
        print(f"reviewer guard: cannot run {real}: {exc}", file=sys.stderr)
        return 126
    return proc.returncode


if __name__ == "__main__":
    raise SystemExit(main())

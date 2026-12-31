#!/usr/bin/env python3
"""Scan open issues for stale code references against a target Git ref.

    python3 scripts/scan_stale_refs.py --scan scan.json [--ref upstream/main]
        [--repo-root .] [--kind bug] [--only-candidates] [--format json|text]

The script is deterministic and read-only: it never calls GitHub and never
writes to the repository. It extracts repository file paths, CLI flags,
environment variables and identifier-like symbols cited by each issue body,
then checks them against the local target ref:

  * existing paths are reported as present;
  * missing paths get the latest deletion commit on the target ref (commit,
    date, subject, PR number) and any same-basename paths that still exist;
  * symbols are searched with `git grep` across the target tree.

An issue is flagged `candidate` when at least one cited path or symbol is
missing on the target ref. The output is evidence for semantic review, not a
close decision: a moved path, a removed feature, or a redesigned replacement
must be checked by reading the current code before closing.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

PATH_EXTENSIONS = (
    "py|go|ts|tsx|js|jsx|json|ya?ml|toml|sh|md|css|scss|html|sql|proto|txt|cfg|ini|env|lock"
)
PATH_RE = re.compile(
    rf"(?<![\w/.:-])((?:\./)?(?:[A-Za-z0-9_.-]+/)+[A-Za-z0-9_.-]+\.(?:{PATH_EXTENSIONS}))"
)
FLAG_RE = re.compile(r"(?<![\w-])(--[a-z0-9][a-z0-9-]{1,})")
ENV_RE = re.compile(r"\b([A-Z][A-Z0-9]*(?:_[A-Z0-9]+)+)\b")
INLINE_CODE_RE = re.compile(r"`([^`\n]{1,120})`")
FUNC_DECL_RE = re.compile(
    r"\b(?:def|func|function|class|type)\s+([A-Za-z_][A-Za-z0-9_]*)\b"
)
CAMEL_OR_SNAKE_RE = re.compile(
    r"^(?:[a-z][a-z0-9]*(?:_[a-z0-9]+)+|[a-z][a-z0-9]*[A-Z][A-Za-z0-9]*|[A-Z][a-z0-9]+[A-Z][A-Za-z0-9]*)$"
)
HEADING_RE = re.compile(r"(?m)^#{1,6}[ \t]+(.+?)[ \t]*$")
PR_NUMBER_RE = re.compile(r"\(#(\d+)\)|#(\d+)\b")
COMMIT_FIELD_RE = re.compile(
    r"(?im)^#{1,6}[ \t]*(?:ragflow[ \t]+)?(?:workspace[ \t]+)?(?:code[ \t]+)?"
    r"(?:commit[ \t]+id|image[ \t]+version|version)[ \t]*$"
)
STOP_IDENTIFIERS = {
    "admin", "password", "password123", "admin_email", "ragflow",
    "getenv", "os", "python", "markdown", "json", "yaml", "true", "false",
    "none", "null", "def", "return", "raise", "import", "from", "if", "else",
    "for", "while", "and", "or", "not", "in", "is", "with", "as", "try",
    "except", "finally", "pass", "class", "self", "this", "const", "let",
    "var", "function", "func", "type", "struct", "interface", "string",
    "error", "nil", "err", "ctx", "context", "http", "https", "api", "url",
    "id", "ids", "name", "value", "data", "file", "files", "path", "paths",
    "body", "request", "response", "client", "server", "service", "handler",
}


def _run_git(repo_root: str, args: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(
        ["git", "-C", repo_root, *args], capture_output=True, text=True,
    )
    if check and result.returncode != 0:
        raise RuntimeError(
            f"git {' '.join(args[:4])} failed (exit {result.returncode}): "
            f"{(result.stderr or result.stdout).strip()[:500]}"
        )
    return result


def resolve_ref(repo_root: str, explicit: str | None = None) -> str:
    candidates = [explicit] if explicit else ["upstream/main", "origin/main"]
    for candidate in candidates:
        if not candidate:
            continue
        result = _run_git(repo_root, ["rev-parse", "--verify", "--quiet", f"{candidate}^{{commit}}"], check=False)
        if result.returncode == 0:
            return candidate
    raise RuntimeError(
        f"cannot resolve target ref {candidates!r}; fetch the target branch first or pass --ref"
    )


def extract_paths(title: str, body: str) -> list[str]:
    text = f"{title}\n{body or ''}"
    paths: list[str] = []
    raw_paths = []
    for match in PATH_RE.finditer(text):
        raw = match.group(1).strip().strip("`'\".,;:()[]{}<>")
        if raw.startswith("./"):
            raw = raw[2:]
        if not raw or "://" in raw or raw.startswith("/"):
            continue
        if raw not in raw_paths:
            raw_paths.append(raw)
    known = set(raw_paths)
    for raw in raw_paths:
        # Drop diff prefixes (a/path, b/path) when the real path is also cited.
        if raw.startswith(("a/", "b/")) and raw[2:] in known:
            continue
        paths.append(raw)
    return paths


def extract_symbols(title: str, body: str) -> list[dict[str, str]]:
    text = f"{title}\n{body or ''}"
    found: list[dict[str, str]] = []
    seen: set[str] = set()

    def add(symbol: str, kind: str) -> None:
        symbol = symbol.strip().strip(".,;:()[]{}<>")
        if not symbol or symbol in seen:
            return
        if len(symbol) < 3 or symbol.lower() in STOP_IDENTIFIERS:
            return
        seen.add(symbol)
        found.append({"symbol": symbol, "type": kind})

    for match in FLAG_RE.finditer(text):
        add(match.group(1), "flag")
    for match in ENV_RE.finditer(text):
        add(match.group(1), "env")
    for match in FUNC_DECL_RE.finditer(text):
        add(match.group(1), "identifier")
    for match in INLINE_CODE_RE.finditer(text):
        code = match.group(1).strip()
        if "/" in code or "." in code or " " in code:
            continue
        if CAMEL_OR_SNAKE_RE.match(code):
            add(code, "identifier")
    return found[:50]


def extract_heading_fields(body: str) -> dict[str, str]:
    """Read the first value line of structured commit/version headings."""
    fields: dict[str, str] = {}
    lines = (body or "").splitlines()
    for index, line in enumerate(lines):
        match = HEADING_RE.match(line)
        if not match or not COMMIT_FIELD_RE.match(line):
            continue
        label = match.group(1).strip().lower()
        value = ""
        for candidate in lines[index + 1:]:
            if HEADING_RE.match(candidate):
                break
            if candidate.strip():
                value = candidate.strip()[:160]
                break
        key = "workspace_commit" if "commit" in label else "image_version"
        if value and key not in fields:
            fields[key] = value
    return fields


def _tree_paths(repo_root: str, ref: str) -> list[str]:
    result = _run_git(repo_root, ["ls-tree", "-r", "--name-only", ref])
    return [line for line in result.stdout.splitlines() if line]


def _deletion_info(repo_root: str, ref: str, path: str, repo: str) -> dict[str, Any] | None:
    result = _run_git(
        repo_root,
        ["log", "--no-renames", "--diff-filter=D", "--format=%H%x00%cI%x00%s", ref, "--", path],
        check=False,
    )
    if result.returncode != 0 or not result.stdout.strip():
        return None
    first = result.stdout.splitlines()[0]
    parts = first.split("\x00")
    if len(parts) < 3:
        return None
    commit, date, subject = parts[0], parts[1], "\x00".join(parts[2:])
    match = PR_NUMBER_RE.search(subject)
    pr = int(match.group(1) or match.group(2)) if match else None
    return {
        "commit": commit,
        "date": date,
        "subject": subject,
        "pr": pr,
        "pr_url": f"https://github.com/{repo}/pull/{pr}" if pr else None,
    }


def _symbol_variants(symbol: str, kind: str) -> list[str]:
    if kind == "flag":
        name = symbol.lstrip("-")
        return [symbol, name]
    return [symbol]


def _grep_symbol(repo_root: str, ref: str, symbol: str, kind: str = "identifier") -> dict[str, Any]:
    files: list[str] = []
    errors: list[str] = []
    prefix = f"{ref}:"
    for pattern in _symbol_variants(symbol, kind):
        result = _run_git(
            repo_root,
            ["grep", "-l", "-F", "-e", pattern, ref, "--"],
            check=False,
        )
        if result.returncode == 1:
            continue
        if result.returncode != 0:
            errors.append((result.stderr or result.stdout).strip()[:200])
            continue
        for line in result.stdout.splitlines():
            path = line[len(prefix):] if line.startswith(prefix) else line
            if path and path not in files:
                files.append(path)
    if errors and not files:
        return {
            "found_on_main": False,
            "files": [],
            "match_count": 0,
            "error": "; ".join(errors),
        }
    return {"found_on_main": bool(files), "files": files[:5], "match_count": len(files)}


def analyze_scan(
    scan: dict[str, Any],
    repo_root: str,
    ref: str,
    *,
    kind: str = "bug",
    only_candidates: bool = False,
    workers: int = 8,
) -> dict[str, Any]:
    repo = scan.get("repo") or ""
    issues = scan.get("issues") or []
    if kind != "all":
        issues = [issue for issue in issues if issue.get("kind") == kind]

    ref_sha = _run_git(repo_root, ["rev-parse", f"{ref}^{{commit}}"]).stdout.strip()
    tree = _tree_paths(repo_root, ref)
    tree_set = set(tree)
    by_basename: dict[str, list[str]] = {}
    for path in tree:
        by_basename.setdefault(Path(path).name, []).append(path)

    prepared: list[dict[str, Any]] = []
    all_symbols: dict[str, dict[str, str]] = {}
    for issue in issues:
        title = issue.get("title") or ""
        body = issue.get("body") or ""
        paths = extract_paths(title, body)
        symbols = extract_symbols(title, body)
        for symbol in symbols:
            all_symbols.setdefault(symbol["symbol"], symbol)
        prepared.append({
            "issue": issue,
            "paths": paths,
            "symbols": symbols,
        })

    symbol_results: dict[str, dict[str, Any]] = {}
    if all_symbols:
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = {
                symbol: pool.submit(
                    _grep_symbol, repo_root, ref, symbol, all_symbols[symbol].get("type", "identifier"),
                )
                for symbol in all_symbols
            }
            for symbol, future in futures.items():
                symbol_results[symbol] = future.result()

    path_cache: dict[str, dict[str, Any]] = {}
    results: list[dict[str, Any]] = []
    for entry in prepared:
        issue = entry["issue"]
        path_rows = []
        missing_paths = []
        for path in entry["paths"]:
            if path not in path_cache:
                if path in tree_set:
                    path_cache[path] = {
                        "path": path,
                        "exists_on_main": True,
                        "deleted": None,
                        "same_basename_paths": [],
                    }
                else:
                    deletion = _deletion_info(repo_root, ref, path, repo)
                    same = [
                        candidate for candidate in by_basename.get(Path(path).name, [])
                        if candidate != path
                    ][:5]
                    path_cache[path] = {
                        "path": path,
                        "exists_on_main": False,
                        "deleted": deletion,
                        "same_basename_paths": same,
                    }
            row = path_cache[path]
            path_rows.append(row)
            if not row["exists_on_main"]:
                missing_paths.append(path)

        symbol_rows = []
        missing_symbols = []
        for symbol in entry["symbols"]:
            result = symbol_results.get(symbol["symbol"], {})
            row = {
                "symbol": symbol["symbol"],
                "type": symbol["type"],
                "found_on_main": bool(result.get("found_on_main")),
                "files": result.get("files", []),
                "match_count": int(result.get("match_count") or 0),
            }
            if result.get("error"):
                row["error"] = result["error"]
            symbol_rows.append(row)
            if not row["found_on_main"]:
                missing_symbols.append(symbol["symbol"])

        signals: list[str] = []
        if missing_paths:
            signals.append("missing_path")
        if any(row.get("deleted") for row in path_rows):
            signals.append("deleted_path")
        if missing_symbols:
            signals.append("missing_symbol")
        candidate = bool(missing_paths or missing_symbols)
        if only_candidates and not candidate:
            continue
        heading_fields = extract_heading_fields(issue.get("body") or "")
        results.append({
            "number": issue.get("number"),
            "title": issue.get("title") or "",
            "kind": issue.get("kind") or "",
            "author": issue.get("author"),
            "created_at": issue.get("created_at"),
            "updated_at": issue.get("updated_at"),
            "url": issue.get("url"),
            "reported_versions": issue.get("reported_versions") or [],
            "workspace_commit": heading_fields.get("workspace_commit"),
            "image_version": heading_fields.get("image_version"),
            "paths": path_rows,
            "symbols": symbol_rows,
            "missing_paths": missing_paths,
            "missing_symbols": missing_symbols,
            "signals": signals,
            "candidate": candidate,
        })

    results.sort(key=lambda item: int(item.get("number") or 0))
    return {
        "repo": repo,
        "ref": ref,
        "ref_sha": ref_sha,
        "kind": kind,
        "total": len(prepared),
        "candidates": sum(1 for item in results if item["candidate"]),
        "issues": results,
    }


def render_text(report: dict[str, Any]) -> str:
    lines = [
        f"# {report['repo']} ref={report['ref']} ({report['ref_sha']})"
        f" issues={report['total']} candidates={report['candidates']}",
    ]
    for item in report["issues"]:
        marker = "CANDIDATE" if item["candidate"] else "ok"
        lines.append(f"#{item['number']} [{marker}] {item['title']}")
        for path in item["paths"]:
            if path["exists_on_main"]:
                lines.append(f"  path {path['path']}: exists")
            else:
                deletion = path.get("deleted")
                if deletion:
                    pr = f" PR #{deletion['pr']}" if deletion.get("pr") else ""
                    lines.append(
                        f"  path {path['path']}: MISSING; deleted {deletion['commit'][:10]}"
                        f" {deletion['date']}{pr}: {deletion['subject']}"
                    )
                else:
                    lines.append(f"  path {path['path']}: MISSING; no deletion commit on {report['ref']}")
                if path.get("same_basename_paths"):
                    lines.append(f"    same basename: {', '.join(path['same_basename_paths'])}")
        for symbol in item["symbols"]:
            state = "found" if symbol["found_on_main"] else "MISSING"
            files = f" files={','.join(symbol['files'])}" if symbol["files"] else ""
            lines.append(f"  {symbol['type']} {symbol['symbol']}: {state}{files}")
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scan", required=True, help="scan_issues.py JSON report")
    parser.add_argument("--repo-root", default=".", help="Git checkout root (default: current directory)")
    parser.add_argument("--ref", help="target Git ref (default: upstream/main, else origin/main)")
    parser.add_argument("--kind", choices=("all", "bug", "question", "feature", "other"), default="bug")
    parser.add_argument("--only-candidates", action="store_true")
    parser.add_argument("--workers", type=int, default=8)
    parser.add_argument("--format", choices=("json", "text"), default="json")
    args = parser.parse_args(argv)

    try:
        with open(args.scan, encoding="utf-8") as handle:
            scan = json.load(handle)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"cannot read scan report: {exc}", file=sys.stderr)
        return 2
    if not isinstance(scan, dict) or not isinstance(scan.get("issues"), list):
        print("scan report is not a scan_issues.py JSON report", file=sys.stderr)
        return 2
    try:
        repo_root = _run_git(args.repo_root, ["rev-parse", "--show-toplevel"]).stdout.strip()
        ref = resolve_ref(repo_root, args.ref)
        report = analyze_scan(
            scan, repo_root, ref,
            kind=args.kind,
            only_candidates=args.only_candidates,
            workers=args.workers,
        )
    except RuntimeError as exc:
        print(f"stale-ref scan failed: {exc}", file=sys.stderr)
        return 1
    if args.format == "json":
        print(json.dumps(report, ensure_ascii=False, indent=2))
    else:
        print(render_text(report))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

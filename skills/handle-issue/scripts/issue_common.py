#!/usr/bin/env python3
"""Shared helpers for the handle-issue scripts.

Pure functions only: no network, no gh calls, no filesystem writes. The
command-line scripts build on these helpers so that issue classification,
version extraction and time windows stay deterministic and unit-testable.
"""

from __future__ import annotations

import calendar
import datetime as dt
import re
import subprocess
from typing import Any

VERSION_TOKEN_RE = re.compile(
    r"(?<![0-9A-Za-z.])[vV]?\s?\.?\s?"
    r"(0\.\d+(?:\.\d+)*(?:[-_+][0-9A-Za-z][0-9A-Za-z.]*)?)"
)
VERSION_CONTEXT_RE = re.compile(
    r"(?i)ragflow|version|image|docker|deploy|release|using|running|tested|"
    r"upgrade|\bv\b|环境|版本|部署|升级|镜像|使用"
)
FIELD_HEADING_RE = re.compile(
    r"(?im)^#{1,6}[ \t]*(?:ragflow[ \t]+)?(?:image[ \t]+)?(?:workspace[ \t]+)?"
    r"version\b[^\n]*$"
)
INLINE_FIELD_RE = re.compile(
    r"(?im)^[ \t]*(?:\*\*|__)?[ \t]*(?:ragflow[ \t]+)?(?:image[ \t]+)?"
    r"(?:workspace[ \t]+)?version[ \t]*(?:\*\*|__)?[ \t]*[:：][ \t]*(.+)$"
)
NEXT_HEADING_RE = re.compile(r"(?m)^#{1,6}[ \t]")
GITHUB_REMOTE_RE = re.compile(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?/?$")


def issue_kind(title: str | None) -> str:
    """Classify an issue from its title using the repository's title markers."""
    text = (title or "").lower()
    if "[bug]" in text:
        return "bug"
    if "[question]" in text:
        return "question"
    if "feature request" in text:
        return "feature"
    return "other"


def parse_time(value: str | None) -> dt.datetime | None:
    if not value:
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def format_time(value: dt.datetime) -> str:
    return value.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def subtract_months(when: dt.datetime, months: int) -> dt.datetime:
    """Subtract calendar months in UTC, clamping the day to the target month."""
    if months < 0:
        raise ValueError("months must be non-negative")
    total = when.year * 12 + (when.month - 1) - months
    year, month = divmod(total, 12)
    month += 1
    day = min(when.day, calendar.monthrange(year, month)[1])
    return when.replace(year=year, month=month, day=day)


def normalize_version_token(raw: str) -> str:
    return re.sub(r"\s+", "", raw.strip())


def looks_like_version_token(token: str) -> bool:
    """Reject decimals (0.553) and over-high minor numbers that are not releases."""
    match = re.search(r"(?<![0-9])0\.(\d+)", token)
    if not match:
        return False
    minor = match.group(1)
    if len(minor) > 1 and minor.startswith("0"):
        return False
    return int(minor) <= 30


def version_bucket(token: str) -> str:
    match = re.search(r"(?<![0-9])0\.(\d+)", token)
    if not match:
        return "unknown"
    minor = int(match.group(1))
    if minor <= 19:
        return "0.8–0.19"
    if minor <= 25:
        return "0.20–0.25"
    if minor == 26:
        return "0.26.x"
    if minor == 27:
        return "0.27.x"
    return f"0.{minor}.x"


def _version_fields(body: str) -> list[str]:
    """Return values of structured version fields and inline version lines."""
    fields: list[str] = []
    for match in FIELD_HEADING_RE.finditer(body):
        start = match.end()
        next_heading = NEXT_HEADING_RE.search(body, start)
        end = next_heading.start() if next_heading else len(body)
        value = body[start:end].strip()
        if value:
            fields.append(value[:400])
    for match in INLINE_FIELD_RE.finditer(body):
        value = match.group(1).strip()
        if value:
            fields.append(value[:400])
    return fields


def extract_version_fields(body: str | None) -> list[str]:
    return _version_fields(body or "")


def extract_versions(title: str | None, body: str | None) -> list[dict[str, Any]]:
    """Extract under-1.0 version mentions with context.

    Each mention reports whether it came from the structured version field and
    whether the surrounding text has an explicit version/deployment keyword.
    Historical comparisons and other-component versions are kept as evidence so
    the caller can review them instead of being silently dropped.
    """
    title = title or ""
    body = body or ""
    text = f"{title}\n{body}"
    mentions: list[dict[str, Any]] = []
    index: dict[str, int] = {}

    for field in _version_fields(body):
        for match in VERSION_TOKEN_RE.finditer(field):
            token = normalize_version_token(match.group(0))
            if token in index or not looks_like_version_token(token):
                continue
            context = " ".join(field[max(0, match.start() - 90):match.end() + 90].split())
            index[token] = len(mentions)
            mentions.append({
                "token": token,
                "under_1": True,
                "in_version_field": True,
                "context_has_keyword": True,
                "context": context[:240],
            })

    for match in VERSION_TOKEN_RE.finditer(text):
        token = normalize_version_token(match.group(0))
        if not looks_like_version_token(token):
            continue
        context = " ".join(text[max(0, match.start() - 90):match.end() + 90].split())
        keyword = bool(VERSION_CONTEXT_RE.search(context))
        existing = index.get(token)
        if existing is not None:
            if not mentions[existing]["in_version_field"] and keyword and not mentions[existing]["context_has_keyword"]:
                mentions[existing] = {
                    "token": token,
                    "under_1": True,
                    "in_version_field": False,
                    "context_has_keyword": True,
                    "context": context[:240],
                }
            continue
        index[token] = len(mentions)
        mentions.append({
            "token": token,
            "under_1": True,
            "in_version_field": False,
            "context_has_keyword": keyword,
            "context": context[:240],
        })
    return mentions


def reported_versions(mentions: list[dict[str, Any]]) -> list[str]:
    """Unique under-1.0 tokens that look like the reporter's own version."""
    tokens: list[str] = []
    for mention in mentions:
        if not mention.get("under_1"):
            continue
        if not (mention.get("in_version_field") or mention.get("context_has_keyword")):
            continue
        if mention["token"] not in tokens:
            tokens.append(mention["token"])
    return tokens


def parse_github_repo(url: str | None) -> str | None:
    if not url:
        return None
    match = GITHUB_REMOTE_RE.search(url.strip())
    if not match:
        return None
    repo = match.group(1)
    if repo.endswith(".git"):
        repo = repo[:-4]
    return repo


def run_command(cmd: list[str], *, check: bool = True) -> subprocess.CompletedProcess[str]:
    result = subprocess.run(cmd, capture_output=True, text=True)
    if check and result.returncode != 0:
        detail = (result.stderr or result.stdout or "").strip()
        raise RuntimeError(f"{' '.join(cmd[:3])} failed (exit {result.returncode}): {detail[:500]}")
    return result


def git_remote_url(remote: str) -> str | None:
    result = subprocess.run(
        ["git", "remote", "get-url", remote],
        capture_output=True, text=True,
    )
    if result.returncode != 0:
        return None
    return result.stdout.strip() or None


def resolve_repo(explicit: str | None = None) -> str:
    """Resolve owner/repo from upstream, falling back to origin."""
    if explicit:
        if "/" not in explicit:
            raise SystemExit(f"invalid --repo value: {explicit!r} (expected owner/repo)")
        return explicit.strip().rstrip("/")
    for remote in ("upstream", "origin"):
        repo = parse_github_repo(git_remote_url(remote))
        if repo:
            return repo
    raise SystemExit(
        "cannot resolve GitHub repository: no GitHub URL on the upstream or origin remote"
    )

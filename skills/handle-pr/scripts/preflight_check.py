#!/usr/bin/env python3
"""Check the external tools the handle-pr skill needs.

    python3 scripts/preflight_check.py [--json]

Exits 0 when every required dependency is usable, 1 otherwise. Checks only the
environment; it never reads a PR or contacts GitHub.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

JSCPD_VERSION = b"jscpd 5.4.4"
OCR_SKILL_NAMES = ("open-code-review-delegate",)
OCR_SKILL_ROOTS = (
    Path.home() / ".agents" / "skills",
    Path.home() / ".codebuddy" / "skills",
)


def _agent_path(name: str) -> str | None:
    override = os.environ.get(f"HANDLE_PR_{name.upper()}_BIN")
    if override and Path(override).exists():
        return override
    return shutil.which(name)


def check() -> list[dict]:
    items: list[dict] = []

    def add(name: str, ok: bool, detail: str = "", required: bool = True) -> None:
        items.append({"name": name, "ok": ok, "detail": detail, "required": required})

    add("python3", sys.version_info >= (3, 8), sys.version.split()[0])
    for tool in ("git", "gh", "jq", "systemctl", "systemd-run"):
        path = shutil.which(tool)
        add(tool, bool(path), path or "not found")

    codebuddy = _agent_path("codebuddy")
    codex = _agent_path("codex")
    add("agent (codebuddy or codex)", bool(codebuddy or codex),
        f"codebuddy={codebuddy or '-'} codex={codex or '-'}")

    jscpd = Path(
        os.environ.get("HANDLE_PR_JSCPD", str(Path.home() / ".local/bin/jscpd"))
    )
    version = ""
    ok = jscpd.is_file() and os.access(jscpd, os.X_OK)
    if ok:
        try:
            version = subprocess.check_output(
                [str(jscpd), "--version"], timeout=10
            ).strip().decode(errors="replace")
        except (OSError, subprocess.SubprocessError) as exc:
            ok = False
            version = str(exc)
    add("jscpd", ok and version.encode() == JSCPD_VERSION,
        "ready" if ok and version.encode() == JSCPD_VERSION else "not found or unsupported")

    ocr_found = None
    for root in OCR_SKILL_ROOTS:
        for name in OCR_SKILL_NAMES:
            candidate = root / name / "SKILL.md"
            if candidate.is_file():
                ocr_found = str(candidate)
                break
        if ocr_found:
            break
    add("skill open-code-review-delegate", bool(ocr_found),
        ocr_found or "SKILL.md not found under ~/.agents/skills or ~/.codebuddy/skills")
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    items = check()
    failed = [i for i in items if i["required"] and not i["ok"]]
    if args.json:
        print(json.dumps({"ok": not failed, "checks": items}, indent=2))
    else:
        for item in items:
            mark = "ok" if item["ok"] else "MISSING"
            print(f"[{mark}] {item['name']}: {item['detail']}")
        if failed:
            print(f"\n{len(failed)} required dependency check(s) failed", file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())

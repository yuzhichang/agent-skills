#!/usr/bin/env python3
"""Check the local tools the handle-issue skill needs.

    python3 scripts/preflight_check.py [--json]

Exits 0 when every required dependency is usable, 1 otherwise. Checks only the
environment; it never reads an issue or contacts GitHub.
"""

from __future__ import annotations

import argparse
import json
import shutil
import subprocess
import sys


def check() -> list[dict]:
    items: list[dict] = []

    def add(name: str, ok: bool, detail: str = "") -> None:
        items.append({"name": name, "ok": ok, "detail": detail})

    add("python3", sys.version_info >= (3, 8), sys.version.split()[0])
    for tool in ("git", "gh"):
        path = shutil.which(tool)
        ok = bool(path)
        detail = path or "not found"
        if ok and tool == "gh":
            result = subprocess.run(
                ["gh", "auth", "status"], capture_output=True, text=True,
            )
            ok = result.returncode == 0
            detail = path if ok else (result.stderr or result.stdout or "not authenticated").strip()[:200]
        add(tool, ok, detail)
    return items


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args()
    items = check()
    ok = all(item["ok"] for item in items)
    if args.json:
        print(json.dumps({"ok": ok, "items": items}, ensure_ascii=False, indent=2))
    else:
        for item in items:
            print(f"{'OK' if item['ok'] else 'MISSING'} {item['name']}: {item['detail']}")
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())

#!/usr/bin/python3 -I
"""Run trusted jscpd on the full head. The reviewer checks diff attribution."""

import io
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

CC_LIMIT = 15
SIMILARITY_LIMIT = 0.85
JSCPD = Path.home() / ".local/bin/jscpd"
SCAN_ERRORS = (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError)

# Function extractors and component script blocks in jscpd 5.4.4.
EXTENSIONS = {
    "javascript": "js es es6 mjs cjs",
    "javascriptreact": "jsx",
    "typescript": "ts mts cts",
    "typescriptreact": "tsx",
    "python": "py pyi pyx pxd pxi",
    "go": "go",
    "rust": "rs",
    "c": "c z80",
    "cpp": "h cpp c++ cc cxx cppm ixx hpp h++ hh hxx ipp tpp inl",
    "csharp": "cs csx",
    "java": "java",
    "kotlin": "kt kts",
    "scala": "scala sbt",
    "php": "php phtml",
    "ruby": "rb rake gemspec ru podspec jbuilder thor",
    "swift": "swift",
    "vue": "vue",
    "svelte": "svelte",
    "astro": "astro",
}
LANGUAGES = {ext: lang for lang, group in EXTENSIONS.items() for ext in group.split()}
RUBY_FILES = [
    "Berksfile",
    "Brewfile",
    "Capfile",
    "Dangerfile",
    "Fastfile",
    "Gemfile",
    "Guardfile",
    "Podfile",
    "Rakefile",
    "Thorfile",
    "Vagrantfile",
]


def packet(method, params=None, number=None):
    message = {"jsonrpc": "2.0", "method": method, "params": params}
    if number is not None:
        message["id"] = number
    body = json.dumps(message, ensure_ascii=False).encode()
    return b"Content-Length: %d\r\n\r\n" % len(body) + body


def diagnostics(workspace, documents, gaps):
    initialize = {
        "processId": None,
        "rootUri": workspace.as_uri(),
        "capabilities": {"general": {"positionEncodings": ["utf-8"]}},
        "initializationOptions": {
            "health": {"complexFile": 1},
            "lsp": {"complexity": {"enabled": True, "functionLimit": 0}},
        },
    }
    requests = [packet("initialize", initialize, 1), packet("initialized", {})]
    pending = {}
    for path, language, text in documents:
        uri = (workspace / path).as_uri()
        pending[uri] = path
        doc = {"uri": uri, "version": 1, "languageId": language, "text": text}
        requests.append(packet("textDocument/didOpen", {"textDocument": doc}))
        requests.append(packet("textDocument/didClose", {"textDocument": {"uri": uri}}))
    requests.extend([packet("shutdown", None, 2), packet("exit")])
    # Avoid building a second clone index in the empty LSP workspace.
    result = subprocess.run(
        [
            JSCPD,
            "--lsp",
            "--lsp-analyses",
            "complexity",
            "--workers",
            "1",
            "--min-tokens",
            "1000000",
            "--max-size",
            "4mb",
        ],
        cwd=workspace,
        input=b"".join(requests),
        stdout=subprocess.PIPE,
        check=True,
        timeout=90,
    )
    stream = io.BytesIO(result.stdout)
    replies = {}
    while header := stream.readline():
        size = int(header.removeprefix(b"Content-Length: "))
        if stream.readline() != b"\r\n":
            raise ValueError("Invalid jscpd response header")
        message = json.loads(stream.read(size))
        if "error" in message:
            raise ValueError(message["error"])
        if "id" in message:
            replies[message["id"]] = message["result"]
        if message.get("method") != "textDocument/publishDiagnostics":
            continue
        params = message["params"]
        if params.get("version") != 1:  # didClose clears diagnostics without a version.
            continue
        path = pending.pop(params["uri"])
        findings = params["diagnostics"]
        if not findings:
            gaps.append(f"Missing complexity diagnostics for {path}")
        for diagnostic in findings:
            if diagnostic["code"] == "jscpd/complex-file":
                continue
            match = re.fullmatch(
                r"Complexity (\d+) in (.*), over the limit of 0", diagnostic["message"], re.DOTALL
            )
            if diagnostic["code"] != "jscpd/complex-function" or not match:
                raise ValueError(f"Unexpected diagnostic in {path}")
            start = diagnostic["range"]["start"]
            cc = int(match[1])
            yield {
                "path": path,
                "name": match[2],
                "line": start["line"] + 1,
                "byteColumn": start["character"] + 1,
                "cc": cc,
                "over": cc > CC_LIMIT,
            }
    if replies.keys() != {1, 2} or replies[1]["capabilities"]["positionEncoding"] != "utf-8":
        raise ValueError("Incomplete jscpd session or incorrect position encoding")
    gaps.extend(f"Missing document response for {path}" for path in pending.values())


def batches(tree, gaps):
    batch = []
    size = 0
    for folder, dirs, files in tree.walk(on_error=lambda error: gaps.append(str(error))):
        if ".git" in dirs:
            dirs.remove(".git")
        for name in files:
            source = folder / name
            lang = "ruby" if name in RUBY_FILES else LANGUAGES.get(source.suffix[1:].lower())
            if not lang or source.is_symlink():
                continue
            path = str(source.relative_to(tree))
            try:
                if source.stat().st_size > 4 * 1024 * 1024:
                    gaps.append(f"{path}: over 4 MiB")
                    continue
                data = source.read_bytes()
                text = data.decode()
            except (OSError, UnicodeError) as error:
                gaps.append(f"{path}: {error}")
                continue
            batch.append((path, lang, text))
            size += len(data)
            if len(batch) >= 256 or size >= 4 * 1024 * 1024:
                yield batch
                batch = []
                size = 0
    if batch:
        yield batch


def pairs(tree, run):
    subprocess.run(
        [
            JSCPD,
            "--config",
            "/dev/stdin",
            "--workers",
            "2",
            "--no-gitignore",
            f"--similarity={min(0.8, SIMILARITY_LIMIT)}",
            "--reporters",
            "json",
            "--output",
            run,
            tree,
        ],
        input=b"{}",
        cwd=run,
        stdout=subprocess.DEVNULL,
        timeout=180,
        check=True,
    )
    report = json.loads((run / "jscpd-report.json").read_bytes())
    total = report["statistics"]["total"]
    if not total["sources"] or len(report["duplicates"]) != total["clones"]:
        raise ValueError("Empty or incomplete clone scan")
    for pair in report["duplicates"]:
        score = 1.0 if pair["kind"] == "exact" else pair["similarity"]
        if pair["kind"] not in ("exact", "similar") or not 0 <= score <= 1:
            raise ValueError("Invalid similarity ratio")
        yield {
            "kind": pair["kind"],
            "firstFile": pair["firstFile"],
            "secondFile": pair["secondFile"],
            "similarity": score,
            "over": score > SIMILARITY_LIMIT,
        }


def main(state):
    tree = state / "pr"
    if not tree.is_dir() or tree.is_symlink() or JSCPD.resolve().is_relative_to(tree):
        raise ValueError("Expected reviewer state with a separate pr worktree and trusted jscpd")
    run = Path(tempfile.mkdtemp(prefix="metrics-", dir=state))
    version = subprocess.check_output([JSCPD, "--version"], cwd=run, timeout=5)
    if version.strip() != b"jscpd 5.4.4":
        raise ValueError("Expected jscpd 5.4.4")
    workspace = run / "empty"
    workspace.mkdir()
    gaps = []
    counts = {"files": 0, "functions": 0, "pairs": 0}
    with (run / "metrics.jsonl").open("w") as output:
        try:
            for pair in list(pairs(tree, run)):
                print(json.dumps(pair), file=output)
                counts["pairs"] += 1
        except SCAN_ERRORS as error:
            gaps.append(f"Clone scan: {error}")
        for batch in batches(tree, gaps):
            try:
                rows = list(diagnostics(workspace, batch, gaps))
            except SCAN_ERRORS as error:
                gaps.append({"error": str(error), "paths": [path for path, _, _ in batch]})
                continue
            for row in rows:
                print(json.dumps(row), file=output)
                counts["functions"] += 1
            counts["files"] += len(batch)
    if not counts["files"]:
        gaps.append("No supported documents analyzed for function complexity")
    (run / "gaps.json").write_text(json.dumps(gaps))
    print(
        json.dumps(
            {
                "run": str(run),
                "ccLimit": CC_LIMIT,
                "similarityLimit": SIMILARITY_LIMIT,
                **counts,
                "gaps": len(gaps),
            }
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True))

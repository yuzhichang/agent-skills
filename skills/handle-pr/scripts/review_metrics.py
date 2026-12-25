#!/usr/bin/python3 -I
"""Emit review candidates for a screened FROM..TO range, or the full head on failure.

metrics.jsonl lists confirmed policy P1s first, then cases needing agent review.
Without a usable diff, every row needs attribution by the reviewer.
"""

import ast
import io
import json
import re
import subprocess
import sys
import tempfile
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from pathlib import Path

CC_LIMIT = 15
SIMILARITY_LIMIT = 0.85
TYPE2_MIN_LINES = 15
CONFIRMED = {
    "complexity": f"Report function CC > {CC_LIMIT} with its location, score and limit.",
    "exact": "Report the 100% token match with both locations.",
}
REVIEW_CASES = {
    "complexity": (
        f"Function CC > {CC_LIMIT}. Establish whether the diff touches the function body, "
        "including callbacks and nested functions."
    ),
    "exact": "Exact token match (100%). Establish whether the diff touches either copy.",
    "similar": (
        f"Structural similarity > {SIMILARITY_LIMIT}. Check both functions and their "
        "control flow against the changed hunks. Rule out matching artifacts."
    ),
    "renamed": (
        f"Filtered Type-2 match, at least {TYPE2_MIN_LINES} lines per side. Verify the "
        "same substantive logic under consistent renaming. Exclude boilerplate, generated "
        "code and data tables. No similarity score applies."
    ),
    "dead-code": (
        "Potentially unused Python or JS/TS file, import, export or symbol. Trace callers, "
        "entry points, dynamic loading and registration. Check for a removed last use "
        "even if the target is unchanged. Confidence alone is insufficient."
    ),
}
DEAD_FORMATS = ("python", "javascript", "jsx", "typescript", "tsx", "vue", "svelte", "astro")
TYPE2_FORMATS = (*DEAD_FORMATS, "go")
# jscpd 5.4.4 format IDs. Filter hosts before detection so Markdown fences
# cannot compete with real source files, then check embedded block formats.
ADDITIONAL_CODE_FORMATS = """
    abap actionscript ada agda antlr4 apex apl applescript aql arduino armasm asm6502
    autohotkey autoit awk basic batch bison brainfuck bro c c-header cfscript clike clojure
    cmake cobol coffeescript cpp cpp-header crystal csharp cypher d dart elixir elm erlang
    factor flow fortran fsharp gcode gdscript glsl gml groovy haskell haxe hlsl ichigojam
    icon idris inform7 io j java jolie jq julia kotlin kusto lisp livescript llvm lolcode
    lua makefile matlab mel mizar mongodb monkey n1ql n4js nasm nim nsis objectivec ocaml
    odin opencl openqasm oz parigp pascal perl php plsql powerquery powershell processing
    prolog promql pure purescript q qore qsharp r racket reason rego renpy rescript ruby
    rust sas scala scheme smali smalltalk solidity sparql sql stata swift tcl unrealscript
    vala vbnet verilog vhdl vim visual-basic wasm wgsl wolfram xojo xquery zig
"""
CODE_FORMATS = (*TYPE2_FORMATS, *ADDITIONAL_CODE_FORMATS.split())
LSP_TO_FORMAT = {"javascriptreact": "jsx", "typescriptreact": "tsx"}
TEST_PATH = re.compile(
    r"(^|/)(tests?|__tests__|testdata|fixtures?|__fixtures__|mocks?|__mocks__)/"
    r"|(_test\.go|(^|[./])(spec|test)\.[cm]?[jt]sx?|_test\.py)$|(^|/)test_[^/]+\.py$",
    re.IGNORECASE,
)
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


@dataclass
class Changes:
    hunks: dict[str, list[tuple[int, int]]] = field(default_factory=dict)
    removed: dict[str, str] = field(default_factory=dict)

    def touches(self, path, start, end):
        return any(start <= hi and lo <= end for lo, hi in self.hunks.get(path, ()))

    def matched_path(self, row):
        if "firstFile" in row:
            return next((side[0] for side in locations(row) if self.touches(*side)), None)
        if self.touches(row["path"], row["line"], row["end"]):
            return row["path"]
        if row.get("kind") == "dead-code":
            # A deleted caller can orphan a declaration in an unchanged file.
            path = Path(row["path"])
            name = path.parent.name if path.stem in ("index", "__init__") else path.stem
            return self.removed.get(row["name"] or name)
        return None


def read_changeset(tree, changeset):
    start_id, _, target = changeset.partition("..")
    if not all(re.fullmatch(r"[0-9a-f]{40}|[0-9a-f]{64}", oid) for oid in (start_id, target)):
        raise ValueError("Expected the screened FROM..TO commit IDs")

    def git(*args):
        return subprocess.check_output(
            ["git", "--no-pager", *args], cwd=tree, stderr=subprocess.PIPE, timeout=60
        )

    if git("rev-parse", "HEAD").strip().decode() != target:
        raise ValueError("Changeset target differs from the review worktree HEAD")
    if start_id == target:
        return Changes()
    diff = git(
        "diff",
        "--no-ext-diff",
        "--no-textconv",
        "--no-color",
        "--no-relative",
        "--find-renames",
        "--raw",
        "-z",
        "--patch",
        "--unified=0",
        "--inter-hunk-context=0",
        changeset,
        "--",
    )
    changes = Changes()
    if not diff:
        return changes
    # Raw -z records give literal paths even for renames, tabs and newlines.
    raw, patch = diff.split(b"\0\0", 1)
    records = iter(raw.split(b"\0"))
    patches = re.split(rb"^diff --git ", patch, flags=re.MULTILINE)[1:]
    for section in patches:
        status = next(records).split()[-1][:1]
        original = next(records).decode()
        path = next(records).decode() if status == b"R" else original
        language = LANGUAGES.get(Path(original).suffix[1:].lower())
        check_removed = LSP_TO_FORMAT.get(language, language) in DEAD_FORMATS
        spans = []
        for hunk in re.split(rb"^@@ ", section, flags=re.MULTILINE)[1:]:
            header, _, body = hunk.partition(b"\n")
            match = re.match(rb"-\d+(?:,\d+)? \+(\d+)(?:,(\d+))? @@", header)
            if not match:
                raise ValueError("Malformed diff hunk")
            start, size = int(match[1]), int(match[2] or 1)
            # A deletion at +n,0 lies strictly between head lines n and n+1.
            spans.append((start, start + size - 1) if size else (start + 1, start))
            if check_removed:
                removed = set()
                for line in body.decode(errors="replace").split("\n"):
                    if line.startswith("-"):
                        removed.update(re.findall(r"[\w$-]+", line[1:]))
                    elif line.startswith("+"):
                        removed.difference_update(re.findall(r"[\w$-]+", line[1:]))
                for name in removed:
                    changes.removed.setdefault(name, original)
        if spans and status != b"D":
            changes.hunks[path] = spans
    if next(records, None) is not None:
        raise ValueError("Incomplete changeset patch")
    return changes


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


def function_ends(documents, rows):
    """Bound over-limit anchors for hunk matching. jscpd marks only the opening line."""
    by_path = defaultdict(list)
    for row in rows:
        if row["over"]:
            by_path[row["path"]].append(row)
    for path, language, text in documents:
        if path not in by_path:
            continue
        lines = text.split("\n")
        ends = {}
        if language == "python":
            try:
                ends = {
                    node.lineno: node.end_lineno
                    for node in ast.walk(ast.parse(text))
                    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
                }
            except (SyntaxError, ValueError, RecursionError):
                pass
        for row in by_path[path]:
            start = row["line"]
            if start in ends:
                row["end"] = ends[start]
                continue
            # For block languages, retain nested scopes until a closing brace
            # at the declaration's indentation. Leave uncertain ends to review.
            if language in ("python", "ruby"):
                row["end"] = len(lines)
                row["uncertainEnd"] = True
                continue
            first = lines[start - 1].expandtabs()
            indent = len(first) - len(first.lstrip())
            if first.count("{") == first.count("}") and first.rstrip().endswith(("}", ";")):
                row["end"] = start
                continue
            for i in range(start, len(lines)):
                line = lines[i].expandtabs()
                if (
                    line.lstrip().startswith("}")
                    and len(line) - len(line.lstrip()) <= indent
                    and "{" not in line
                ):
                    row["end"] = i + 1
                    break
            else:
                row["end"] = len(lines)
                row["uncertainEnd"] = True


def batches(tree, gaps, changes, formats):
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
            formats.add(LSP_TO_FORMAT.get(lang, lang))
            if changes is not None and path not in changes.hunks:
                continue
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


def scan(tree, run, *options):
    run.mkdir(exist_ok=True)
    subprocess.run(
        [
            JSCPD,
            "--config",
            "/dev/stdin",
            "--workers",
            "2",
            "--no-gitignore",
            *options,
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


def clones(tree, run, formats, *options):
    scan(tree, run, "--format", ",".join(formats), *options)
    report = json.loads((run / "jscpd-report.json").read_bytes())
    total = report["statistics"]["total"]
    if not total["sources"] or len(report["duplicates"]) != total["clones"]:
        raise ValueError("Empty or incomplete clone scan")
    return [pair for pair in report["duplicates"] if pair["format"] in formats]


def pairs(tree, run):
    for pair in clones(tree, run, CODE_FORMATS, f"--similarity={min(0.8, SIMILARITY_LIMIT)}"):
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


def locations(pair):
    return sorted(
        (side["name"], side["start"], side["end"])
        for side in (pair["firstFile"], pair["secondFile"])
    )


def renamed_pairs(tree, run, existing, changes=None):
    # Normalization can replace exact matches. Keep the original pass authoritative.
    covered = defaultdict(list)
    for pair in existing:
        if pair["over"] and (changes is None or changes.matched_path(pair)):
            (a, start, end), (b, other_start, other_end) = locations(pair)
            covered[a, b].append((start, end, other_start, other_end))

    for pair in clones(
        tree,
        run / "type2",
        TYPE2_FORMATS,
        "--ignore-identifiers=consistent",
        "--kind",
        "renamed",
    ):
        if pair["kind"] != "renamed":
            raise ValueError("Unexpected Type-2 result")
        (a, start, end), (b, other_start, other_end) = locations(pair)
        if TEST_PATH.search(a) or TEST_PATH.search(b) or (a == b and end >= other_start):
            continue
        if min(end - start, other_end - other_start) + 1 < TYPE2_MIN_LINES:
            continue
        if any(
            lo <= end and hi >= start and lo2 <= other_end and hi2 >= other_start
            for lo, hi, lo2, hi2 in covered[a, b]
        ):
            continue
        yield {"kind": "renamed", "firstFile": pair["firstFile"], "secondFile": pair["secondFile"]}


def dead_code(tree, run, gaps):
    scan(tree, run, "--dead-code", "--format", ",".join(DEAD_FORMATS))
    report = json.loads((run / "basta-report.json").read_bytes())
    stats = report["statistics"]
    if not stats["files"]:
        raise ValueError("No supported files analyzed")
    if stats["unparsed"]:
        gaps.append(f"Dead code: {stats['unparsed']} unparsed files")
    if sum(item["count"] for item in stats["byCategory"]) != len(report["findings"]):
        raise ValueError("Incomplete dead-code report")
    for finding in report["findings"]:
        if finding["language"] not in ("python", "js"):
            raise ValueError("Unexpected dead-code language")
        yield {
            "kind": "dead-code",
            "category": finding["category"],
            "path": finding["path"],
            "name": finding["name"],
            "line": finding["start"]["line"],
            "end": finding["end"]["line"],
            "confidence": finding["confidence"],
            "message": finding["message"],
        }


def collect(label, candidates, gaps):
    try:
        return list(candidates)
    except SCAN_ERRORS as error:
        gaps.append(f"{label}: {error}")
        return []


def group_rows(sections, rows, changes=None):
    for row in rows:
        kind = row.get("kind", "complexity")
        if not row.get("over") and kind not in ("renamed", "dead-code"):
            continue
        section = "needsReview"
        if changes is not None:
            matched = changes.matched_path(row)
            if matched is None:
                continue
            row = {**row, "matchedPath": matched}
            if kind in CONFIRMED and (
                not row.get("uncertainEnd") or changes.touches(matched, row["line"], row["line"])
            ):
                section = "confirmed"
        sections[section].append({**row, "reviewCase": kind, "section": section})


def analyze(tree, run, changes, gaps, sections):
    version = subprocess.check_output([JSCPD, "--version"], cwd=run, timeout=5)
    if version.strip() != b"jscpd 5.4.4":
        raise ValueError("Expected jscpd 5.4.4")
    workspace = run / "empty"
    workspace.mkdir()
    formats = set()
    files = 0
    for batch in batches(tree, gaps, changes, formats):
        try:
            rows = list(diagnostics(workspace, batch, gaps))
        except SCAN_ERRORS as error:
            gaps.append({"error": str(error), "paths": [path for path, _, _ in batch]})
            continue
        if changes is not None:
            function_ends(batch, rows)
        group_rows(sections, rows, changes)
        files += len(batch)
    if changes is None and not files:
        gaps.append("No supported documents analyzed for function complexity")
    if formats.intersection(DEAD_FORMATS):
        findings = collect("Dead code", dead_code(tree, run, gaps), gaps)
        group_rows(sections, findings, changes)
    if changes is not None and not changes.hunks:
        return files
    existing = collect("Clone scan", pairs(tree, run), gaps)
    group_rows(sections, existing, changes)
    if formats.intersection(TYPE2_FORMATS):
        renamed = collect("Type-2", renamed_pairs(tree, run, existing, changes), gaps)
        group_rows(sections, renamed, changes)
    return files


def main(state, changeset=""):
    tree = state / "pr"
    if not tree.is_dir() or tree.is_symlink() or JSCPD.resolve().is_relative_to(tree):
        raise ValueError("Expected reviewer state with a separate pr worktree and trusted jscpd")
    run = Path(tempfile.mkdtemp(prefix="metrics-", dir=state))
    fallback = None
    try:
        changes = read_changeset(tree, changeset)
    except (*SCAN_ERRORS, IndexError, StopIteration) as error:
        changes = None
        fallback = str(error) or "Incomplete Git diff"
    gaps = []
    sections = {"confirmed": [], "needsReview": []}
    files = 0
    if changes is None or changes.hunks or changes.removed:
        with tempfile.TemporaryDirectory(dir=run) as scratch:
            files = analyze(tree, Path(scratch), changes, gaps, sections)
    confirmed = Counter(row["reviewCase"] for row in sections["confirmed"])
    pending = Counter(row["reviewCase"] for row in sections["needsReview"])
    totals = confirmed + pending
    with (run / "metrics.jsonl").open("w") as output:
        for rows in sections.values():
            for row in rows:
                print(json.dumps(row), file=output)
    (run / "gaps.json").write_text(json.dumps(gaps))
    print(
        json.dumps(
            {
                "run": str(run),
                "ccLimit": CC_LIMIT,
                "similarityLimit": SIMILARITY_LIMIT,
                "type2MinLines": TYPE2_MIN_LINES,
                "files": files,
                "functions": totals["complexity"],
                "pairs": totals["exact"] + totals["similar"],
                "renamed": totals["renamed"],
                "deadCode": totals["dead-code"],
                "sections": {section: len(rows) for section, rows in sections.items()},
                "mode": "full" if changes is None else "diff",
                "changeset": changeset if changes is not None else None,
                "fallbackReason": fallback,
                "reviewScope": (
                    "Report confirmed rows directly as policy P1. Verify only needsReview rows "
                    "against the source and the exact PR diff. Full mode requires attribution "
                    "for every row. Recheck open findings and read gaps.json for missing coverage."
                ),
                "reviewCases": {
                    kind: {
                        "count": totals[kind],
                        "confirmed": confirmed[kind],
                        "needsReview": pending[kind],
                        "report": CONFIRMED[kind] if confirmed[kind] else None,
                        "verify": instruction if pending[kind] else None,
                    }
                    for kind, instruction in REVIEW_CASES.items()
                },
                "gaps": len(gaps),
            }
        )
    )


if __name__ == "__main__":
    main(Path(sys.argv[1]).resolve(strict=True), sys.argv[2] if len(sys.argv) > 2 else "")

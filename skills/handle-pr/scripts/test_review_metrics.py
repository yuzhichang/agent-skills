#!/usr/bin/env python3
"""Regression checks for the additional review candidates in jscpd 5.4.4."""

import json
import subprocess
import tempfile
import unittest
from collections import Counter
from pathlib import Path
from unittest.mock import patch

import review_metrics as metrics


def pair(left, right, start=1, end=15):
    return {
        "kind": "renamed",
        "tokens": 80,
        "firstFile": {"name": left, "start": 1, "end": 15},
        "secondFile": {"name": right, "start": start, "end": end},
    }


class ReviewMetricsTest(unittest.TestCase):
    def scan(self, state, *args):
        result = subprocess.check_output([metrics.__file__, state, *args], cwd=state / "pr")
        summary = json.loads(result)
        run = Path(summary["run"])
        self.assertEqual(json.loads((run / "gaps.json").read_text()), [])
        self.assertEqual({p.name for p in run.iterdir()}, {"gaps.json", "metrics.jsonl"})
        rows = list(map(json.loads, (run / "metrics.jsonl").read_text().splitlines()))
        sections = summary["sections"]
        self.assertEqual(
            [row["section"] for row in rows],
            ["confirmed"] * sections["confirmed"] + ["needsReview"] * sections["needsReview"],
        )
        cases = Counter((row["section"], row["reviewCase"]) for row in rows)
        for kind, check in summary["reviewCases"].items():
            for section in sections:
                self.assertEqual(check[section], cases[section, kind])
            self.assertEqual(check["count"], check["confirmed"] + check["needsReview"])
            self.assertEqual(bool(check["report"]), bool(check["confirmed"]))
            self.assertEqual(bool(check["verify"]), bool(check["needsReview"]))
        return summary, rows

    def test_diff_groups_p1s_before_cases_requiring_review(self):
        anchor = {"path": "x.py", "line": 1, "end": 20}
        clone = pair("unchanged.py", "x.py")
        rows = [
            {**anchor, "cc": 15, "over": False},
            {**anchor, "cc": 16, "over": True},
            {**anchor, "kind": "dead-code"},
            {**clone, "kind": "similar", "similarity": 0.85, "over": False},
            {**clone, "kind": "similar", "similarity": 0.851, "over": True},
            {**clone, "kind": "exact", "similarity": 1.0, "over": True},
            clone,
            {**anchor, "cc": 21, "over": True, "uncertainEnd": True},
        ]
        groups = {"confirmed": [], "needsReview": []}
        metrics.group_rows(groups, rows, metrics.Changes({"x.py": [(10, 10)]}))
        self.assertEqual([r["reviewCase"] for r in groups["confirmed"]], ["complexity", "exact"])
        self.assertEqual(
            [r["reviewCase"] for r in groups["needsReview"]],
            ["dead-code", "similar", "renamed", "complexity"],
        )
        self.assertTrue(all(row["matchedPath"] == "x.py" for row in groups["confirmed"]))
        fallback = {"confirmed": [], "needsReview": []}
        metrics.group_rows(fallback, rows)
        self.assertEqual(fallback["confirmed"], [])
        self.assertEqual(len(fallback["needsReview"]), 6)

    def test_filter_both_spans_and_preserve_unscored_candidates(self):
        candidate = pair("a.go", "b.go")
        covered = dict(pair("b.go", "a.go"), kind="exact", over=True)
        other_span = pair("a.go", "b.go", 20, 34)
        same_file = pair("a.go", "a.go", 16, 30)
        rows = [
            candidate,
            other_span,
            same_file,
            pair("a.go", "c.go", 2, 15),
            pair("a.go", "a.go", 15, 29),
            pair("a_test.go", "b.go"),
            pair("a.py", "test_calc.py"),
            pair("a.ts", "lib/b.spec.ts"),
            pair("__fixtures__/a.js", "b.js"),
        ]
        with patch.object(metrics, "clones", return_value=rows):
            self.assertEqual(
                list(metrics.renamed_pairs(None, Path(), [covered])), [other_span, same_file]
            )
            self.assertIn(
                candidate, list(metrics.renamed_pairs(None, Path(), [dict(covered, over=False)]))
            )

    def test_clone_hunks_on_either_side_and_deletions(self):
        changes = metrics.Changes({"right.go": [(17, 18)], "left.go": [(8, 7)]})
        self.assertEqual(changes.matched_path(pair("a.go", "right.go", 17, 31)), "right.go")
        self.assertEqual(changes.matched_path(pair("left.go", "other.go")), "left.go")
        self.assertIsNone(changes.matched_path(pair("other.go", "right.go")))
        self.assertFalse(changes.touches("left.go", 8, 20))
        self.assertFalse(changes.touches("left.go", 1, 7))

    @unittest.skipUnless(metrics.JSCPD.is_file(), "requires the pinned local jscpd")
    def test_diff_scope_empty_range_and_failed_range(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            tree = state / "pr"
            tree.mkdir()

            def git(*args):
                return subprocess.check_output(
                    [
                        "git",
                        "-c",
                        "core.hooksPath=/dev/null",
                        "-c",
                        "user.name=Test",
                        "-c",
                        "user.email=test@localhost",
                        "-c",
                        "commit.gpgsign=false",
                        *args,
                    ],
                    cwd=tree,
                    text=True,
                ).strip()

            git("init", "-q")
            branches = "".join(f"    if x == {i}: return {i}\n" for i in range(15))
            code = f"def earlier(x):\n{branches}\ndef changed(x):\n{branches}    return -1\n"
            source = tree / "old.py"
            source.write_text(code)
            (tree / "untouched.py").write_text(f"def unrelated(x):\n{branches}")
            (tree / "index.ts").write_text('import { old, live } from "./util"; old(); live();\n')
            (tree / "util.ts").write_text("export function old() {}\nexport function live() {}\n")
            git("add", ".")
            git("commit", "-qm", "base")
            base = git("rev-parse", "HEAD")
            renamed = source.rename(tree / "renamed 文件.py")
            renamed.write_text(code.replace("return -1", "return -2"))
            (tree / "index.ts").write_text('import { live } from "./util"; live();\n')
            git("add", "-A")
            git("commit", "-qm", "change body and drop a use")
            head = git("rev-parse", "HEAD")

            summary, rows = self.scan(state, f"{base}..{head}")
            self.assertEqual((summary["mode"], summary["files"]), ("diff", 2))
            self.assertFalse(any("cc" in r for r in rows))
            self.assertEqual(summary["deltas"]["complexity"], {"unchanged": 1})
            orphan = next(r for r in rows if r.get("name") == "old")
            self.assertEqual(orphan["section"], "needsReview")
            self.assertEqual(orphan["delta"], "new")
            self.assertEqual((orphan["path"], orphan["matchedPath"]), ("util.ts", "index.ts"))
            self.assertTrue(all(r["matchedPath"] in (renamed.name, "index.ts") for r in rows))

            summary, rows = self.scan(state, f"{head}..{head}")
            self.assertEqual((summary["mode"], summary["files"], rows), ("diff", 0, []))
            self.assertEqual(summary["sections"], {"confirmed": 0, "needsReview": 0})
            summary, rows = self.scan(state, f"{'0' * 40}..{head}")
            self.assertEqual((summary["mode"], summary["files"]), ("full", 4))
            self.assertTrue(summary["fallbackReason"])
            self.assertTrue(all(row["section"] == "needsReview" for row in rows))
            self.assertTrue(any(row.get("name") == "unrelated" for row in rows))

            # The next review covers only this edit, but still compares to the PR base.
            renamed.write_text(code.replace("return -1", "if x < 0: return -3\n    return -2"))
            (tree / "new.py").write_text(f"def added(x):\n{branches}")
            git("add", ".")
            git("commit", "-qm", "add a branch and a new function")
            later = git("rev-parse", "HEAD")
            summary, rows = self.scan(state, f"{head}..{later}", base)
            self.assertEqual(summary["baseline"], base)
            functions = {r["name"]: r for r in rows if "cc" in r}
            self.assertEqual(set(functions), {"changed", "added"})
            self.assertEqual(functions["changed"]["baseline"]["cc"], 16)
            self.assertEqual(functions["changed"]["cc"], 17)
            self.assertEqual(functions["changed"]["delta"], "increased")
            self.assertEqual(functions["added"]["delta"], "new")
            self.assertTrue(all(r["section"] == "confirmed" for r in functions.values()))
            self.assertFalse(any(r.get("name") == "old" for r in rows))

    def test_ambiguous_anchors_and_missing_baselines_require_review(self):
        file = "callbacks.ts"
        row = {"path": file, "line": 10, "name": "<arrow>", "byteColumn": 5, "cc": 18}
        changes = metrics.Changes(edits={file: [(9, 4, 9, 3)]})
        previous = {file: [dict(row, line=9, cc=16), dict(row, line=12, cc=25)]}
        self.assertEqual(metrics.complexity_delta(row, changes, previous), "unknown")
        sections = {
            "confirmed": [dict(row, reviewCase="complexity", section="confirmed")],
            "needsReview": [],
        }
        metrics.filter_deltas(sections)
        self.assertFalse(sections["confirmed"])
        self.assertEqual(sections["needsReview"][0]["delta"], "unknown")

    def test_clone_growth_and_shortening_across_renames_and_kinds(self):
        changes = metrics.Changes(old_paths={"current.go": "old.go"})
        # An insertion shifted the two copies into the opposite path order.
        changes.edits["current.go"] = [(2, 0, 2, 4)]
        old = dict(pair("lib.go", "old.go"), kind="exact", similarity=1.0)
        index = {("lib.go", "old.go"): [old]}
        head = dict(pair("lib.go", "current.go", 5, 19), kind="exact", similarity=1.0)
        self.assertEqual(metrics.clone_delta(head.copy(), changes, index), "unchanged")
        self.assertEqual(metrics.clone_delta(dict(head, tokens=81), changes, index), "increased")
        shorter = dict(head, kind="similar", tokens=35)
        self.assertEqual(metrics.clone_delta(shorter, changes, index), "improved")
        previous = dict(old, kind="similar", similarity=0.86)
        self.assertEqual(
            metrics.clone_delta(
                dict(head, kind="similar", similarity=0.92),
                changes,
                {("lib.go", "old.go"): [previous]},
            ),
            "increased",
        )
        renamed = pair("lib.go", "current.go", 5, 19)
        index = {("lib.go", "old.go"): [pair("lib.go", "old.go")]}
        self.assertEqual(metrics.clone_delta(renamed.copy(), changes, index), "unchanged")
        self.assertEqual(metrics.clone_delta(dict(renamed, tokens=95), changes, index), "increased")
        self.assertEqual(metrics.clone_delta(dict(renamed, tokens=60), changes, index), "improved")

    @unittest.skipUnless(metrics.JSCPD.is_file(), "requires the pinned local jscpd")
    def test_clone_scans_only_compare_source_files(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            tree = state / "pr"
            tree.mkdir()
            code = (
                "package example\nfunc calculate(x int) int {\n"
                + "".join(f"    x += transform(x, {i})\n" for i in range(20))
                + "    return x\n}\n"
            )
            for name in ("logic.go", "logic_test.go"):
                (tree / name).write_text(code)
            for stem in ("a", "b"):
                (tree / f"{stem}.json").write_text(json.dumps(list(range(80)), indent=2))
                (tree / f"{stem}.yaml").write_text("".join(f"item{i}: {i}\n" for i in range(60)))
                (tree / f"{stem}.md").write_text("```go\n" + code + "```\n")
                (tree / f"{stem}.html").write_text("<p>repeated content</p>\n" * 30)
            _, rows = self.scan(state)
            clones = [row for row in rows if "firstFile" in row]
            self.assertTrue(any(row["kind"] == "exact" for row in clones))
            for row in clones:
                self.assertEqual(
                    {side[0] for side in metrics.locations(row)}, {"logic.go", "logic_test.go"}
                )

    @unittest.skipUnless(metrics.JSCPD.is_file(), "requires the pinned local jscpd")
    def test_go_and_script_scopes_and_fresh_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            tree = state / "pr"
            tree.mkdir()

            for prefix in ("left", "right"):
                statements = "".join(f"    x = {prefix}Step(x, {i})\n" for i in range(16))
                (tree / f"{prefix}.go").write_text(
                    f"package demo\nfunc {prefix}(x int) int {{\n{statements}    return x\n}}\n"
                )
            first, rows = self.scan(state)
            self.assertEqual(first["mode"], "full")
            self.assertTrue(first["fallbackReason"])
            self.assertEqual(first["files"], 2)
            self.assertTrue(any(row.get("kind") == "renamed" for row in rows))
            self.assertFalse(any("cc" in row for row in rows))

            (tree / "main.py").write_text("from helper import run\nrun()\n")
            (tree / "helper.py").write_text("def run(): pass\ndef old(): pass\n")
            (tree / "index.ts").write_text('import { run } from "./util"; run();\n')
            (tree / "util.ts").write_text("export function run() {}\nexport function old() {}\n")
            second, rows = self.scan(state)
            self.assertNotEqual(first["run"], second["run"])
            findings = [(r["path"], r["name"]) for r in rows if r.get("kind") == "dead-code"]
            self.assertCountEqual(findings, [("helper.py", "old"), ("util.ts", "old")])


if __name__ == "__main__":
    unittest.main()

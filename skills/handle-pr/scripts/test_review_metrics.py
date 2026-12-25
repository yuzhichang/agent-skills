#!/usr/bin/env python3
"""Regression checks for the additional review candidates in jscpd 5.4.4."""

import io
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
        "firstFile": {"name": left, "start": 1, "end": 15},
        "secondFile": {"name": right, "start": start, "end": end},
    }


class ReviewMetricsTest(unittest.TestCase):
    def test_review_cases_distinguish_candidates_from_coverage(self):
        rows = [
            {"cc": 15, "over": False},
            {"cc": 16, "over": True},
            {"kind": "exact", "similarity": 1.0, "over": True},
            {"kind": "similar", "similarity": 0.85, "over": False},
            {"kind": "similar", "similarity": 0.851, "over": True},
            {"kind": "renamed"},
            {"kind": "dead-code"},
        ]
        counts = Counter()
        output = io.StringIO()
        self.assertEqual(metrics.write_rows(output, rows, counts), len(rows))
        cases = [json.loads(line)["reviewCase"] for line in output.getvalue().splitlines()]
        self.assertEqual(
            cases, [None, "complexity", "exact", None, "similar", "renamed", "dead-code"]
        )
        self.assertEqual(counts, Counter(metrics.REVIEW_CASES.keys()))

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

    @unittest.skipUnless(metrics.JSCPD.is_file(), "requires the pinned local jscpd")
    def test_go_and_script_scopes_and_fresh_reports(self):
        with tempfile.TemporaryDirectory() as directory:
            state = Path(directory)
            tree = state / "pr"
            tree.mkdir()

            def scan():
                result = subprocess.check_output([metrics.__file__, state], cwd=tree)
                summary = json.loads(result)
                run = Path(summary["run"])
                self.assertEqual(json.loads((run / "gaps.json").read_text()), [])
                rows = list(map(json.loads, (run / "metrics.jsonl").read_text().splitlines()))
                cases = Counter(row["reviewCase"] for row in rows if row["reviewCase"])
                for kind, check in summary["reviewCases"].items():
                    self.assertTrue(check["verify"])
                    self.assertEqual(check["count"], cases[kind])
                return run, rows

            for prefix in ("left", "right"):
                statements = "".join(f"    x = {prefix}Step(x, {i})\n" for i in range(16))
                (tree / f"{prefix}.go").write_text(
                    f"package demo\nfunc {prefix}(x int) int {{\n{statements}    return x\n}}\n"
                )
            first, rows = scan()
            self.assertFalse((first / "basta-report.json").exists())
            self.assertTrue(any(row.get("kind") == "renamed" for row in rows))
            self.assertTrue(any("cc" in row for row in rows))

            (tree / "main.py").write_text("from helper import run\nrun()\n")
            (tree / "helper.py").write_text("def run(): pass\ndef old(): pass\n")
            (tree / "index.ts").write_text('import { run } from "./util"; run();\n')
            (tree / "util.ts").write_text("export function run() {}\nexport function old() {}\n")
            second, rows = scan()
            self.assertNotEqual(first, second)
            findings = [(r["path"], r["name"]) for r in rows if r.get("kind") == "dead-code"]
            self.assertCountEqual(findings, [("helper.py", "old"), ("util.ts", "old")])


if __name__ == "__main__":
    unittest.main()

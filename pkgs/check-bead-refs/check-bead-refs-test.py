#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check-bead-refs.py")
CORPUS = Path(__file__).with_name("bead-ref-corpus.json")
SPEC = importlib.util.spec_from_file_location("check_bead_refs", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)
CORPUS_DATA = json.loads(CORPUS.read_text(encoding="utf-8"))
FULL_ID = next(item for item in CORPUS_DATA["positives"] if not item.startswith("("))
DEEP_ID = next(
    item
    for item in CORPUS_DATA["positives"]
    if not item.startswith("(") and item.count(".") >= 3
)
SHORT_ID = next(item for item in CORPUS_DATA["positives"] if item.startswith("("))


def run_script(directory, *arguments):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *arguments],
        cwd=directory,
        capture_output=True,
        text=True,
    )


def make_repo(directory, files):
    for name, text in files.items():
        path = directory / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    subprocess.run(["git", "init", "-q"], cwd=directory, check=True)
    subprocess.run(["git", "add", "-A"], cwd=directory, check=True)


class CorpusTests(unittest.TestCase):
    def test_corpus_positives_are_flagged(self):
        corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
        for value in corpus["positives"]:
            self.assertTrue(MODULE.find_refs(value), value)

    def test_corpus_negatives_are_not_flagged(self):
        corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
        for value in corpus["negatives"]:
            self.assertEqual(MODULE.find_refs(value), [], value)

    def test_corpus_expected_misses_are_not_flagged(self):
        corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
        for value in corpus["expectedMisses"]:
            self.assertEqual(MODULE.find_refs(value), [], value)


class OutputTests(unittest.TestCase):
    def test_planted_references_report_path_line_text_and_pattern(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(
                root,
                {
                    "src/planted.rs": (
                        f"// full id in a comment: {FULL_ID}\n"
                        "fn main() {\n"
                        f'    let _ = "{DEEP_ID}";\n'
                        f'    assert_eq!(1, 1, "shorthand {SHORT_ID} here");\n'
                        "}\n"
                    )
                },
            )
            result = run_script(root, "src/planted.rs")
            self.assertEqual(result.returncode, 1, result.stderr)
            for needle in (
                "src/planted.rs:1:",
                "src/planted.rs:3:",
                "src/planted.rs:4:",
                FULL_ID,
                DEEP_ID,
                SHORT_ID,
                "(full id)",
                "(shorthand)",
            ):
                self.assertIn(needle, result.stdout)
            self.assertEqual(result.stderr, "")

    def test_long_lines_are_truncated_with_an_ellipsis(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(
                root,
                {"src/long.rs": f"// {FULL_ID} " + "x" * 300 + "\n"},
            )
            result = run_script(root, "src/long.rs")
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("...", result.stdout)
            self.assertNotIn("x" * 210, result.stdout)

    def test_mode_and_exclusions_are_printed(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(root, {"src/clean.rs": "fn main() {}\n"})
            result = run_script(root, "src/clean.rs")
            self.assertEqual(result.returncode, 0, result.stderr)
            lines = result.stdout.splitlines()
            self.assertIn("mode=hook", lines[0])
            for label in MODULE.EXCLUSION_LABELS:
                self.assertIn(label, lines[1])
            full = run_script(root, "--all")
            self.assertEqual(full.returncode, 0, full.stderr)
            self.assertIn("mode=full-tree", full.stdout.splitlines()[0])


class ScopeTests(unittest.TestCase):
    def test_exclusions_are_skipped_in_full_tree_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(
                root,
                {
                    ".beads/issue.json": f'{{"id": "{FULL_ID}"}}\n',
                    "docs/note.json": f'{{"id": "{FULL_ID}"}}\n',
                    "hack/comment-baseline.json": f'{{"{FULL_ID}": 1}}\n',
                    "src/clean.rs": "fn main() {}\n",
                },
            )
            result = run_script(root, "--all")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def test_a_reference_in_an_ordinary_file_fails_full_tree_mode(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(
                root,
                {
                    "docs/note.json": f'{{"id": "{FULL_ID}"}}\n',
                    "src/hit.rs": f"// {FULL_ID}\n",
                },
            )
            result = run_script(root, "--all")
            self.assertEqual(result.returncode, 1)
            self.assertIn("src/hit.rs:1:", result.stdout)
            self.assertNotIn("docs/note.json:", result.stdout)

    def test_hook_mode_scans_only_the_given_files(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(
                root,
                {
                    "src/clean.rs": "fn main() {}\n",
                    "src/hit.rs": f"// {FULL_ID}\n",
                },
            )
            clean = run_script(root, "src/clean.rs")
            self.assertEqual(clean.returncode, 0, clean.stderr)
            dirty = run_script(root, "src/hit.rs")
            self.assertEqual(dirty.returncode, 1)
            self.assertIn("src/hit.rs:1:", dirty.stdout)

    def test_extra_exclude_prefix_is_respected(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            make_repo(
                root,
                {
                    "man/generated.json": f'{{"id": "{FULL_ID}"}}\n',
                    "src/clean.rs": "fn main() {}\n",
                },
            )
            result = run_script(root, "--all", "--exclude-prefix", "man/")
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)


if __name__ == "__main__":
    unittest.main()

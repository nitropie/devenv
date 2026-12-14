#!/usr/bin/env python3
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).with_name("check-comments.py")
SPEC = importlib.util.spec_from_file_location("check_comments", SCRIPT)
MODULE = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(MODULE)


def write(path, text):
    path.write_text(text, encoding="utf-8")


def analyze_text(directory, name, text):
    path = Path(directory) / name
    write(path, text)
    return MODULE.analyze(path)


def run_git(directory, *args):
    return subprocess.run(
        ["git", *args],
        cwd=directory,
        capture_output=True,
        text=True,
        check=True,
    )


def run_script(directory, *args):
    return subprocess.run(
        [sys.executable, str(SCRIPT), *args],
        cwd=directory,
        capture_output=True,
        text=True,
    )


class LexerTests(unittest.TestCase):
    def test_rust_counts_and_exemptions(self):
        fixture = '''\
fn main<'a>() {
    let url = "http://example.com // not a comment";
    let raw = r#"/* not a comment */"#;
    let byte = b"// not";
    let ch = '/';
    let life: &'a str = "x";
    // counted
    let x = 1; // trailing
    //// regular
    /// doc
    //! module doc
    /* block
       line */
    /** block doc */
    /*! inner block doc */
    /**/
    #[allow(dead_code)]
    let y = 2;
}
'''
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.rs", fixture)
        self.assertEqual(non_doc, [7, 8, 9, 12, 13, 14, 15, 16])
        self.assertEqual(doc, [10, 11])
        self.assertTrue(spans)

    def test_rust_nested_block(self):
        fixture = "/* outer /* inner */ still outer */\nlet x = 1;\n"
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.rs", fixture)
        self.assertEqual(non_doc, [1])
        self.assertEqual(doc, [])
        self.assertEqual(len(spans), 1)

    def test_rust_trailing_doc_comment_counts(self):
        fixture = "let x = 1; /// trailing doc\nlet y = 2; //! trailing inner doc\n"
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.rs", fixture)
        self.assertEqual(non_doc, [1, 2])
        self.assertEqual(doc, [])

    def test_rust_block_doc_comments_count(self):
        fixture = "/** block doc */\n/*! inner block doc */\n"
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.rs", fixture)
        self.assertEqual(non_doc, [1, 2])
        self.assertEqual(doc, [])

    def test_python_counts_and_exemptions(self):
        fixture = '''\
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# counted
value = "# not a comment"
raw = r"# not"
f = f"{value}# not"
value2 = 1  # counted trailing
'''
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.py", fixture)
        self.assertEqual(non_doc, [4, 8])
        self.assertEqual(doc, [])

    def test_nix_counts_and_exemptions(self):
        fixture = """\
let
  url = "http://example.com/#not";
  indented = ''
    literal # not
    ''${literal}
    '''
    ''\\n
    ${
      1 # counted interpolation
    }
  '';
  # counted
  /* block
     counted */
  value = 1; # trailing
in value
"""
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.nix", fixture)
        self.assertEqual(non_doc, [9, 12, 13, 14, 15])
        self.assertEqual(doc, [])

    def test_shell_counts_and_exemptions(self):
        fixture = """\
#!/bin/sh
# SPDX-License-Identifier: MIT
# counted
value="http://example.com/#not"
literal='# not'
escaped=\\#not
length=${#value}
count=$#
arithmetic=$((16#ff))
url=https://example.com
# trailing
value2=1 # counted trailing
cat <<EOF
# not a comment
EOF
cat <<-'END'
\t# not a comment
\tEND
"""
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.sh", fixture)
        self.assertEqual(non_doc, [3, 11, 12])
        self.assertEqual(doc, [])

    def test_c_counts_and_exemptions(self):
        fixture = """\
/* SPDX-License-Identifier: MIT */
#include <stdio.h>
#define URL "http://example.com // not"
// counted
int main(void) {
    const char *s = "/* not */";
    char c = '/';
    const char *raw = R"d(// not /* not */)d";
    /* block
       counted */
    /** doc block counts */
    return 0; // trailing
}
"""
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.cpp", fixture)
        self.assertEqual(non_doc, [4, 9, 10, 11, 12])
        self.assertEqual(doc, [])

    def assert_c_counts(self, fixture, expected):
        with tempfile.TemporaryDirectory() as directory:
            non_doc, doc, spans = analyze_text(directory, "fixture.cpp", fixture)
        self.assertEqual(non_doc, expected)
        self.assertEqual(doc, [])
        self.assertTrue(spans)

    def test_c_exempts_anonymous_namespace_closer(self):
        fixture = """\
namespace
{
    int value;

    int other;
} // namespace
"""
        self.assert_c_counts(fixture, [])

    def test_c_exempts_named_namespace_closer(self):
        fixture = """\
namespace named
{
    int value;

    int other;
} // namespace named
"""
        self.assert_c_counts(fixture, [])

    def test_c_exempts_nested_namespace_closer(self):
        fixture = """\
namespace a::b
{
    int value;

    int other;
} // namespace a::b
"""
        self.assert_c_counts(fixture, [])

    def test_c_exempts_clang_format_off(self):
        self.assert_c_counts("// clang-format off\nint value {1};\n", [])

    def test_c_exempts_clang_format_on(self):
        self.assert_c_counts("// clang-format on\nint value {1};\n", [])

    def test_c_namespace_comment_after_code_counts(self):
        self.assert_c_counts("foo(); // namespace\n", [1])

    def test_c_namespace_comment_after_declaration_counts(self):
        self.assert_c_counts("int x {1}; // namespace\n", [1])

    def test_c_standalone_namespace_comment_counts(self):
        self.assert_c_counts("// namespace\n", [1])

    def test_c_namespace_comment_with_extra_text_counts(self):
        self.assert_c_counts("} // namespace is closed here\n", [1])

    def test_c_namespace_comment_wrong_spacing_counts(self):
        self.assert_c_counts("}  // namespace\n", [1])

    def test_c_format_marker_with_extra_text_counts(self):
        self.assert_c_counts("// clang-format off // extra\n", [1])

    def test_help_lists_formatter_exemptions(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_script(directory, "--help")
        self.assertEqual(result.returncode, 0)
        for form in (
            "} // namespace",
            "} // namespace name",
            "} // namespace a::b",
            "// clang-format off",
            "// clang-format on",
        ):
            self.assertIn(form, result.stdout)

    def test_c_exempts_endif_one_space(self):
        self.assert_c_counts("#endif // BLUETOOTH_MANAGER_NITROPIED\n", [])

    def test_c_exempts_endif_two_spaces(self):
        self.assert_c_counts("#endif  // anything\n", [])

    def test_c_exempts_endif_tab(self):
        self.assert_c_counts("#endif\t// x\n", [])

    def test_c_exempts_indented_endif(self):
        self.assert_c_counts("  #endif // x\n", [])

    def test_c_exempts_endif_with_space_after_hash(self):
        self.assert_c_counts("# endif // x\n", [])

    def test_c_endif_comment_after_code_counts(self):
        self.assert_c_counts("foo(); // #endif\n", [1])

    def test_c_endif_with_code_before_comment_counts(self):
        self.assert_c_counts("#endif foo(); // x\n", [1])

    def test_c_endif_in_string_does_not_exempt_trailing_comment(self):
        self.assert_c_counts('const char* m = "#endif"; // note\n', [1])

    def test_c_else_comment_counts(self):
        self.assert_c_counts("#else // x\n", [1])

    def test_c_if_comment_counts(self):
        self.assert_c_counts("#if X // x\n", [1])

    def test_c_endif_block_comment_counts(self):
        self.assert_c_counts("#endif /* x */\n", [1])

    def test_help_lists_endif_exemption(self):
        with tempfile.TemporaryDirectory() as directory:
            result = run_script(directory, "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("#endif // comment", result.stdout)


class RatchetTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.directory = Path(self.temporary.name)
        run_git(self.directory, "init")
        run_git(self.directory, "config", "user.email", "test@example.com")
        run_git(self.directory, "config", "user.name", "Test")
        write(self.directory / "a.py", "# one\nvalue = 1\n")
        write(self.directory / "clean.py", "value = 2\n")
        run_git(self.directory, "add", "a.py", "clean.py")
        run_git(self.directory, "commit", "-m", "init")

    def tearDown(self):
        self.temporary.cleanup()

    def baseline(self):
        return json.loads((self.directory / "hack" / "comment-baseline.json").read_text())

    def test_init_check_grow_refuse_and_tighten(self):
        result = run_script(self.directory, "--init-baseline")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.baseline(), {"a.py": 1})
        self.assertEqual(run_script(self.directory, "--all").returncode, 0)
        result = run_script(self.directory, "--tighten")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("baseline unchanged", result.stdout)

        write(self.directory / "a.py", "# one\n# two\nvalue = 1\n")
        result = run_script(self.directory, "--all")
        self.assertEqual(result.returncode, 1)
        self.assertIn("FAIL a.py: current=2 baseline=1", result.stdout)
        result = run_script(self.directory, "--tighten", "--all")
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.baseline(), {"a.py": 1})

        write(self.directory / "a.py", "value = 1\n")
        self.assertEqual(run_script(self.directory, "--all").returncode, 0)
        result = run_script(self.directory, "--tighten")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(self.baseline(), {})

        write(self.directory / "clean.py", "# c\nvalue = 2\n")
        result = run_script(self.directory, "--tighten", "--all")
        self.assertEqual(result.returncode, 1)
        self.assertIn("refusing to tighten", result.stdout)
        self.assertEqual(self.baseline(), {})
        self.assertEqual(run_script(self.directory, "--all").returncode, 1)

    def test_doc_comments_are_info_only(self):
        write(self.directory / "doc.rs", "/// doc\n//! module doc\nfn main() {}\n")
        run_git(self.directory, "add", "doc.rs")
        self.assertEqual(run_script(self.directory, "--init-baseline", "--all").returncode, 0)
        self.assertEqual(self.baseline(), {"a.py": 1})
        result = run_script(self.directory, "--all")
        self.assertEqual(result.returncode, 0)
        self.assertIn("INFO doc.rs: doc=2", result.stdout)

    def test_all_exclusions(self):
        for name in (
            "deps/skip.py",
            "nix/skip.py",
            "man/skip.py",
            ".pre-commit-config.yaml",
        ):
            path = self.directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            write(path, "# skip\n")
        write(self.directory / "src.py", "# keep\n")
        run_git(self.directory, "add", "deps/skip.py", "nix/skip.py", "man/skip.py", ".pre-commit-config.yaml", "src.py")
        run_git(self.directory, "commit", "-m", "more")
        self.assertEqual(
            run_script(self.directory, "--init-baseline", "--all", "--skip-prefix", "man/").returncode,
            0,
        )
        self.assertEqual(self.baseline(), {"a.py": 1, "src.py": 1})

    def test_custom_baseline_path(self):
        result = run_script(self.directory, "--init-baseline", "--baseline", "ci/comments.json")
        self.assertEqual(result.returncode, 0, result.stderr)
        data = json.loads((self.directory / "ci" / "comments.json").read_text())
        self.assertEqual(data, {"a.py": 1})
        self.assertEqual(
            run_script(self.directory, "--all", "--baseline", "ci/comments.json").returncode,
            0,
        )

    def test_missing_file_and_help(self):
        result = run_script(self.directory, "missing.py")
        self.assertEqual(result.returncode, 2)
        self.assertIn("no such file", result.stderr)
        result = run_script(self.directory, "--help")
        self.assertEqual(result.returncode, 0)
        self.assertIn("embedded shell or Python", result.stdout)
        self.assertIn("moved to a new path", result.stdout)


if __name__ == "__main__":
    unittest.main()

#!/usr/bin/env python3
from __future__ import annotations

import argparse
import bisect
import io
import json
import re
import subprocess
import sys
import tokenize
from pathlib import Path

EXTENSIONS = {
    ".rs",
    ".c",
    ".cc",
    ".cpp",
    ".cxx",
    ".h",
    ".hh",
    ".hpp",
    ".py",
    ".nix",
    ".sh",
    ".bash",
    ".zsh",
}
SKIP_PREFIXES = ("nix/", "deps/")
SKIP_EXACT = (".pre-commit-config.yaml",)
BASELINE_REL = "hack/comment-baseline.json"
DEFAULT_ROOT = Path.cwd()

HELP = """\
Count non-exempt source comment lines and enforce a per-file ratchet baseline.

Metric: one count per distinct source line that holds at least one non-exempt
comment token. A line with code and a trailing comment counts once. A block
comment counts every line it spans. Rust /// and //! doc comments are reported
as info only, are never stored in the baseline, and never fail the check.

Rust: //, //// and /* ... */ count; /** ... */ and /*! ... */ count because
only /// and //! are exempt. /**/ counts. Nested block comments are tracked.
Attributes #[...] and #![...] are not comments. A /// or //! is doc-info only
when it is the first non-whitespace token on the line; a trailing /// or //!
after code counts as a regular comment.

Python: tokenize.COMMENT is the reference. A line-1 shebang, a line 1-2 PEP 263
coding cookie, and SPDX-License-Identifier lines are exempt.

Nix: # and /* ... */ outside "..." and ''...'' indented strings. The indented
string escapes ''${, ''', ''\\n and the ${ ... } interpolation are handled.
Comments inside ${ ... } are counted; comments in the literal string parts are
not. Comments inside embedded shell or Python in a Nix ''...'' string are out of
reach and are left to review; the grammar is not widened for them.

Shell: # at an unquoted token boundary outside quotes, with \\#, ${#var}, $#,
$((...)) and heredoc bodies handled. Heredoc bodies are skipped after a
recognized <<[-]DELIMITER; shell expansion inside them is not parsed.

C/C++: // and /* ... */ outside "...", '...' and R"d(...)d" raw strings.
Preprocessor lines are not comments. SPDX-License-Identifier lines are exempt.
These C/C++ comment forms are exempt:
  } // namespace
  } // namespace name
  } // namespace a::b
  // clang-format off
  // clang-format on
  #endif // comment

The baseline is hack/comment-baseline.json: a sorted JSON object from
repo-relative path to integer ceiling, only entries greater than zero. A file
absent from the baseline has ceiling 0. A baselined file moved to a new path has
ceiling 0 at the new path; move its baseline entry by hand. --tighten refuses to
write if any checked file exceeds its ceiling or an unlisted file has comments.
--init-baseline is manual only and is never called by the hook. With no paths,
--tighten and --init-baseline select all tracked files.

--all selects git ls-files output filtered by the supported extensions and
excludes ^nix/, ^deps/, any --skip-prefix values, and ^\\.pre-commit-config\\.yaml$.
Untracked and gitignored files are never scanned. Explicit paths may point at
deps/es-de C, C++ or Python files and are checked without the --all filters.

Exit codes: 0 pass or write; 1 check failure or --tighten refusal; 2 usage,
missing file, missing baseline, or git ls-files failure.

Output:
  FAIL path: current=N baseline=M lines=1,3,5
  WARN path: current=N baseline=M (run --tighten)
  INFO path: doc=N
  check-comments: X file(s) checked, Y failure(s), Z doc line(s)
  path: baseline M -> N
  path: baseline M -> 0 (removed)
  check-comments: baseline written with N entries
  check-comments: baseline unchanged
  check-comments: refusing to tighten: path: current=N baseline=M lines=...
  check-comments: wrote N entries to hack/comment-baseline.json
"""


class ToolError(Exception):
    pass


def line_starts(text):
    starts = [0]
    for match in re.finditer("\n", text):
        starts.append(match.end())
    return starts


def line_at(starts, index):
    return bisect.bisect_right(starts, index)


def read_text(path):
    try:
        return path.read_text(encoding="utf-8", errors="surrogateescape")
    except OSError as error:
        raise ToolError(f"cannot read {path}: {error}") from error


def read_python_text(path):
    try:
        with tokenize.open(str(path)) as handle:
            return handle.read()
    except (OSError, SyntaxError, UnicodeError) as error:
        raise ToolError(f"cannot read {path}: {error}") from error


def strip_spans(text, spans):
    chars = list(text)
    for start, end in spans:
        for index in range(start, min(end, len(chars))):
            if chars[index] != "\n":
                chars[index] = " "
    return "".join(chars)


def skip_quoted(text, quote_index, quote):
    index = quote_index + 1
    length = len(text)
    while index < length:
        if text[index] == "\\":
            index += 2
        elif text[index] == quote:
            return index + 1
        else:
            index += 1
    return length


def rust_raw_end(text, index):
    if index > 0 and (text[index - 1].isalnum() or text[index - 1] == "_"):
        return None
    match = re.match(r'(?:b|c|br|rb|cr|rc)?r(#*)"', text[index:])
    if not match:
        return None
    close = '"' + match.group(1)
    end = text.find(close, index + match.end())
    if end < 0:
        return len(text)
    return end + len(close)


def skip_rust_quote(text, index):
    if index + 1 >= len(text):
        return index + 1
    if text[index + 1] == "\\":
        return skip_quoted(text, index, "'")
    if index + 2 < len(text) and text[index + 2] == "'":
        return index + 3
    cursor = index + 1
    while cursor < len(text) and (text[cursor].isalnum() or text[cursor] == "_"):
        cursor += 1
    return cursor


def scan_rust(text):
    starts = line_starts(text)
    non_doc = set()
    doc = set()
    spans = []
    index = 0
    length = len(text)
    while index < length:
        if text.startswith("//", index):
            end = text.find("\n", index)
            if end < 0:
                end = length
            prefix = text[text.rfind("\n", 0, index) + 1:index]
            is_doc = prefix.strip() == "" and (
                text.startswith("//!", index)
                or (
                    text.startswith("///", index)
                    and not text.startswith("////", index)
                )
            )
            if is_doc:
                doc.add(line_at(starts, index))
            else:
                non_doc.add(line_at(starts, index))
            spans.append((index, end))
            index = end
            continue
        if text.startswith("/*", index):
            start = index
            start_line = line_at(starts, index)
            depth = 1
            index += 2
            while index < length and depth:
                if text.startswith("/*", index):
                    depth += 1
                    index += 2
                elif text.startswith("*/", index):
                    depth -= 1
                    index += 2
                else:
                    index += 1
            end_line = line_at(starts, max(start, index - 1))
            non_doc.update(range(start_line, end_line + 1))
            spans.append((start, index))
            continue
        raw_end = rust_raw_end(text, index)
        if raw_end is not None:
            index = raw_end
            continue
        character = text[index]
        if character == '"':
            index = skip_quoted(text, index, '"')
            continue
        if character == "'":
            index = skip_rust_quote(text, index)
            continue
        if character in "bc" and index + 1 < length and text[index + 1] == '"':
            index = skip_quoted(text, index + 1, '"')
            continue
        if character in "bc" and index + 1 < length and text[index + 1] == "'":
            index = skip_quoted(text, index + 1, "'")
            continue
        index += 1
    non_doc -= doc
    return non_doc, doc, spans


def cpp_raw_end(text, index):
    match = re.match(r'(?:u8|u|U|L)?R"', text[index:])
    if not match:
        return None
    open_paren = text.find("(", index + match.end())
    if open_paren < 0:
        return len(text)
    delimiter = text[index + match.end():open_paren]
    close = ")" + delimiter + '"'
    end = text.find(close, open_paren + 1)
    if end < 0:
        return len(text)
    return end + len(close)


CPP_NAMESPACE_COMMENT = re.compile(
    r"[ \t]*\} // namespace"
    r"(?: [A-Za-z_][A-Za-z0-9_]*(?:::[A-Za-z_][A-Za-z0-9_]*)*)?[ \t]*"
)
CPP_ENDIF_COMMENT = re.compile(r"[ \t]*#[ \t]*endif[ \t]*//.*")


def source_line(text, index):
    line_start = text.rfind("\n", 0, index) + 1
    line_end = text.find("\n", index)
    if line_end < 0:
        line_end = len(text)
    return text[line_start:line_end].rstrip("\r")


def cpp_formatter_comment(text, index):
    line = source_line(text, index)
    if line.strip() in {"// clang-format off", "// clang-format on"}:
        return True
    return bool(CPP_NAMESPACE_COMMENT.fullmatch(line))


def cpp_endif_comment(text, index):
    return bool(CPP_ENDIF_COMMENT.fullmatch(source_line(text, index)))


def scan_c(text):
    starts = line_starts(text)
    non_doc = set()
    spans = []
    index = 0
    length = len(text)
    while index < length:
        if text.startswith("//", index):
            end = text.find("\n", index)
            if end < 0:
                end = length
            if not cpp_formatter_comment(text, index) and not cpp_endif_comment(text, index):
                non_doc.add(line_at(starts, index))
            spans.append((index, end))
            index = end
            continue
        if text.startswith("/*", index):
            start = index
            start_line = line_at(starts, index)
            end = text.find("*/", index + 2)
            index = length if end < 0 else end + 2
            end_line = line_at(starts, max(start, index - 1))
            non_doc.update(range(start_line, end_line + 1))
            spans.append((start, index))
            continue
        raw_end = cpp_raw_end(text, index)
        if raw_end is not None:
            index = raw_end
            continue
        character = text[index]
        if character == '"':
            index = skip_quoted(text, index, '"')
            continue
        if character == "'":
            index = skip_quoted(text, index, "'")
            continue
        string_prefix = re.match(r'(?:u8|u|U|L)(?:"|\')', text[index:])
        if string_prefix:
            index = skip_quoted(text, index + len(string_prefix.group(0)) - 1, string_prefix.group(0)[-1])
            continue
        index += 1
    return non_doc, set(), spans


def scan_python(path):
    text = read_python_text(path)
    starts = line_starts(text)
    non_doc = set()
    spans = []
    try:
        tokens = tokenize.generate_tokens(io.StringIO(text).readline)
        for token in tokens:
            if token.type != tokenize.COMMENT:
                continue
            line = token.start[0]
            value = token.string
            start = starts[line - 1] + token.start[1]
            end = starts[token.end[0] - 1] + token.end[1]
            spans.append((start, end))
            if line == 1 and value.startswith("#!"):
                continue
            if line <= 2 and re.match(r"#.*coding[:=]\s*[-\w.]+", value):
                continue
            if "SPDX-License-Identifier:" in value:
                continue
            non_doc.add(line)
    except (tokenize.TokenError, IndentationError) as error:
        raise ToolError(f"cannot tokenize {path}: {error}") from error
    return non_doc, set(), spans


def nix_code_comment(text, index, starts, non_doc, spans):
    end = text.find("\n", index)
    if end < 0:
        end = len(text)
    non_doc.add(line_at(starts, index))
    spans.append((index, end))
    return end


def nix_block_comment(text, index, starts, non_doc, spans):
    start = index
    start_line = line_at(starts, index)
    depth = 1
    index += 2
    length = len(text)
    while index < length and depth:
        if text.startswith("/*", index):
            depth += 1
            index += 2
        elif text.startswith("*/", index):
            depth -= 1
            index += 2
        else:
            index += 1
    end_line = line_at(starts, max(start, index - 1))
    non_doc.update(range(start_line, end_line + 1))
    spans.append((start, index))
    return index


def scan_nix(text):
    starts = line_starts(text)
    non_doc = set()
    spans = []
    index = 0
    length = len(text)
    stack = [["code", None, 0]]
    while index < length:
        kind = stack[-1][0]
        if kind == "code":
            if text[index] == "#":
                index = nix_code_comment(text, index, starts, non_doc, spans)
                continue
            if text.startswith("/*", index):
                index = nix_block_comment(text, index, starts, non_doc, spans)
                continue
            if text[index] == '"':
                stack.append(["double", None, 0])
                index += 1
                continue
            if text.startswith("''", index):
                stack.append(["indented", None, 0])
                index += 2
                continue
            if stack[-1][1] == "}" and text[index] == "}":
                if stack[-1][2] == 0:
                    stack.pop()
                else:
                    stack[-1][2] -= 1
                index += 1
                continue
            if stack[-1][1] == "}" and text[index] == "{":
                stack[-1][2] += 1
                index += 1
                continue
            index += 1
            continue
        if kind == "double":
            if text[index] == "\\":
                index += 2
            elif text[index] == '"':
                stack.pop()
                index += 1
            elif text.startswith("${", index):
                stack.append(["code", "}", 0])
                index += 2
            else:
                index += 1
            continue
        if text.startswith("''${", index):
            index += 4
        elif text.startswith("''$", index):
            index += 3
        elif text.startswith("'''", index):
            index += 3
        elif text.startswith("''\\", index):
            index += 3
        elif text.startswith("''", index):
            stack.pop()
            index += 2
        elif text.startswith("${", index):
            stack.append(["code", "}", 0])
            index += 2
        else:
            index += 1
    return non_doc, set(), spans


def shell_quote_end(text, index):
    quote = text[index]
    index += 1
    length = len(text)
    while index < length:
        if quote == '"' and text[index] == "\\":
            index += 2
        elif text[index] == quote:
            return index + 1
        else:
            index += 1
    return length


def shell_braced_end(text, index):
    depth = 1
    index += 2
    length = len(text)
    while index < length:
        if text.startswith("${", index):
            depth += 1
            index += 2
        elif text[index] == "}":
            depth -= 1
            index += 1
            if depth == 0:
                return index
        elif text[index] == "\\":
            index += 2
        elif text[index] in "'\"":
            index = shell_quote_end(text, index)
        else:
            index += 1
    return length


def shell_arithmetic_end(text, index):
    depth = 0
    index += 3
    length = len(text)
    while index < length:
        if text[index] == "(":
            depth += 1
            index += 1
        elif text[index] == ")":
            if depth == 0 and index + 1 < length and text[index + 1] == ")":
                return index + 2
            depth = max(0, depth - 1)
            index += 1
        elif text[index] == "\\":
            index += 2
        elif text[index] in "'\"":
            index = shell_quote_end(text, index)
        else:
            index += 1
    return length


def shell_heredoc(text, index):
    length = len(text)
    cursor = index + 2
    strip_tabs = False
    if cursor < length and text[cursor] == "-":
        strip_tabs = True
        cursor += 1
    while cursor < length and text[cursor] in " \t":
        cursor += 1
    if cursor >= length:
        return cursor, None
    if text[cursor] in "'\"":
        quote = text[cursor]
        cursor += 1
        start = cursor
        while cursor < length and text[cursor] != quote:
            cursor += 1
        word = text[start:cursor]
        if cursor < length:
            cursor += 1
    else:
        start = cursor
        while cursor < length and text[cursor] not in " \t\r\n;|&()<>":
            if text[cursor] == "\\":
                cursor += 2
            else:
                cursor += 1
        word = text[start:cursor]
    if not word:
        return cursor, None
    return cursor, (word.replace("\\", ""), strip_tabs)


def skip_heredoc_bodies(text, index, pending):
    length = len(text)
    index += 1
    for word, strip_tabs in pending:
        while index < length:
            line_end = text.find("\n", index)
            if line_end < 0:
                line_end = length
            line = text[index:line_end]
            compare = line.lstrip("\t") if strip_tabs else line
            index = line_end + 1 if line_end < length else length
            if compare == word:
                break
    return index


def scan_shell(text):
    starts = line_starts(text)
    non_doc = set()
    spans = []
    index = 0
    length = len(text)
    pending = []
    previous = ""
    while index < length:
        character = text[index]
        if character == "\n":
            if pending:
                index = skip_heredoc_bodies(text, index, pending)
                pending = []
            else:
                index += 1
            previous = "\n"
            continue
        if text.startswith("<<<", index):
            index += 3
            previous = "<"
            continue
        if text.startswith("<<", index):
            next_index, heredoc = shell_heredoc(text, index)
            if heredoc is not None:
                pending.append(heredoc)
            index = next_index
            previous = "<"
            continue
        if character == "\\":
            index = min(index + 2, length)
            previous = "x"
            continue
        if character == "'":
            index = shell_quote_end(text, index)
            previous = "x"
            continue
        if character == '"':
            index = shell_quote_end(text, index)
            previous = "x"
            continue
        if text.startswith("$'", index):
            index = shell_quote_end(text, index + 1)
            previous = "x"
            continue
        if text.startswith('$"', index):
            index = shell_quote_end(text, index + 1)
            previous = "x"
            continue
        if text.startswith("${", index):
            index = shell_braced_end(text, index)
            previous = "x"
            continue
        if text.startswith("$((", index):
            index = shell_arithmetic_end(text, index)
            previous = "x"
            continue
        if text.startswith("$#", index):
            index += 2
            previous = "x"
            continue
        if character == "#":
            at_boundary = previous == "" or previous in " \t\r\n;|&()<>"
            if at_boundary:
                if line_at(starts, index) == 1 and text.startswith("#!", index):
                    end = text.find("\n", index)
                    if end < 0:
                        end = length
                    spans.append((index, end))
                    index = end
                    previous = "\n"
                    continue
                end = text.find("\n", index)
                if end < 0:
                    end = length
                non_doc.add(line_at(starts, index))
                spans.append((index, end))
                index = end
                previous = "\n"
                continue
        previous = character
        index += 1
    return non_doc, set(), spans


def exempt_spdx(non_doc, lines):
    return {
        line
        for line in non_doc
        if 0 < line <= len(lines) and "SPDX-License-Identifier:" not in lines[line - 1]
    }


def analyze(path):
    suffix = path.suffix.lower()
    if suffix not in EXTENSIONS:
        raise ToolError(f"unsupported file type: {path}")
    if suffix == ".py":
        non_doc, doc, spans = scan_python(path)
        return sorted(non_doc), sorted(doc), spans
    text = read_text(path)
    lines = text.splitlines()
    if suffix == ".rs":
        non_doc, doc, spans = scan_rust(text)
    elif suffix in {".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp"}:
        non_doc, doc, spans = scan_c(text)
    elif suffix == ".nix":
        non_doc, doc, spans = scan_nix(text)
    elif suffix in {".sh", ".bash", ".zsh"}:
        non_doc, doc, spans = scan_shell(text)
    else:
        raise ToolError(f"unsupported file type: {path}")
    return sorted(exempt_spdx(non_doc, lines)), sorted(doc), spans


def repo_root():
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ToolError("not inside a git repository")
    return Path(result.stdout.strip())


def path_key(root, path):
    try:
        relative = path.absolute().relative_to(root.absolute())
    except ValueError:
        return None
    return relative.as_posix()


def selected_files(root, arguments, all_files, extra_skip_prefixes=()):
    skip_prefixes = SKIP_PREFIXES + tuple(extra_skip_prefixes)
    if all_files:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=root,
            capture_output=True,
        )
        if result.returncode != 0:
            raise ToolError("git ls-files failed")
        names = [
            name.decode("utf-8", "surrogateescape")
            for name in result.stdout.split(b"\0")
            if name
        ]
        files = []
        for name in sorted(names):
            if Path(name).suffix.lower() not in EXTENSIONS:
                continue
            if any(name.startswith(prefix) for prefix in skip_prefixes):
                continue
            if name in SKIP_EXACT:
                continue
            files.append(root / name)
        return files
    files = []
    seen = set()
    for argument in arguments:
        path = Path(argument)
        if not path.exists():
            raise ToolError(f"no such file: {argument}")
        if not path.is_file():
            raise ToolError(f"not a file: {argument}")
        if path.suffix.lower() not in EXTENSIONS:
            raise ToolError(f"unsupported file type: {argument}")
        key = path_key(root, path)
        dedupe = key if key is not None else str(path.absolute())
        if dedupe in seen:
            continue
        seen.add(dedupe)
        files.append(path)
    return files


def load_baseline(root, baseline_rel=BASELINE_REL):
    path = root / baseline_rel
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ToolError(f"cannot read {baseline_rel}: {error}") from error
    if not isinstance(data, dict):
        raise ToolError(f"{baseline_rel} must contain a JSON object")
    baseline = {}
    for key, value in data.items():
        if not isinstance(key, str):
            raise ToolError(f"{baseline_rel} has a non-string key")
        if type(value) is not int or value < 0:
            raise ToolError(f"{baseline_rel} has an invalid ceiling for {key}")
        if value > 0:
            baseline[key] = value
    return baseline


def write_baseline(root, baseline, baseline_rel=BASELINE_REL):
    path = root / baseline_rel
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(baseline, indent=2, sort_keys=True) + "\n"
    try:
        path.write_text(text, encoding="utf-8")
    except OSError as error:
        raise ToolError(f"cannot write {baseline_rel}: {error}") from error


def check_mode(root, files, baseline_rel=BASELINE_REL):
    baseline = load_baseline(root, baseline_rel)
    failures = 0
    doc_total = 0
    for path in files:
        key = path_key(root, path) or str(path.absolute())
        non_doc, doc, spans = analyze(path)
        ceiling = baseline.get(key, 0)
        doc_total += len(doc)
        if len(non_doc) > ceiling:
            failures += 1
            lines = ",".join(str(line) for line in non_doc)
            print(f"FAIL {key}: current={len(non_doc)} baseline={ceiling} lines={lines}")
        elif len(non_doc) < ceiling:
            print(f"WARN {key}: current={len(non_doc)} baseline={ceiling} (run --tighten)")
        if doc:
            print(f"INFO {key}: doc={len(doc)}")
    print(
        f"check-comments: {len(files)} file(s) checked, "
        f"{failures} failure(s), {doc_total} doc line(s)"
    )
    return 1 if failures else 0


def tighten_mode(root, files, baseline_rel=BASELINE_REL):
    baseline = load_baseline(root, baseline_rel)
    current = {}
    failures = 0
    for path in files:
        key = path_key(root, path)
        if key is None:
            raise ToolError(f"cannot use a path outside the repository: {path}")
        non_doc, doc, spans = analyze(path)
        current[key] = len(non_doc)
        ceiling = baseline.get(key, 0)
        if len(non_doc) > ceiling:
            failures += 1
            lines = ",".join(str(line) for line in non_doc)
            print(
                f"check-comments: refusing to tighten: {key}: "
                f"current={len(non_doc)} baseline={ceiling} lines={lines}"
            )
    if failures:
        return 1
    changed = 0
    for key, count in current.items():
        ceiling = baseline.get(key, 0)
        if count > 0 and ceiling != count:
            print(f"{key}: baseline {ceiling} -> {count}")
            baseline[key] = count
            changed += 1
        elif count == 0 and key in baseline:
            print(f"{key}: baseline {ceiling} -> 0 (removed)")
            del baseline[key]
            changed += 1
    if changed:
        write_baseline(root, baseline, baseline_rel)
        print(f"check-comments: baseline written with {len(baseline)} entries")
    else:
        print("check-comments: baseline unchanged")
    return 0


def init_baseline(root, files, baseline_rel=BASELINE_REL):
    baseline = {}
    for path in files:
        key = path_key(root, path)
        if key is None:
            raise ToolError(f"cannot use a path outside the repository: {path}")
        non_doc, doc, spans = analyze(path)
        if non_doc:
            baseline[key] = len(non_doc)
    write_baseline(root, baseline, baseline_rel)
    print(f"check-comments: wrote {len(baseline)} entries to {baseline_rel}")
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        description=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("paths", nargs="*", help="explicit files to check")
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_files",
        help="scan tracked files (default for --tighten and --init-baseline)",
    )
    parser.add_argument("--tighten", action="store_true", help="lower ceilings to current counts")
    parser.add_argument(
        "--init-baseline",
        action="store_true",
        help="write the baseline from the selected files",
    )
    parser.add_argument(
        "--baseline",
        default=BASELINE_REL,
        help=f"baseline path relative to repository root (default: {BASELINE_REL})",
    )
    parser.add_argument(
        "--skip-prefix",
        action="append",
        default=[],
        help="additional repo-relative path prefix to skip in --all mode (repeatable)",
    )
    return parser


def run(argv):
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.tighten and args.init_baseline:
        parser.error("--tighten and --init-baseline are mutually exclusive")
    if args.all_files and args.paths:
        parser.error("--all cannot be combined with explicit paths")
    select_all = args.all_files or (
        not args.paths and (args.tighten or args.init_baseline)
    )
    if not select_all and not args.paths:
        parser.error("give explicit files or --all")
    try:
        root = repo_root()
        files = selected_files(root, args.paths, select_all, args.skip_prefix)
        if args.init_baseline:
            return init_baseline(root, files, args.baseline)
        if args.tighten:
            return tighten_mode(root, files, args.baseline)
        return check_mode(root, files, args.baseline)
    except ToolError as error:
        print(f"check-comments: error: {error}", file=sys.stderr)
        return 2


def main():
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())

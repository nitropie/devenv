#!/usr/bin/env python3
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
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
    ".json",
}
CORPUS_REL = "hack/bead-ref-corpus.json"
DEFAULT_CORPUS = Path(__file__).with_name("bead-ref-corpus.json")
BASELINE_REL = "hack/comment-baseline.json"
EXCLUDED_PREFIXES = (".beads/", "docs/", "CHANGELOG", "nix/", "deps/")
EXCLUDED_FILES = (BASELINE_REL, CORPUS_REL)
EXCLUSION_LABELS = EXCLUDED_PREFIXES + EXCLUDED_FILES
TRUNCATE = 200

FULL_RE = r"bad-penguin-[a-z0-9]+(?:\.[a-z0-9]+)*"
SHORTHAND_RE = (
    r"(?<![\w:])"
    r"\((?:"
    r"[a-z]{2,}[0-9][a-z0-9]*"
    r"|[a-z]*[0-9][a-z0-9]*[a-z][a-z0-9]*"
    r"|[a-z]{2,3}(?=\.[1-9][0-9]*(?:\.|\)))"
    r")(?:\.[0-9][a-z0-9]*)+\)"
)

HELP = """\
Reject full bead ids and parenthesised shorthand in owned source and config.

The full-id pattern and the parenthesised shorthand pattern are frozen and
validated against hack/bead-ref-corpus.json on every run: every positive must
match, every negative and expected miss must not. A corpus that stops obeying
the patterns fails the run instead of scanning. Bare shorthand in running text
is not detected by this tool; review covers it.

Modes:
  check-bead-refs.py FILE...   hook mode: scan only the files given
  check-bead-refs.py --all     full-tree mode: every git ls-files entry

The first output line names the mode and the file count. The exclusion list is
printed on every run. A hit prints:
  path:line: <offending line, trimmed to 200 chars> (full id|shorthand)
Exit codes: 0 clean, 1 hit, 2 usage or repository error.
"""


class ToolError(Exception):
    pass


def repo_root(start: Path) -> Path:
    result = subprocess.run(
        ["git", "rev-parse", "--show-toplevel"],
        cwd=start,
        capture_output=True,
        text=True,
    )
    if result.returncode != 0:
        raise ToolError("not inside a git repository")
    return Path(result.stdout.strip())


def relative_key(root: Path, path: Path) -> str | None:
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return None


def excluded(key: str, excluded_prefixes: tuple[str, ...], excluded_files: tuple[str, ...]) -> bool:
    if any(key.startswith(prefix) for prefix in excluded_prefixes):
        return True
    return key in excluded_files


def ignored_extension(key: str) -> bool:
    return Path(key).suffix.lower() not in EXTENSIONS


def selected_files(root: Path, arguments: list[str], all_files: bool) -> list[Path]:
    if all_files:
        result = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=root,
            capture_output=True,
        )
        if result.returncode != 0:
            raise ToolError("git ls-files failed")
        names = sorted(
            name.decode("utf-8", "surrogateescape")
            for name in result.stdout.split(b"\0")
            if name
        )
        return [root / name for name in names]
    files = []
    for argument in arguments:
        path = Path(argument)
        key = relative_key(root, path)
        if key is None:
            raise ToolError(f"file is outside the repository: {argument}")
        files.append(path)
    return files


def resolve_corpus_path(root: Path, corpus_arg: str | None) -> Path:
    if corpus_arg is not None:
        return Path(corpus_arg)
    if DEFAULT_CORPUS.exists():
        return DEFAULT_CORPUS
    return root / CORPUS_REL


def load_corpus(path: Path) -> dict[str, list[str]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise ToolError(f"cannot read {path}: {error}") from error
    if not isinstance(data, dict):
        raise ToolError(f"{path} must be a JSON object")
    corpus = {}
    for key in ("positives", "negatives", "expectedMisses"):
        values = data.get(key)
        if not isinstance(values, list) or not all(isinstance(value, str) for value in values):
            raise ToolError(f"{path} has an invalid {key} list")
        corpus[key] = values
    return corpus


FULL_PATTERN = re.compile(FULL_RE)
SHORTHAND_PATTERN = re.compile(SHORTHAND_RE)


def find_refs(text: str) -> list[tuple[str, str]]:
    found = []
    for match in FULL_PATTERN.finditer(text):
        found.append(("full id", match.group(0)))
    for match in SHORTHAND_PATTERN.finditer(text):
        found.append(("shorthand", match.group(0)))
    return found


def validate_corpus(corpus: dict[str, list[str]]) -> None:
    for value in corpus["positives"]:
        if not find_refs(value):
            raise ToolError(f"{CORPUS_REL}: positive does not match: {value}")
    for key in ("negatives", "expectedMisses"):
        for value in corpus[key]:
            if find_refs(value):
                raise ToolError(f"{CORPUS_REL}: {key} entry matches: {value}")


def truncate(line: str) -> str:
    text = line.strip()
    if len(text) <= TRUNCATE:
        return text
    return text[:TRUNCATE] + "..."


def scan_file(
    root: Path,
    path: Path,
    excluded_prefixes: tuple[str, ...],
    excluded_files: tuple[str, ...],
) -> list[str]:
    key = relative_key(root, path)
    if key is None:
        raise ToolError(f"file is outside the repository: {path}")
    if excluded(key, excluded_prefixes, excluded_files) or ignored_extension(key):
        return []
    try:
        text = path.read_text(encoding="utf-8", errors="surrogateescape")
    except FileNotFoundError:
        return []
    except OSError as error:
        raise ToolError(f"cannot read {key}: {error}") from error
    hits = []
    for number, line in enumerate(text.splitlines(), 1):
        for pattern, _token in find_refs(line):
            hits.append(f"{key}:{number}: {truncate(line)} ({pattern})")
    return hits


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=HELP,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("files", nargs="*", help="files to scan in hook mode")
    parser.add_argument(
        "--all",
        action="store_true",
        dest="all_files",
        help="scan every tracked file in the repository",
    )
    parser.add_argument(
        "--corpus",
        default=None,
        help="path to bead-ref-corpus.json (defaults to bundled corpus)",
    )
    parser.add_argument(
        "--exclude-prefix",
        action="append",
        default=[],
        help="additional repo-relative path prefix to exclude (repeatable)",
    )
    parser.add_argument(
        "--exclude-file",
        action="append",
        default=[],
        help="additional repo-relative file path to exclude (repeatable)",
    )
    return parser


def run(argv: list[str]) -> int:
    if not argv:
        print(HELP, end="")
        return 2
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    if args.all_files and args.files:
        print("check-bead-refs: --all takes no file arguments", file=sys.stderr)
        return 2
    if not args.all_files and not args.files:
        print("check-bead-refs: give files or --all", file=sys.stderr)
        return 2
    excluded_prefixes = EXCLUDED_PREFIXES + tuple(args.exclude_prefix)
    excluded_files = EXCLUDED_FILES + tuple(args.exclude_file)
    exclusion_labels = excluded_prefixes + excluded_files
    try:
        root = repo_root(Path.cwd())
        corpus_path = resolve_corpus_path(root, args.corpus)
        corpus = load_corpus(corpus_path)
        validate_corpus(corpus)
        files = selected_files(root, args.files, args.all_files)
    except ToolError as error:
        print(f"check-bead-refs: {error}", file=sys.stderr)
        return 2
    mode = "full-tree" if args.all_files else "hook"
    print(f"check-bead-refs: mode={mode} files={len(files)}")
    print(f"check-bead-refs: exclusions: {', '.join(exclusion_labels)}")
    failures = []
    for path in files:
        failures.extend(scan_file(root, path, excluded_prefixes, excluded_files))
    for failure in failures:
        print(failure)
    if failures:
        print(f"check-bead-refs: {len(failures)} reference(s) found")
        return 1
    print("check-bead-refs: 0 reference(s) found")
    return 0


def main() -> int:
    return run(sys.argv[1:])


if __name__ == "__main__":
    sys.exit(main())

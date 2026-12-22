#!/usr/bin/env python3
"""Checks that every documentation link of the repository resolves.

Two kinds of reference are checked, in every text file of the repository
(documentation, code, tests, configuration):

1. Markdown links ``[text](target)`` in ``.md`` files: the target file must
   exist (relative to the linking file) and, for ``file.md#anchor`` or
   ``#anchor``, the anchor must match a heading of the target (GitHub slug).
2. Plain mentions of a Markdown file (``docs/api-extension.en.md §4`` in a
   comment, ``seccomp/README.md`` in CLAUDE.md): the path must resolve from
   the mentioning file's directory or from the repository root. A bare file
   name (no directory) must exist somewhere in the repository.

Mentions of the other repository's files are listed in EXTERNAL_REFS (or
written with its name as prefix, ``obfusk8-extension/docs/…``); when that
repository is checked out next to this one, they are verified there.
KNOWN_ABSENT lists documents that never were in the repository (reports of
the initial audit). Relative links that leave the repository towards the
forge (``../../releases``) are GitHub pages, not files.
Plain mentions are not checked in docs/archives/ (historical text, kept as
it was written; its Markdown links are checked) nor in generated bench
results. Standard library only: runs on the host and in the test container.

Usage: python3 tools/check-doc-links.py [REPO_ROOT]   (exit 1 on any break)
"""

from __future__ import annotations

import os
import re
import sys
import unicodedata
from pathlib import Path

# Mentions of the sibling repository (obfusk8-extension), relative to its root.
SIBLING = "obfusk8-extension"
EXTERNAL_REFS = {
    "docs/auth-oidc.md",
    "docs/auth-oidc.en.md",
    "docs/configuration.md",
    "docs/configuration.en.md",
    "docs/firefox.md",
    "docs/firefox.en.md",
    "docs/architecture.md",
}
# Reports of the initial security audit, kept outside the repository.
KNOWN_ABSENT = {"plan_audit.md", "plan_audit_consolide.md"}
FORGE_LINK = re.compile(r"^(\.\./)+(releases|issues|pulls|wiki|tags|security)\b")
# This script and its test name missing files on purpose.
SKIPPED_FILES = {"tools/check-doc-links.py", "app/tests/test_doc_links.py"}

SKIP_DIRS = {
    ".git",
    "node_modules",
    "build",
    "dist",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    ".ruff_cache",
    ".pytest_cache",
    "secrets",
}
NO_MENTION_PREFIXES = ("docs/archives/", "benchmarks/results/")
TEXT_SUFFIXES = {
    ".md",
    ".py",
    ".ts",
    ".mjs",
    ".js",
    ".sh",
    ".yml",
    ".yaml",
    ".json",
    ".toml",
    ".txt",
    ".cfg",
    ".in",
    ".lock",
    ".example",
    ".html",
    ".css",
    ".conf",
    ".ini",
    ".patch",
}
TEXT_NAMES = {"Dockerfile", "NOTICE", "LICENSE", "pre-commit"}

MD_LINK = re.compile(r"!?\[[^\]\n]*\]\(\s*<?([^)\s>]+)>?(?:\s+\"[^\"]*\")?\s*\)")
# Not after a placeholder (`<phase>-report.md`, `…-report.md`).
MENTION = re.compile(r"(?<![\w/.\-#\[(<>…*])((?:\.\.?/)*(?:[\w.\-]+/)*[\w\-][\w.\-]*\.md)(?![\w\-/])")
HEADING = re.compile(r"^(#{1,6})\s+(.*?)\s*#*\s*$")
FENCE = re.compile(r"^\s*(```|~~~)")


def text_files(root: Path) -> list[Path]:
    found = []
    for directory, dirs, files in os.walk(root):
        dirs[:] = [d for d in dirs if d not in SKIP_DIRS]
        for name in files:
            path = Path(directory, name)
            if path.suffix in TEXT_SUFFIXES or name in TEXT_NAMES:
                found.append(path)
    return sorted(found)


def slug(heading: str) -> str:
    """GitHub's anchor for a heading: lower case, markup and punctuation dropped, spaces to hyphens."""
    text = re.sub(r"`([^`]*)`", r"\1", heading)
    text = re.sub(r"\[([^\]]*)\]\([^)]*\)", r"\1", text)
    text = text.replace("*", "").replace("_", "_").strip().lower()
    kept = []
    for char in text:
        category = unicodedata.category(char)
        if char in "-_ " or category[0] in "LN" or category == "Mn":
            kept.append(char)
    return "".join(kept).replace(" ", "-")


def anchors(path: Path, cache: dict[Path, set[str]]) -> set[str]:
    if path not in cache:
        seen: dict[str, int] = {}
        result = set()
        in_fence = False
        for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
            if FENCE.match(line):
                in_fence = not in_fence
                continue
            match = None if in_fence else HEADING.match(line)
            if match:
                base = slug(match.group(2))
                count = seen.get(base, 0)
                seen[base] = count + 1
                result.add(base if count == 0 else f"{base}-{count}")
        for explicit in re.findall(
            r"<a\s+(?:name|id)=\"([^\"]+)\"", path.read_text(encoding="utf-8", errors="replace")
        ):
            result.add(explicit)
        cache[path] = result
    return cache[path]


def strip_code_blocks(lines: list[str]) -> list[tuple[int, str]]:
    kept, in_fence = [], False
    for number, line in enumerate(lines, 1):
        if FENCE.match(line):
            in_fence = not in_fence
            continue
        if not in_fence:
            kept.append((number, line))
    return kept


class _Repo:
    """What the checks need to know about the repository being checked."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()
        all_paths = {
            p.relative_to(self.root).as_posix()
            for d, _, fs in os.walk(self.root)
            for p in (Path(d, f) for f in fs)
            if not (set(p.relative_to(self.root).parts) & SKIP_DIRS)
        }
        self.basenames = {p.rsplit("/", 1)[-1] for p in all_paths} | {ref.rsplit("/", 1)[-1] for ref in EXTERNAL_REFS}
        self.sibling = self.root.parent / SIBLING
        self.cache: dict[Path, set[str]] = {}

    def link_error(self, path: Path, target: str) -> str | None:
        """Why the Markdown link target is broken, or None."""
        if re.match(r"^[a-z][a-z0-9+.\-]*:", target, re.IGNORECASE) or FORGE_LINK.match(target):
            return None  # http:, https:, mailto:…, pages of the forge
        file_part, _, anchor = target.partition("#")
        dest = path if not file_part else (path.parent / file_part).resolve()
        if not dest.exists():
            return f"lien cassé : {target}"
        if anchor and dest.suffix == ".md" and anchor not in anchors(dest, self.cache):
            return f"ancre absente : {target}"
        return None

    def mention_resolves(self, path: Path, mention: str) -> bool:
        if mention in KNOWN_ABSENT:
            return True
        if mention.startswith(SIBLING + "/"):
            return not self.sibling.is_dir() or (self.root.parent / mention).exists()
        if "/" not in mention:
            return mention in self.basenames
        if (path.parent / mention).resolve().exists() or (self.root / mention).exists():
            return True
        return mention in EXTERNAL_REFS and (not self.sibling.is_dir() or (self.sibling / mention).exists())


def _check_file(repo: _Repo, path: Path, rel: str) -> list[str]:
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except UnicodeDecodeError:
        return []
    is_md = path.suffix == ".md"
    errors = []
    for number, line in strip_code_blocks(lines) if is_md else enumerate(lines, 1):
        link_spans = []
        for match in MD_LINK.finditer(line) if is_md else ():
            link_spans.append(match.span())
            error = repo.link_error(path, match.group(1))
            if error:
                errors.append(f"{rel}:{number}: {error}")
        if rel.startswith(NO_MENTION_PREFIXES):
            continue
        for match in MENTION.finditer(line):
            in_link = any(start <= match.start() < end for start, end in link_spans)
            if not in_link and not repo.mention_resolves(path, match.group(1)):
                errors.append(f"{rel}:{number}: mention d'un fichier absent : {match.group(1)}")
    return errors


def check(root: Path) -> list[str]:
    repo = _Repo(root)
    errors: list[str] = []
    for path in text_files(repo.root):
        rel = path.relative_to(repo.root).as_posix()
        if rel not in SKIPPED_FILES:
            errors.extend(_check_file(repo, path, rel))
    return errors


def main() -> int:
    root = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent
    errors = check(root)
    for error in errors:
        print(error)
    print(f"check-doc-links : {len(errors)} lien(s) cassé(s)" if errors else "check-doc-links : aucun lien cassé")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())

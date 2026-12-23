# Copyright (C) 2026 CARROLAGGI Xavier
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU Affero General Public License as published
# by the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU Affero General Public License for more details.
#
# You should have received a copy of the GNU Affero General Public License
# along with this program. If not, see <https://www.gnu.org/licenses/>.
"""
Search of a term the reviewer adds by hand to a DOCX or a CSV (D-092): the
detection missed a value, the reviewer selects it on the review page and
every occurrence in the document is masked.

ONE search, on the server: the occurrences shown to the reviewer are the very
intervals the finalization masks (main.py keeps them with the job and the
client only sends their ids back), so what is seen is what is masked.

Matching, on the text the analyzer reads (text_normalization: invisible
characters removed, special spaces made plain, NFC, typographic apostrophes),
then folded character by character without changing its length: lower case,
accents removed, every dash a hyphen-minus. Whole words: an edge of the term
that is a letter or a digit must not touch another letter or digit in the
text ("Ali" does not match "qualité" nor "Ali2"); "_", "-", the apostrophe
and punctuation are word limits. Any run of white space in the term matches
any run of white space in the text (a line break inside a cell included).
The term is literal text, never a pattern (re.escape).

Positions come back on the ORIGINAL block text (NormalizedText.to_original):
an invisible character inside an occurrence is covered by it.

Cost (measured on 2026-12-23, image of D-091): normalization and folding
take about 0.75 s per million characters, once per job, at the first search
(TermIndex); each search is then one regular expression scan.

Nothing of the term is kept: the index holds the document's own text (it
goes with the job, D-015), a search returns positions only.
"""

from __future__ import annotations

import functools
import re
import unicodedata
from collections.abc import Hashable, Iterable
from dataclasses import dataclass

from text_normalization import normalize_for_analysis

# Shortest term, counted in letters and digits after normalization: one
# letter would mask every "a" and "y" of a document.
MIN_TERM_ALNUM = 2
_ALNUM = r"[^\W_]"


class TooManyOccurrences(Exception):
    """More occurrences than the caller accepts: the search is refused, never cut."""


@dataclass(frozen=True)
class Occurrence:
    block: Hashable
    start: int
    end: int


@functools.lru_cache(maxsize=4096)
def _fold_char(char: str) -> str:
    """One character, folded to one character: a dash becomes "-", a letter
    loses its case and its accents. A character whose folded form is not a
    single character stays as it is (lengths never change)."""
    if unicodedata.category(char) == "Pd":
        return "-"
    base = unicodedata.normalize("NFD", char)[:1].lower()
    return base if len(base) == 1 else char


def fold(text: str) -> str:
    return "".join(map(_fold_char, text))


def compile_term(term: str) -> re.Pattern[str] | None:
    """The pattern of `term`, or None when it has fewer than MIN_TERM_ALNUM
    letters and digits once normalized (nothing to search)."""
    folded = fold(normalize_for_analysis(term).text)
    words = folded.split()
    if sum(char.isalnum() for char in folded) < MIN_TERM_ALNUM:
        return None
    body = r"\s+".join(map(re.escape, words))
    before = f"(?<!{_ALNUM})" if words[0][0].isalnum() else ""
    after = f"(?!{_ALNUM})" if words[-1][-1].isalnum() else ""
    return re.compile(before + body + after)


@dataclass(frozen=True)
class _Block:
    block: Hashable
    text: str
    folded: str
    shifted: bool  # normalization changed positions: map each match back


class TermIndex:
    """The blocks of one document, normalized and folded once."""

    def __init__(self, blocks: Iterable[tuple[Hashable, str]]) -> None:
        self._blocks: list[_Block] = []
        for block, text in blocks:
            if not text.strip():
                continue
            normalized = normalize_for_analysis(text)
            # Every rule of text_normalization changes the text when it applies (a character
            # removed, replaced or recomposed): the same text is the identity map.
            self._blocks.append(_Block(block, text, fold(normalized.text), normalized.text != text))

    def find(self, pattern: re.Pattern[str], limit: int) -> list[Occurrence]:
        """Every occurrence, in document order, on the original texts; more
        than `limit` raises TooManyOccurrences."""
        found: list[Occurrence] = []
        for block in self._blocks:
            matches = list(pattern.finditer(block.folded))
            if not matches:
                continue
            normalized = normalize_for_analysis(block.text) if block.shifted else None
            for match in matches:
                start, end = normalized.to_original(*match.span()) if normalized else match.span()
                found.append(Occurrence(block.block, start, end))
                if len(found) > limit:
                    raise TooManyOccurrences
        return found


def utf16_offsets(text: str, start: int, end: int) -> tuple[int, int]:
    """Code point offsets -> UTF-16 offsets (JavaScript indexing)."""
    head = len(text[:start].encode("utf-16-le")) // 2
    return head, head + len(text[start:end].encode("utf-16-le")) // 2

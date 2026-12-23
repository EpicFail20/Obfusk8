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

Cost (benchmarks/documents/manual_terms_cost.py, D-092 report): the index
(normalization and folding of the whole document) is built once per job, in
the analysis' child process (main.py), never on the worker; each search is
then one regular expression scan, about 0.1 s for 2.5 million characters
and 190 000 occurrences.

Nothing of the term is kept: the index holds the document's own text (it
goes with the job, D-015), a search returns positions only.
"""

from __future__ import annotations

import functools
import hashlib
import re
import unicodedata
from array import array
from collections.abc import Hashable, Iterable
from dataclasses import dataclass

from text_normalization import normalize_for_analysis

# Shortest term, counted in letters and digits after normalization: one
# letter would mask every "a" and "y" of a document.
MIN_TERM_ALNUM = 2
_ALNUM = r"[^\W_]"


@dataclass(frozen=True)
class Occurrences:
    """Every occurrence of a term, compact (a patient's name may come back thousands of times in a long
    file, and nothing is refused for it): the position of its block in the index, its start and end in
    the ORIGINAL block text. 12 bytes an occurrence (unsigned 32-bit: a block position or an offset
    never reaches 2**32 in a document the analysis accepted)."""

    positions: array[int]
    starts: array[int]
    ends: array[int]

    def __len__(self) -> int:
        return len(self.positions)

    def digest(self) -> bytes:
        """Same occurrences, same digest: the same selection twice is the same term."""
        return hashlib.sha256(self.positions.tobytes() + self.starts.tobytes() + self.ends.tobytes()).digest()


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

    def block(self, position: int) -> Hashable:
        return self._blocks[position].block

    def text(self, position: int) -> str:
        return self._blocks[position].text

    def find(self, pattern: re.Pattern[str]) -> Occurrences:
        """Every occurrence, in document order, on the original texts. No count is refused: the cost is
        one scan of a text the detection already accepted (measured in the D-092 report)."""
        found = Occurrences(array("I"), array("I"), array("I"))
        for position, block in enumerate(self._blocks):
            normalized = None
            for match in pattern.finditer(block.folded):
                if block.shifted and normalized is None:
                    normalized = normalize_for_analysis(block.text)
                start, end = normalized.to_original(*match.span()) if normalized else match.span()
                found.positions.append(position)
                found.starts.append(start)
                found.ends.append(end)
        return found


def utf16_offsets(text: str, start: int, end: int) -> tuple[int, int]:
    """Code point offsets -> UTF-16 offsets (JavaScript indexing)."""
    head = len(text[:start].encode("utf-16-le")) // 2
    return head, head + len(text[start:end].encode("utf-16-le")) // 2

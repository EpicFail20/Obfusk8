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
"""Search of a term the reviewer adds by hand (D-092, manual_terms.py): the
matching rules alone, without the document flow. Synthetic values only."""

import pytest

import manual_terms as mt


def _found(term: str, *texts: str) -> list[str]:
    """The text of every occurrence, in the ORIGINAL block, in order."""
    pattern = mt.compile_term(term)
    assert pattern is not None
    index = mt.TermIndex(list(enumerate(texts)))
    found = index.find(pattern)
    return [index.text(p)[s:e] for p, s, e in zip(found.positions, found.starts, found.ends, strict=True)]


@pytest.mark.parametrize(
    ("term", "text", "expected"),
    [
        ("Mercier", "AS Anaïs Mercier, poste 8542", ["Mercier"]),
        ("mercier", "MERCIER Anaïs et Mercier Paul", ["MERCIER", "Mercier"]),  # case
        ("Hélène", "Helene, HÉLÈNE et hélène", ["Helene", "HÉLÈNE", "hélène"]),  # accents
        ("Helene", "Dr Hélène Faure", ["Hélène"]),
        ("Anaïs Mercier", "AS Anaïs\u202fMercier", ["Anaïs\u202fMercier"]),  # narrow no-break space
        ("Anaïs Mercier", "AS Anaïs \u200bMercier", ["Anaïs \u200bMercier"]),  # zero-width space
        ("Anaïs Mercier", "AS Anai\u0308s Mercier", ["Anai\u0308s Mercier"]),  # decomposed accent
        ("Anaïs Mercier", "Anaïs   Mercier\net Anaïs\nMercier", ["Anaïs   Mercier", "Anaïs\nMercier"]),
        ("Mer\u200bcier", "Mercier", ["Mercier"]),  # an invisible character in the term
        ("Jean-Pierre", "Jean\u2010Pierre et jean-pierre", ["Jean\u2010Pierre", "jean-pierre"]),  # dashes
        ("l'Hôpital", "à l\u2019hôpital Nord", ["l\u2019hôpital"]),  # typographic apostrophe
    ],
)
def test_correspondance(term: str, text: str, expected: list[str]) -> None:
    assert _found(term, text) == expected


@pytest.mark.parametrize(
    ("term", "text", "expected"),
    [
        ("Ali", "qualité, Alix, Ali, alibi, Ali.", ["Ali", "Ali"]),  # whole words only
        ("Ali", "dossier_Ali-2026 (Ali) l'Ali «Ali»", ["Ali", "Ali", "Ali", "Ali"]),  # _ - ' punctuation: limits
        ("Ali", "Ali2 et 2Ali", []),  # a digit is part of the word
        ("2026", "dossier 2026-03 et 20261", ["2026"]),
        ("(Dupont)", "x(Dupont) et (Dupont)", ["(Dupont)", "(Dupont)"]),  # edges that are not letters
    ],
)
def test_mots_entiers(term: str, text: str, expected: list[str]) -> None:
    assert _found(term, text) == expected


def test_plusieurs_blocs_et_positions_d_origine() -> None:
    texts = ["Rien ici", "Mme Anaïs\u202fMercier", "", "mercier"]
    index = mt.TermIndex(list(enumerate(texts)))
    pattern = mt.compile_term("Mercier")
    assert pattern is not None
    found = index.find(pattern)
    assert [(index.block(p), s, e) for p, s, e in zip(found.positions, found.starts, found.ends, strict=True)] == [
        (1, 10, 17),
        (3, 0, 7),
    ]


@pytest.mark.parametrize("term", ["", "   ", "a", "-", "'", "\u200b\u200b", "é\u200b"])
def test_terme_trop_court_refuse(term: str) -> None:
    assert mt.compile_term(term) is None


def test_terme_tres_frequent_jamais_refuse_ni_tronque() -> None:
    """A patient's name hundreds of times in a long file: every occurrence, 12 compact bytes each."""
    index = mt.TermIndex([(i, "Patient Ali Kader, revu par le service. " * 50) for i in range(100)])
    pattern = mt.compile_term("Ali Kader")
    assert pattern is not None
    found = index.find(pattern)
    assert len(found) == 5000
    assert len(found.positions.tobytes() + found.starts.tobytes() + found.ends.tobytes()) <= 5000 * 3 * 8
    assert found.digest() == index.find(pattern).digest()


def test_pas_de_regex_du_client() -> None:
    """The term is literal text: regex syntax in it matches itself, nothing else."""
    assert mt.compile_term(".*") is None  # no letter or digit
    assert _found("a.c", "abc a.c") == ["a.c"]
    assert _found("[Ali]", "A l i [Ali]") == ["[Ali]"]


@pytest.mark.parametrize(
    ("text", "start", "end", "expected"),
    [("abc", 1, 2, (1, 2)), ("😀 Ali", 2, 5, (3, 6)), ("é😀Ali😀", 2, 5, (3, 6))],
)
def test_positions_utf16(text: str, start: int, end: int, expected: tuple[int, int]) -> None:
    assert mt.utf16_offsets(text, start, end) == expected

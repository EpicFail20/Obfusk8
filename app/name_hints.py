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
Name hints for text typed without capitals (EXT-46, D-064), text API only.

The French NER relies on capitals: "salut, tu peux relancer jean dupont"
hides the name from it (EXT-46: 305 names masked out of 552 on the dedicated
corpus). Two helpers, measured with benchmarks/quality/ext46_bench.py
(B+C+E: 515/552, main corpus 0.973 -> 0.989, no false positive more on it):

- recase(text): for the ANALYSIS COPY only, capitalizes a lower-case word
  that is a listed given name (and its lower-case neighbours, the surname)
  and the words right after a context cue ("je suis", "mme", "dis à",
  "merci", a list item...). Length-preserving, code point by code point:
  the analyzer's positions stay valid on the text it was given.
- cue_names(text): a listed given name right after a cue is a PERSON span by
  itself, with its surname on either side, whatever the NER says ("dis à
  nathan" is missed by the NER even capitalized).

The given names come from the INSEE "Fichier des prénoms" (name_hints_firstnames.txt,
derived and pinned by tools/firstnames/build_firstnames.py). Function words
(STOP) are never re-cased nor taken for a name.

Known limits (measured, see the phase report): a name with no cue and no
listed given name ("kowalski a appelé") is still left to the NER; a given
name that is also a common noun is masked after a cue ("merci rose" is a
name, "avec rose et menthe" a false positive the agent unticks).
"""

import bisect
import hashlib
import re
import unicodedata
from pathlib import Path

FIRST_NAMES_FILE = Path(__file__).resolve().parent / "name_hints_firstnames.txt"

# A word: letters, with inner hyphens or apostrophes ("jean-pierre", "d'arc").
_WORD = re.compile(r"[^\W\d_]+(?:[-'\u2019][^\W\d_]+)*")

# Function words and frequent chat words: never re-cased, never a name.
STOP = frozenset(
    [
        "le",
        "la",
        "les",
        "l",
        "un",
        "une",
        "des",
        "de",
        "du",
        "d",
        "à",
        "a",
        "au",
        "aux",
        "et",
        "ou",
        "où",
        "ni",
        "mais",
        "donc",
        "or",
        "car",
        "que",
        "qu",
        "qui",
        "quoi",
        "dont",
        "ce",
        "cet",
        "cette",
        "ces",
        "se",
        "sa",
        "son",
        "ses",
        "mon",
        "ma",
        "mes",
        "ton",
        "ta",
        "tes",
        "notre",
        "nos",
        "votre",
        "vos",
        "leur",
        "leurs",
        "je",
        "j",
        "tu",
        "il",
        "elle",
        "on",
        "nous",
        "vous",
        "ils",
        "elles",
        "me",
        "m",
        "te",
        "t",
        "lui",
        "y",
        "en",
        "ne",
        "n",
        "pas",
        "plus",
        "moins",
        "très",
        "trop",
        "bien",
        "mal",
        "tout",
        "tous",
        "toute",
        "toutes",
        "rien",
        "personne",
        "est",
        "sont",
        "suis",
        "es",
        "être",
        "été",
        "était",
        "avoir",
        "ai",
        "as",
        "avez",
        "ont",
        "avait",
        "fait",
        "faire",
        "va",
        "vais",
        "vas",
        "peut",
        "peux",
        "pouvez",
        "pour",
        "par",
        "avec",
        "sans",
        "sous",
        "sur",
        "dans",
        "chez",
        "vers",
        "entre",
        "contre",
        "depuis",
        "pendant",
        "avant",
        "après",
        "comme",
        "si",
        "quand",
        "oui",
        "non",
        "ok",
        "merci",
        "bonjour",
        "bonsoir",
        "salut",
        "coucher",
        "svp",
        "stp",
        "cordialement",
        "bises",
        "demain",
        "hier",
        "aujourd",
        "aujourd'hui",
        "matin",
        "soir",
        "midi",
        "nuit",
        "semaine",
        "mois",
        "an",
        "ans",
        "heure",
        "heures",
        "lundi",
        "mardi",
        "mercredi",
        "jeudi",
        "vendredi",
        "samedi",
        "dimanche",
        "janvier",
        "février",
        "mars",
        "avril",
        "mai",
        "juin",
        "juillet",
        "août",
        "septembre",
        "octobre",
        "novembre",
        "décembre",
        "mme",
        "mlle",
        "madame",
        "monsieur",
        "m",
        "mr",
        "dr",
        "docteur",
        "pr",
        "professeur",
        "patient",
        "patiente",
        "rdv",
        "appelé",
        "appelle",
        "rappeler",
        "relancer",
        "dis",
        "dire",
        "envoyer",
        "compte",
        "rendu",
    ]
)

# Surname particles: "da silva", "le goff", "van dijk".
PARTICLES = frozenset(["da", "de", "du", "des", "le", "la", "van", "von", "ben", "el", "di", "dos", "mac", "d"])

# Context cues. The cue ends where the candidate name begins (horizontal
# spaces consumed); a cue at the end of a line (signature) or a list item
# marker also counts.
_CUE_WORDS = (
    r"\bje suis|\bje m'appelle|\bm'appelle|\bmoi c'est|\bmme|\bmlle|\bmadame|\bmonsieur|\bm\.|\bmr\.?|\bdr\.?"
    r"|\bdocteur|\bpr\.?|\bpatiente?|\bdis à|\bdire à|\brelancer|\brappeler|\bmerci|\bavec|\bà|\bet"
)
_CUES = re.compile(
    rf"(?:{_CUE_WORDS}|cordialement,?\s*\n|^\s*[-\u2022*]\s*)[ \t]*",
    re.IGNORECASE | re.MULTILINE,
)
# Shortest word taken for a name or a surname ("li", "ba"; never "a" or "m").
MIN_NAME_LEN = 2
_HSPACE = re.compile(r"[ \t\u00a0\u202f]+")
_GLUED_AFTER = re.compile(r"[.@_][^\W_]")
_GLUED_BEFORE = re.compile(r"[^\W_][.@_]$")


def _fold(word: str) -> str:
    """Without accents: "helene" is typed for "hélène"."""
    return unicodedata.normalize("NFKD", word).encode("ascii", "ignore").decode()


def load_first_names(path: Path = FIRST_NAMES_FILE) -> frozenset[str]:
    names: set[str] = set()
    for line in path.read_text(encoding="utf-8").splitlines():
        if line and not line.startswith("#") and line not in STOP:
            names.add(line)
            names.add(_fold(line))
    return frozenset(names - STOP)


FIRST_NAMES = load_first_names()

# Enters the detection_config fingerprint (main.detection_versions, D-030):
# the rules' version and the exact list of given names.
VERSION = "1:" + hashlib.sha256(FIRST_NAMES_FILE.read_bytes()).hexdigest()[:16]

_Word = tuple[int, int, str]


def _words(text: str) -> list[_Word]:
    return [(m.start(), m.end(), m.group(0)) for m in _WORD.finditer(text)]


def _is_listed(word: str) -> bool:
    low = word.lower()
    return low not in STOP and all(p in FIRST_NAMES or _fold(p) in FIRST_NAMES for p in low.split("-"))


# An elided article or pronoun starts the word: "l'agence", "d'autres", "qu'il". Never a name
# to capitalize: "à L'Agence de Rennes" was read as an ORGANIZATION, which the medical theme
# excludes, and "Rennes" was left in clear (stack benchmark, 2026-12-18).
_ELIDED = re.compile(r"(?:l|d|j|m|n|s|t|c|qu|jusqu|lorsqu|puisqu)['\u2019]", re.IGNORECASE)


def _plain(word: str) -> bool:
    """A lower-case word that may be a name (not a function word, not elided)."""
    return word == word.lower() and len(word) >= MIN_NAME_LEN and word.lower() not in STOP and not _ELIDED.match(word)


def _capitalize(word: str) -> str:
    """Upper-cases the first letter of each hyphen part, only where it stays
    ONE code point ("ß" and "ŉ" upper-case to two code points: left as they are)."""
    out = []
    for part in re.split(r"([-'\u2019])", word):
        first = part[:1].upper()
        out.append(first + part[1:] if part and len(first) == 1 else part)
    result = "".join(out)
    return result if len(result) == len(word) else word


def recase(text: str) -> str:
    """The analysis copy of `text`, same length, with likely names capitalized."""
    words = _words(text)
    chosen: set[int] = set()
    for i, (_, _, word) in enumerate(words):
        if word == word.lower() and _is_listed(word):
            chosen.add(i)
            for j in (i - 1, i + 1):
                if 0 <= j < len(words) and _plain(words[j][2]):
                    left, right = sorted((i, j))
                    if _HSPACE.fullmatch(text[words[left][1] : words[right][0]]):
                        chosen.add(j)
    starts = [start for start, _, _ in words]
    for cue in _CUES.finditer(text):
        first = bisect.bisect_left(starts, cue.end())  # words after the cue, without a full scan
        following = range(first, min(first + 2, len(words)))
        previous_end = cue.end()
        for i in following:
            gap = text[previous_end : words[i][0]]
            if (gap and not _HSPACE.fullmatch(gap)) or not _plain(words[i][2]):
                break
            chosen.add(i)
            previous_end = words[i][1]
    chars = list(text)
    for i in chosen:
        start, end, word = words[i]
        chars[start:end] = list(_capitalize(word))
    result = "".join(chars)
    if len(result) != len(text):  # pragma: no cover - _capitalize keeps lengths
        raise AssertionError("recase changed the length")
    return result


def cue_names(text: str) -> list[tuple[int, int]]:
    """[start, end) of each listed given name right after a cue, extended to
    its surname: "dis à jean dupont", "mme garnier nathan", "merci chloé da silva"."""
    words = _words(text)
    at = {start: i for i, (start, _, _) in enumerate(words)}

    def adjacent(i: int, j: int) -> bool:
        return j < len(words) and _HSPACE.fullmatch(text[words[i][1] : words[j][0]]) is not None

    def glued(i: int) -> bool:
        """Part of an e-mail address or an identifier: "chloe.boyer@...", "camille_martin"."""
        start, end, _ = words[i]
        return bool(_GLUED_AFTER.match(text, end) or _GLUED_BEFORE.search(text[max(0, start - 2) : start]))

    def surname(j: int) -> int | None:
        """Index of the last word of a surname starting at word j, or None."""
        if j >= len(words) or (words[j][2].lower() in STOP and words[j][2].lower() not in PARTICLES):
            return None
        if words[j][2].lower() in PARTICLES:
            return j + 1 if adjacent(j, j + 1) and words[j + 1][2].lower() not in STOP else None
        return j if len(words[j][2]) >= MIN_NAME_LEN else None

    spans: list[tuple[int, int]] = []
    for cue in _CUES.finditer(text):
        i = at.get(cue.end())
        if i is None:
            continue
        if _is_listed(words[i][2]):  # given name [surname]
            last = i
            if adjacent(i, i + 1) and (k := surname(i + 1)) is not None:
                last = k
        else:  # surname given name
            k = surname(i)
            if k is None or not adjacent(k, k + 1) or not _is_listed(words[k + 1][2]):
                continue
            last = k + 1
        if not glued(i) and not glued(last):
            spans.append((words[i][0], words[last][1]))
    return spans

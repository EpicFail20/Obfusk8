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
(STOP) are never re-cased nor taken for a name; hospital function words
(ROLES: "infirmière", "interne", "cadre"...) are among them, and are cues for
cue_names ("l'infirmière claire": "claire" is a PERSON).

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
from typing import Any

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

# Hospital function words (decision of 2026-12-18, D-065). Typed next to a name
# ("l'infirmière claire", "merci kiné dupont"), they were capitalized with it
# and read as part of a PERSON, or as a PERSON alone ("je suis infirmière aux
# urgences", "- infirmière" in a list: dedicated corpus, 2026-12-18). They are
# never capitalized nor taken for a name, but they are cues: the listed given
# name right after one is a PERSON (cue_names only; recase does not capitalize
# the words after them, "le médecin traitant" and "kiné deux fois" stay as
# typed). The list: the care, medical, technical and administrative staff of a
# ward, masculine and feminine, singular and plural, with and without accents
# (typed both ways); "patient" and "docteur" were already function words.
# "as" is the usual abbreviation of aide-soignant·e (staff lists: "AS Anaïs
# Mercier, poste 8542"): the NER missed the name after it, in every Unicode
# variant of the quality corpus (EXT-90). As a cue it only adds a listed given
# name right after it ("tu as marie au téléphone" masks "marie": a false
# positive, never a lost name).
_ROLE_TEXT = (
    "infirmière infirmières infirmier infirmiers ide ibode iade puéricultrice puéricultrices puériculteur "
    "aide-soignante aide-soignantes aide-soignant aide-soignants aides-soignantes aides-soignants as "
    "auxiliaire auxiliaires ash brancardier brancardiers brancardière brancardières "
    "docteur docteure docteurs docteures médecin médecins interne internes externe externes "
    "chirurgien chirurgiens chirurgienne chirurgiennes anesthésiste anesthésistes urgentiste urgentistes "
    "radiologue radiologues pédiatre pédiatres psychiatre psychiatres psychologue psychologues "
    "sage-femme sages-femmes maïeuticien maïeuticiens kiné kinés kinésithérapeute kinésithérapeutes "
    "ergothérapeute ergothérapeutes orthophoniste orthophonistes diététicien diététicienne diététiciens "
    "diététiciennes manip manips manipulateur manipulateurs manipulatrice manipulatrices "
    "pharmacien pharmaciens pharmacienne pharmaciennes préparateur préparatrice préparateurs préparatrices "
    "praticien praticienne praticiens praticiennes cadre cadres chef cheffe chefs secrétaire secrétaires "
    "assistante assistantes assistant assistants stagiaire stagiaires étudiant étudiante étudiants étudiantes "
    "patient patiente patients patientes soignant soignante soignants soignantes ambulancier ambulancière "
    "ambulanciers ambulancières"
)

# Surname particles: "da silva", "le goff", "van dijk".
PARTICLES = frozenset(["da", "de", "du", "des", "le", "la", "van", "von", "ben", "el", "di", "dos", "mac", "d"])

_ROLE_FORMS = _ROLE_TEXT.split()
_ROLE_UNACCENTED = [unicodedata.normalize("NFKD", w).encode("ascii", "ignore").decode() for w in _ROLE_FORMS]
ROLES = frozenset(_ROLE_FORMS + _ROLE_UNACCENTED)
STOP = STOP | ROLES
# A role word, alone or elided ("l'interne"), not inside a longer word ("internes" is
# listed apart, "soignante" alone is not "aide-soignante"). Longest first.
_ROLE_ALTERNATIVES = "|".join(sorted(map(re.escape, ROLES), key=len, reverse=True))
_ROLE_CUES = re.compile(rf"(?<![\w'\u2019-])(?:[ld]['\u2019])?(?:{_ROLE_ALTERNATIVES})(?![\w-])[ \t]*", re.IGNORECASE)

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
# the rules' version and the exact list of given names. Rules 2: hospital
# function words (ROLES, D-065).
VERSION = "2:" + hashlib.sha256(FIRST_NAMES_FILE.read_bytes()).hexdigest()[:16]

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
    cue_ends = sorted({m.end() for m in _CUES.finditer(text)} | {m.end() for m in _ROLE_CUES.finditer(text)})
    for cue_end in cue_ends:
        i = at.get(cue_end)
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


def _role_as_typed(word: str) -> bool:
    """A role word typed in lower case, elided or not ("infirmière", "l'interne"). A capitalized
    one is left alone: it may be a surname ("Mme Cadre")."""
    if word != word.lower():
        return False
    elided = _ELIDED.match(word)
    return (word[elided.end() :] if elided else word) in ROLES


def trim_roles(text: str, entities: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """PERSON spans of the NER without the role words typed in lower case at their edges
    (decision of 2026-12-18, D-065): "le kiné Hugo" was read as the PERSON "kiné Hugo" by the
    real analyzer, though "kiné" was not capitalized. A span made only of such words is
    dropped: "infirmière" is not a name. The name itself stays detected; other types are kept
    as they are. `text` is the text the positions refer to, as typed (not the recased copy)."""
    out: list[dict[str, Any]] = []
    for entity in entities:
        if entity.get("entity_type") != "PERSON":
            out.append(entity)
            continue
        start, end = entity["start"], entity["end"]
        words = [(start + s, start + e, w) for s, e, w in _words(text[start:end])]
        kept = [i for i, (_, _, w) in enumerate(words) if not _role_as_typed(w)]
        if not words or (kept and kept[0] == 0 and kept[-1] == len(words) - 1):
            out.append(entity)
        elif kept:
            out.append({**entity, "start": words[kept[0]][0], "end": words[kept[-1]][1]})
    return out

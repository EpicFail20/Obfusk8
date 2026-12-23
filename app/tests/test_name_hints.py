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
EXT-46 (D-064): names typed in lower case, text API only. Two helpers of
name_hints.py, both length-preserving on the analysis copy:
- recase(): a listed given name and its neighbours, and the words after a
  context cue, are capitalized for the analysis only;
- cue_names(): a listed given name right after a cue is a PERSON span by
  itself (with its surname), whatever the NER does.

Presidio is replaced by a fake `main._analyze_text` that finds capitalized
"Prénom Nom" pairs only, like the NER on lower-case text: what it misses on
the text received is what EXT-46 lost. Expected positions are computed by
hand from the strings, never from the code under test.
"""

import logging
import re
import time
import unicodedata

import pytest
from fastapi import FastAPI

import main
import name_hints
import text_api
from tests.test_text_api import EXT_ORIGIN, _audit_file_handlers, _post

ANALYZE = "/api/v1/text/analyze"
PSEUDO = "/api/v1/text/pseudonymize"


@pytest.fixture
def audit_dir(tmp_path):
    """Same as test_text_api's: the audit handlers opened by the API are closed after the test."""
    yield tmp_path
    logger = logging.getLogger(text_api.AUDIT_LOGGER_NAME)
    for h in _audit_file_handlers():
        h.close()
        logger.removeHandler(h)


def _capitalized_pairs(seen: list[str] | None = None):
    """Fake NER: "Xxx Yyy" (two capitalized words) is a PERSON, nothing else."""

    def fake_analyze(text: str, theme: dict | None = None, **kwargs: object) -> list[dict]:
        if seen is not None:
            seen.append(text)
        return [
            {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85}
            for m in re.finditer(r"\b[A-ZÀ-Ý][a-zà-ÿ]+ [A-ZÀ-Ý][a-zà-ÿ]+\b", text)
        ]

    return fake_analyze


# --- recase: length-preserving, only where a name is likely -----------------


@pytest.mark.parametrize(
    "text",
    [
        "straße und ßtraße mit jean dupont",  # "ß".upper() is "SS": never applied
        "ŉ et ﬁne : marie martin",  # one code point that upper-cases to two
        unicodedata.normalize("NFD", "je suis hélène lefèvre"),
        "salut 😀 tu peux relancer jean dupont 🏥 ?",
        "dis à jean\u00a0dupont que c'est ok",
        "ǆ, ǈ : patient ǆemal",  # title-case digraphs
        "",
    ],
)
def test_recase_conserve_la_longueur(text):
    out = name_hints.recase(text)
    assert len(out) == len(text)
    # Only the case of single code points changes: positions stay valid.
    assert all(a == b or a == b.upper() or a == b.title() for a, b in zip(out, text, strict=True))


def test_recase_prenom_liste_et_nom_voisin():
    assert name_hints.recase("salut, tu peux relancer jean dupont pour demain ?") == (
        "salut, tu peux relancer Jean Dupont pour demain ?"
    )
    assert name_hints.recase("dis à lefèvre lucas que c'est ok") == "dis à Lefèvre Lucas que c'est ok"


def test_recase_sans_accents_et_compose():
    assert name_hints.recase("helene martin a appelé") == "Helene Martin a appelé"
    assert name_hints.recase("merci jean-pierre roux") == "merci Jean-Pierre Roux"


def test_recase_ne_touche_pas_au_texte_ordinaire():
    text = "la tension est normale, pas de fièvre ; ordonnance de paracétamol pour une angine"
    assert name_hints.recase(text) == text


def test_recase_indice_de_contexte():
    # "kowalski" is not a listed given name: the cue "mme" carries it.
    assert name_hints.recase("mme kowalski a rappelé") == "mme Kowalski a rappelé"


# --- cue_names: a listed given name right after a cue ------------------------


def _spans(text: str) -> list[str]:
    return [text[s:e] for s, e in name_hints.cue_names(text)]


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("bonjour je suis françois, j'ai 42 ans", ["françois"]),
        ("dis à lefèvre lucas que c'est ok", ["lefèvre lucas"]),
        ("mme garnier nathan a rappelé", ["garnier nathan"]),
        ("merci chloé da silva pour ton aide", ["chloé da silva"]),
        ("bonjour je suis le goff olivier, j'ai 42 ans", ["le goff olivier"]),
        ("équipe de nuit :\n- jérôme\n- inès", ["jérôme", "inès"]),
        ("réunion avec élodie et margaux à 14h", ["élodie", "margaux"]),
        ("merci pour le retour.\ncordialement,\nNATHAN", ["NATHAN"]),
        ("dis à jean\u00a0dupont que c'est ok", ["jean\u00a0dupont"]),
        ("merci marie-claire dubois-lefort", ["marie-claire dubois-lefort"]),
        ("poste 3772 ; AS Anaïs Mercier – poste 8542", ["Anaïs Mercier"]),  # aide-soignant·e, EXT-90
        ("l'as anaïs mercier est de garde", ["anaïs mercier"]),
    ],
)
def test_cue_names_trouve_le_nom(text, expected):
    assert _spans(text) == expected


@pytest.mark.parametrize(
    "text",
    [
        "je suis fatigué, j'ai mal dormi",
        "merci beaucoup pour ton aide",
        "dis à tout le monde que la réunion est annulée",
        "mme la directrice a validé le planning",
        "rendez-vous à la mairie lundi",
        "la pierre de la façade est fissurée",  # no cue before "pierre"
        "écris-moi à chloe.boyer@example.org",  # part of an e-mail address
        "le compte camille_martin est bloqué",
    ],
)
def test_cue_names_rien_hors_nom(text):
    assert _spans(text) == []


def test_liste_de_prenoms_chargee():
    assert {"jean", "marie", "helene", "hélène", "françois", "francois"} <= name_hints.FIRST_NAMES
    # Function words and cue words are never treated as given names.
    assert not {"le", "la", "mai", "merci", "avec"} & name_hints.FIRST_NAMES


def test_fichier_de_prenoms_trie_unique_et_sans_donnee_en_plus():
    lines = [x for x in name_hints.FIRST_NAMES_FILE.read_text(encoding="utf-8").splitlines() if not x.startswith("#")]
    assert lines == sorted(set(lines))
    assert 5000 < len(lines) < 6000
    assert all(re.fullmatch(r"[^\W\d_]+(?:['-][^\W\d_]+)*", x) and x == x.lower() for x in lines)


# --- through main: the analysis copy and the positions -----------------------


def test_analyse_normalisee_positions_sur_le_texte_recu(monkeypatch):
    seen: list[str] = []
    monkeypatch.setattr(main, "_analyze_text", _capitalized_pairs(seen))
    # NFD accents, an emoji and a zero-width space before the name: positions
    # are on the text RECEIVED (code points).
    text = "😀 " + unicodedata.normalize("NFD", "salut, tu peux relancer hélène lefèvre ?") + "\u200b"
    entities = main._analyze_normalized(text, name_hints_on=True)
    found = sorted({text[e["start"] : e["end"]] for e in entities})
    assert found == [unicodedata.normalize("NFD", "hélène lefèvre")]
    assert "Hélène Lefèvre" in seen[0]


def test_analyse_normalisee_inchangee_sans_indices(monkeypatch):
    """Without name hints (name_hints_on=False, no flow uses it since D-091),
    the analyzer receives exactly what it received before EXT-46, and
    lower-case names stay missed."""
    seen: list[str] = []
    monkeypatch.setattr(main, "_analyze_text", _capitalized_pairs(seen))
    text = "salut, tu peux relancer jean dupont ?"
    assert main._analyze_normalized(text, name_hints_on=False) == []
    assert seen == [text]
    assert main._detect_text_blocks([(0, text)], name_hints_on=False) == []


def test_flux_documents_avec_indices_par_defaut(monkeypatch):
    """D-091: the document flow has the name hints too (the default of both
    functions), like the text API since EXT-46."""
    seen: list[str] = []
    monkeypatch.setattr(main, "_analyze_text", _capitalized_pairs(seen))
    text = "salut, tu peux relancer jean dupont ?"
    assert [text[e["start"] : e["end"]] for e in main._analyze_normalized(text)] == ["jean dupont"]
    assert main._detect_text_blocks([(0, text)]) != []


def test_theme_qui_exclut_person_ou_liste_autorisee(monkeypatch):
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kw: [])
    text = "bonjour je suis françois"
    assert main._analyze_normalized(text, name_hints_on=True) != []
    assert main._analyze_normalized(text, {"excluded_entity_types": ["PERSON"]}, name_hints_on=True) == []
    assert main._analyze_normalized(text, {"allow_list": ["françois"]}, name_hints_on=True) == []


def test_api_texte_masque_les_noms_en_minuscules(audit_dir, monkeypatch):
    """EXT-46 non-regression, through main's own text API wiring: the lower-case
    names are replaced, the UTF-16 positions are exact after an emoji."""
    monkeypatch.setattr(main, "_analyze_text", _capitalized_pairs())
    monkeypatch.setattr(main, "AUDIT_DIR", audit_dir)
    app = FastAPI()
    settings = text_api.TextApiSettings(enabled=True, allowed_origins=frozenset({EXT_ORIGIN}))
    app.include_router(main._build_text_api_router(settings))
    text = "🏥 bonjour je suis francois, dis à jean dupont que c'est ok"
    status, _, body, _ = _post(app, PSEUDO, {"text": text})
    assert status == 200, body
    assert "francois" not in body["text"] and "jean dupont" not in body["text"]
    status, _, body, _ = _post(app, ANALYZE, {"text": text})
    assert status == 200, body
    utf16 = text.encode("utf-16-le")
    values = {utf16[2 * e["start_utf16"] : 2 * e["end_utf16"]].decode("utf-16-le") for e in body["entities"]}
    assert {"francois", "jean dupont"} <= values


def test_version_de_detection_change(monkeypatch):
    """The detection_config fingerprint carries the name hints (D-030): the
    extension sees that detection changed."""
    versions = main.detection_versions()
    assert versions["name_hints"] == name_hints.VERSION
    assert main.DETECTION_PIPELINE_VERSION == 2


def test_recase_lineaire_jusqu_a_max_text_chars():
    """A cue-dense text of MAX_TEXT_CHARS (20,000) must cost about ten times a
    text of 2,000, not a hundred: the first version looked up the words after
    each cue with a full scan (341 ms at 20,000 characters, measured)."""
    unit = "merci jean dupont et avec marie à lyon, dis à pierre que mme garnier nathan a rappelé. "

    def cost(size: int) -> float:
        text = (unit * (size // len(unit) + 1))[:size]
        best = float("inf")
        for _ in range(3):
            t0 = time.perf_counter()
            name_hints.recase(text)
            name_hints.cue_names(text)
            best = min(best, time.perf_counter() - t0)
        return best

    assert cost(20000) / cost(2000) < 25


def test_recase_ne_met_pas_en_capitale_un_mot_elide():
    """Regression found by the stack benchmark (medical theme, 2026-12-18): the cue "à" made
    "à l'agence de Rennes" into "à L'Agence de Rennes", read as an ORGANIZATION that the medical
    theme excludes: "Rennes", a LOCATION before EXT-46, was then left in clear. A word with an
    elided article or pronoun ("l'", "d'", "qu'"...) is never a name to capitalize."""
    text = "louis passera à l'agence de rennes jeudi, avec d'autres collègues"
    out = name_hints.recase(text)
    assert "l'agence" in out and "d'autres" in out
    assert out.startswith("Louis")


def test_analyse_avec_theme_qui_exclut_organization(monkeypatch):
    """Same regression through main: a fake NER that reads "L'Agence de Rennes" as an
    ORGANIZATION, and "Rennes" as a LOCATION otherwise."""

    def fake(text: str, theme: dict | None = None, **kwargs: object) -> list[dict]:
        if "L'Agence de Rennes" in text:
            i = text.index("L'Agence de Rennes")
            return [{"entity_type": "ORGANIZATION", "start": i, "end": i + 18, "score": 0.85}]
        i = text.index("Rennes")
        return [{"entity_type": "LOCATION", "start": i, "end": i + 6, "score": 0.85}]

    monkeypatch.setattr(main, "_analyze_text", fake)
    text = "Louis Gauthier passera à l'agence de Rennes jeudi."
    entities = main._analyze_normalized(text, main.THEMES["medical"], name_hints_on=True)
    assert [text[e["start"] : e["end"]] for e in entities if e["entity_type"] == "LOCATION"] == ["Rennes"]


# --- hospital function words (decision of 2026-12-18, D-065) -----------------
# A role word ("infirmière", "interne", "cadre"...) is never capitalized nor taken
# for a name, but it stays a cue: the listed given name after it is a PERSON.
# Found by the dedicated corpus: "je suis infirmière aux urgences" and "- infirmière"
# were capitalized and read as PERSON by the NER, and "merci infirmière claire"
# gave the span "infirmière claire".

ROLE_WORDS = [
    "infirmière",
    "infirmier",
    "infirmiere",
    "aide-soignante",
    "aide-soignant",
    "docteur",
    "interne",
    "patient",
    "patiente",
    "cadre",
    "sage-femme",
    "kiné",
    "kine",
    "médecin",
    "medecin",
    "chirurgien",
    "chirurgienne",
    "secrétaire",
    "brancardier",
    "anesthésiste",
    "puéricultrice",
    "pharmacienne",
    "externe",
    "manip",
    "ide",
]


@pytest.mark.parametrize("role", ROLE_WORDS)
@pytest.mark.parametrize(
    "template",
    [
        "je suis {role} aux urgences",
        "équipe de nuit :\n- {role}\n- claire",
        "merci {role} claire pour la relève",
        "avec {role} dupont ce matin",
    ],
)
def test_mot_de_fonction_jamais_en_capitale(role: str, template: str) -> None:
    text = template.format(role=role)
    out = name_hints.recase(text)
    i = text.index(role)
    assert out[i : i + len(role)] == role, out


@pytest.mark.parametrize("role", ROLE_WORDS)
def test_mot_de_fonction_jamais_dans_une_personne(role: str) -> None:
    for text in (f"merci {role} claire", f"dis à {role} claire martin", f"mme {role} nathan", f"- {role}"):
        assert all(role not in span for span in _spans(text)), (text, _spans(text))


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("l'infirmière claire a appelé", ["claire"]),
        ("merci infirmière claire pour la relève", ["claire"]),
        ("l'interne lucas martin est de garde", ["lucas martin"]),
        ("la cadre nathalie a validé le planning", ["nathalie"]),
        ("le kiné hugo a appelé", ["hugo"]),  # "hugo passera": "passera" is taken for a surname (rule E)
        ("la secretaire ines a rappelé", ["ines"]),
        ("la sage-femme chloé da silva est arrivée", ["chloé da silva"]),
    ],
)
def test_mot_de_fonction_reste_un_indice(text: str, expected: list[str]) -> None:
    assert _spans(text) == expected


def test_mot_de_fonction_phrases_du_test_manuel() -> None:
    """The manual test sentences: the role stays lower case, the name is capitalized."""
    assert name_hints.recase("l'infirmière a vu marie dupont") == "l'infirmière a Vu Marie Dupont"
    out = name_hints.recase("dis à l'interne que claire attend")
    assert "l'interne" in out and "Claire" in out


def test_mots_de_fonction_hors_de_la_liste_de_prenoms() -> None:
    assert not name_hints.ROLES & name_hints.FIRST_NAMES
    assert {"infirmière", "infirmiere", "interne", "cadre", "kiné", "kine"} <= name_hints.ROLES


def test_mot_de_fonction_ne_change_pas_le_texte_ordinaire() -> None:
    for text in (
        "le médecin traitant a renouvelé l'ordonnance",
        "kiné deux fois par semaine",
        "les infirmières de bloc demandent des gants",
        "l'interne de garde a vu le patient en chambre 12",
    ):
        assert name_hints.recase(text) == text
        assert _spans(text) == []


def _fixed_ner(found: list[tuple[str, str]]):  # type: ignore[no-untyped-def]
    """Fake NER that returns the given (value, type) pairs where they occur in the analyzed text."""

    def fake(text: str, theme: dict | None = None, **kwargs: object) -> list[dict]:  # type: ignore[type-arg]
        out = []
        for value, entity_type in found:
            i = text.find(value)
            if i >= 0:
                out.append({"entity_type": entity_type, "start": i, "end": i + len(value), "score": 0.85})
        return out

    return fake


@pytest.mark.parametrize(
    ("text", "ner", "expected"),
    [
        # Observed with the real analyzer (2026-12-18): "le kiné Hugo" read as PERSON "kiné Hugo".
        ("le kiné hugo a appelé", [("kiné Hugo", "PERSON")], [("hugo", "PERSON")]),
        ("l'infirmière Marie Dupont", [("l'infirmière Marie Dupont", "PERSON")], [("Marie Dupont", "PERSON")]),
        ("vu avec dupont interne", [("Dupont interne", "PERSON")], [("dupont", "PERSON")]),
        ("je suis infirmière aux urgences", [("infirmière", "PERSON")], []),
        ("- infirmière\n- aide-soignant", [("infirmière", "PERSON"), ("aide-soignant", "PERSON")], []),
        # A capitalized role word as typed may be a surname ("Mme Cadre"): kept.
        ("Mme Cadre a rappelé", [("Cadre", "PERSON")], [("Cadre", "PERSON")]),
        # Other types are not trimmed.
        ("hôpital interne de Lyon", [("interne de Lyon", "LOCATION")], [("interne de Lyon", "LOCATION")]),
    ],
)
def test_mot_de_fonction_rogne_d_une_personne_du_ner(monkeypatch, text, ner, expected) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(main, "_analyze_text", _fixed_ner(ner))
    entities = main._analyze_normalized(text, name_hints_on=True)
    assert sorted({(text[e["start"] : e["end"]], e["entity_type"]) for e in entities}) == sorted(expected)


def test_mot_de_fonction_non_rogne_sans_indices(monkeypatch) -> None:  # type: ignore[no-untyped-def]
    """No trimming without name hints (D-065 point 3); since D-091 the document
    flow has them, like the text API."""
    monkeypatch.setattr(main, "_analyze_text", _fixed_ner([("kiné Hugo", "PERSON")]))
    text = "le kiné Hugo a appelé"
    assert [text[e["start"] : e["end"]] for e in main._analyze_normalized(text, name_hints_on=False)] == ["kiné Hugo"]
    assert [text[e["start"] : e["end"]] for e in main._analyze_normalized(text)] == ["Hugo"]

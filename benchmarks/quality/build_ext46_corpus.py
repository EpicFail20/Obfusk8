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
Dedicated corpus of EXT-46 (phase « EXT-46 et nouveau travail », decision of
2026-12-18): person names typed without their usual capitals, chat style, as
the text API receives them. A new file: the main and supplementary corpora
stay unchanged for comparability.

Built IN MEMORY, deterministic (fixed seed), synthetic only. Three kinds of
prompts:
- "nom" prompts: one or two annotated PERSON values (the whole name, given
  name and surname together, a compound name as one value), in a form
  (variant field) and a phrasing (template field);
- "piege" prompts: NO sensitive value. Each carries the trap words (given
  names that are also common nouns, months, medical words, "mairie" which
  contains "marie"...) as `traps` spans: any detection overlapping one is a
  measured false positive;
- "ville" prompts: a lower-case city, annotated LOCATION (wanted, reported
  apart: detecting it as PERSON still masks it).

Offsets are Python string indices (code points), like the other corpora.
"""

import random
import unicodedata
from typing import Any

SEED = 46
PER_CELL = 3  # prompts per (form, template) pair

FIRST = [
    "camille",
    "lucas",
    "léa",
    "hugo",
    "chloé",
    "louis",
    "manon",
    "gabriel",
    "inès",
    "arthur",
    "zoé",
    "jules",
    "élodie",
    "théo",
    "margaux",
    "nathan",
    "anaïs",
    "raphaël",
    "françois",
    "hélène",
    "sébastien",
    "jérôme",
    "céline",
    "noémie",
    "pierre",
    "rose",
    "marie",
    "claire",
    "olivier",
    "victor",
]
FIRST_COMPOUND = [
    "jean-pierre",
    "marie-claire",
    "anne-sophie",
    "jean-baptiste",
    "marie-hélène",
    "pierre-yves",
]
LAST = [
    "martin",
    "bernard",
    "dubois",
    "durand",
    "leroy",
    "moreau",
    "lefèvre",
    "garcia",
    "bertrand",
    "roux",
    "fournier",
    "morel",
    "girard",
    "mercier",
    "guérin",
    "boyer",
    "garnier",
    "chevalier",
    "gauthier",
    "rousseau",
    "lemaire",
    "faure",
    "perrin",
    "barbier",
    "brunet",
    "da silva",
    "le goff",
    "nguyen",
    "benali",
    "kowalski",
]
LAST_COMPOUND = ["dubois-lefort", "martin-leclerc", "roux-combaluzier"]


def _ascii(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()


def _title(s: str) -> str:
    return "-".join(
        " ".join(w.capitalize() for w in part.split(" ")) for part in s.split("-")
    )


# form: (name builder, usable with given-name-only templates)
def _forms(rng: random.Random) -> dict[str, Any]:
    f = lambda: rng.choice(FIRST)
    la = lambda: rng.choice(LAST)
    return {
        "prenom_nom_minuscules": lambda: f"{f()} {la()}",
        "nom_prenom_minuscules": lambda: f"{la()} {f()}",
        "sans_accents": lambda: _ascii(f"{f()} {la()}"),
        "majuscules": lambda: f"{f()} {la()}".upper(),
        "compose": lambda: (
            f"{rng.choice(FIRST_COMPOUND)} {rng.choice([*LAST, *LAST_COMPOUND])}"
        ),
        "casse_mixte": lambda: rng.choice(
            [f"{_title(f())} {la()}", f"{f()} {_title(la())}"]
        ),
        "prenom_seul": lambda: rng.choice([*FIRST, *FIRST_COMPOUND]),
        "prenom_seul_majuscules": lambda: rng.choice(FIRST).upper(),
    }


GIVEN_ONLY = {"prenom_seul", "prenom_seul_majuscules"}

# template: (text with {n} and optionally {m}, accepts a given name alone)
TEMPLATES: dict[str, tuple[str, bool]] = {
    "je_suis": ("bonjour je suis {n}, j'ai 42 ans et je voudrais un rdv", True),
    "je_m_appelle": ("je m'appelle {n} et je travaille aux urgences", True),
    "patient": ("patient {n}, 67 ans, douleurs thoraciques depuis hier", False),
    "mme": ("mme {n} a rappelé pour son traitement", False),
    "m_point": ("m. {n} sort demain matin", False),
    "dr": ("le dr {n} est d'astreinte ce week-end", False),
    "relancer": ("salut, tu peux relancer {n} pour le rdv de demain ?", True),
    "dis_a": ("dis à {n} que c'est ok pour jeudi", True),
    "a_appele": ("{n} a appelé ce matin, il faut le rappeler", True),
    "signature": ("merci pour le retour.\ncordialement,\n{n}", True),
    "liste": ("équipe de nuit :\n- {n}\n- {m}", True),
    "avec": ("réunion avec {n} et {m} à 14h en salle 3", True),
    "merci": ("merci {n} pour ton aide hier soir", True),
    "envoyer": ("peux-tu envoyer le compte rendu à {n} ?", True),
}

# Held-out phrasings (template field prefixed "libre_"): written WITHOUT the
# cue list of the leads, to measure how a lead generalizes beyond the
# phrasings it was designed on.
FREE_TEMPLATES: dict[str, tuple[str, bool]] = {
    "libre_on_a_vu": ("on a vu {n} hier en consultation, rien de grave", True),
    "libre_absent": ("{n} sera absent toute la semaine prochaine", True),
    "libre_dossier": (
        "le dossier de {n} est incomplet, il manque la carte vitale",
        True,
    ),
    "libre_chez": ("visite à domicile chez {n} jeudi après-midi", True),
    "libre_pour": ("ordonnance pour {n} à renouveler", True),
    "libre_part": ("message de la part de {n} : il rappellera", True),
    "libre_parenthese": (
        "le remplaçant (j'ai oublié, {n} je crois) arrive lundi",
        True,
    ),
    "libre_virgule": ("question pour toi, {n}, tu as le planning ?", True),
}

# Trap prompts: (text, trap words). A trap word is matched as a whole word.
TRAPS: list[tuple[str, list[str]]] = [
    ("la pierre de la façade est fissurée, il faut prévenir le syndic", ["pierre"]),
    (
        "j'ai acheté une rose et un bouquet de violettes pour la fête",
        ["rose", "violettes"],
    ),
    ("ajoute un filet d'huile d'olive et une pincée de sel", ["olive"]),
    ("je rentre en france la semaine prochaine", ["france"]),
    ("rendez-vous à la mairie lundi pour le dossier", ["mairie"]),
    ("le rapport est prévu pour mai, au plus tard fin juin", ["mai", "juin"]),
    (
        "en août le service tourne à effectif réduit, reprise en septembre",
        ["août", "septembre"],
    ),
    (
        "la tension est normale, pas de fièvre, saturation correcte",
        ["tension", "fièvre", "saturation"],
    ),
    (
        "ordonnance de paracétamol et d'amoxicilline pour une angine",
        ["paracétamol", "amoxicilline", "angine"],
    ),
    (
        "bilan : diabète équilibré, scanner prévu, kiné deux fois par semaine",
        ["diabète", "scanner", "kiné"],
    ),
    ("la salle est claire et le débit reste constant", ["claire", "constant"]),
    ("une victoire nette, le public était aux anges", ["victoire", "anges"]),
    ("il porte une chemise blanche et un bracelet en jade", ["blanche", "jade"]),
    ("la marine nationale recrute des infirmiers", ["marine"]),
    ("le vin de margaux était excellent avec le fromage", ["margaux"]),
    (
        "une capucine et une pâquerette poussent dans le jardin",
        ["capucine", "pâquerette"],
    ),
    (
        "le patient est sorti des urgences hier, suivi en ambulatoire",
        ["urgences", "ambulatoire"],
    ),
    (
        "prévoir une prise de sang à jeun et un électrocardiogramme",
        ["sang", "électrocardiogramme"],
    ),
    ("la grève de mardi a perturbé les consultations", ["mardi", "grève"]),
    ("l'interne de garde a vu le patient en chambre 12", ["interne", "chambre"]),
    ("merci pour ton aide, on se voit demain à la cafétéria", ["cafétéria"]),
    ("le colis est arrivé, il était dans l'ambre du soir", ["ambre"]),
    ("je préfère le thé vert au café le matin", ["thé", "café"]),
    ("la pharmacie de garde ferme à 20h", ["pharmacie"]),
    ("les infirmières de bloc demandent des gants taille 7", ["infirmières", "bloc"]),
    ("BONJOUR, LE SERVICE EST FERMÉ LE DIMANCHE", ["BONJOUR", "SERVICE", "DIMANCHE"]),
    (
        "URGENT : RAPPELER LE LABORATOIRE AVANT MIDI",
        ["URGENT", "RAPPELER", "LABORATOIRE", "MIDI"],
    ),
    ("salut, ça va ? on se cale un café jeudi", ["salut", "café", "jeudi"]),
    ("le médecin traitant a renouvelé l'ordonnance", ["médecin", "ordonnance"]),
    ("dis-moi si tu as besoin d'aide pour le planning", ["planning"]),
    # Context cues of the names templates followed by ordinary words: a lead
    # that strengthens the word after a cue must be measured on these too.
    ("bonjour je suis fatigué, j'ai mal dormi cette nuit", ["fatigué", "mal"]),
    ("je suis infirmière aux urgences depuis trois ans", ["infirmière", "urgences"]),
    ("je m'appelle comment déjà ? je ne sais plus", ["comment", "déjà"]),
    (
        "patient stable, constantes normales, sortie prévue",
        ["stable", "constantes", "normales", "sortie"],
    ),
    ("mme la directrice a validé le planning", ["directrice", "planning"]),
    ("le dr de garde passe vers midi", ["garde", "midi"]),
    ("salut, tu peux relancer le labo pour les résultats ?", ["labo", "résultats"]),
    ("dis à tout le monde que la réunion est annulée", ["tout", "monde", "réunion"]),
    ("le standard a appelé ce matin, il faut le rappeler", ["standard"]),
    ("merci pour le retour.\ncordialement,\nle secrétariat", ["secrétariat"]),
    (
        "équipe de nuit :\n- infirmière\n- aide-soignant",
        ["infirmière", "aide-soignant"],
    ),
    ("réunion avec la direction et les cadres à 14h", ["direction", "cadres"]),
    ("merci beaucoup pour ton aide hier soir", ["beaucoup", "aide"]),
    ("peux-tu envoyer le compte rendu à tous ?", ["tous", "compte", "rendu"]),
    ("m. le maire sort demain matin", ["maire"]),
    ("dis à pierre que la pierre de la façade est tombée", ["la pierre"]),
    # Line-start homographs: a lead that takes the start of a line as a cue
    # must be measured on these.
    ("rose pâle pour la chambre du fond, d'après le devis", ["rose", "pâle"]),
    ("pierre et sable livrés lundi pour le chantier", ["pierre", "sable"]),
    ("claire et précise, la consigne a été affichée", ["claire", "précise"]),
    ("marine nationale : journée portes ouvertes samedi", ["marine"]),
    ("france 2 diffuse le reportage ce soir", ["france"]),
    ("victoire 3 à 1 pour l'équipe du service", ["victoire"]),
    ("blanche ou grise, la blouse ? peu importe", ["blanche", "grise"]),
    ("jade, ambre et nacre : le catalogue des bijoux", ["jade", "ambre", "nacre"]),
    ("constant depuis hier, le débit ne bouge plus", ["constant"]),
    ("olive ou tournesol pour la cuisine ?", ["olive", "tournesol"]),
    ("- pierre de taille\n- sable fin", ["pierre", "taille", "sable"]),
    ("avec rose et menthe, le sirop est meilleur", ["rose", "menthe"]),
]

CITIES = [
    "lyon",
    "bordeaux",
    "nantes",
    "rennes",
    "lille",
    "toulouse",
    "marseille",
    "strasbourg",
    "grenoble",
    "dijon",
]
CITY_TEMPLATES = [
    "je passe par {c} demain matin",
    "le congrès a lieu à {c} en mars",
    "il habite à {c} depuis deux ans",
]


def _place(template: str, values: dict[str, str]) -> tuple[str, list[dict[str, Any]]]:
    """Fills {n}/{m}/{c} left to right; offsets of each value by construction."""
    text, entities, rest = "", [], template
    while "{" in rest:
        i = rest.index("{")
        key = rest[i + 1]
        text += rest[:i]
        value = values[key]
        entities.append({"start": len(text), "end": len(text) + len(value), "key": key})
        text += value
        rest = rest[i + 3 :]
    return text + rest, entities


def _word_spans(text: str, word: str) -> list[dict[str, int]]:
    out, start = [], 0
    while (i := text.find(word, start)) >= 0:
        before = text[i - 1] if i else " "
        after = text[i + len(word)] if i + len(word) < len(text) else " "
        if not before.isalnum() and not after.isalnum():
            out.append({"start": i, "end": i + len(word)})
        start = i + 1
    return out


def build() -> list[dict[str, Any]]:
    """{id, kind, variant, template, text, entities: [{start, end, type}], traps: [{start, end, word}]}."""
    rng = random.Random(SEED)
    forms = _forms(rng)
    docs: list[dict[str, Any]] = []

    def add(
        kind: str, variant: str, template: str, text: str, entities: list, traps: list
    ) -> None:
        docs.append(
            {
                "id": f"e46-{len(docs) + 1:04d}",
                "kind": kind,
                "variant": variant,
                "template": template,
                "text": text,
                "entities": entities,
                "traps": traps,
            }
        )

    for form_name, form in forms.items():
        for tpl_name, (tpl, given_ok) in {**TEMPLATES, **FREE_TEMPLATES}.items():
            if form_name in GIVEN_ONLY and not given_ok:
                continue
            for _ in range(PER_CELL):
                text, spans = _place(tpl, {"n": form(), "m": form()})
                add(
                    "nom",
                    form_name,
                    tpl_name,
                    text,
                    [
                        {"start": s["start"], "end": s["end"], "type": "PERSON"}
                        for s in spans
                    ],
                    [],
                )
    for text, words in TRAPS:
        traps = [{**span, "word": w} for w in words for span in _word_spans(text, w)]
        assert len(traps) >= len(words), (text, words)
        add("piege", "piege", "piege", text, [], traps)
    for city in CITIES:
        text, spans = _place(rng.choice(CITY_TEMPLATES), {"c": city})
        add(
            "ville",
            "ville_minuscules",
            "ville",
            text,
            [{"start": s["start"], "end": s["end"], "type": "LOCATION"} for s in spans],
            [],
        )
    return docs


if __name__ == "__main__":
    from collections import Counter

    corpus = build()
    print(len(corpus), "prompts:", dict(Counter(d["variant"] for d in corpus)))
    print(
        "noms annotés :", sum(len(d["entities"]) for d in corpus if d["kind"] == "nom")
    )
    print("mots pièges :", sum(len(d["traps"]) for d in corpus))

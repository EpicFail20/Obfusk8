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
Known limits lifted before the pilot (D-091), checked on the FINAL file.

The analyzer is replaced by the PATTERN recognizers of the very request the
application builds (ad_hoc_recognizers of the payload, compiled with the
`regex` module and Presidio's flags): what is tested is the wiring of each
flow and the redaction of the result, not the NER. Synthetic values only;
real-format secrets rebuilt at run time (fake_secrets.py).
"""

import csv
import io
import json
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import docx
import pymupdf
import pytest
import regex  # type: ignore[import-untyped]  # no stubs; same module as Presidio
from fastapi import Request

import main
import text_api
from tests import fake_secrets as fs
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "alice@exemple.invalid"
PRESIDIO_FLAGS = regex.DOTALL | regex.MULTILINE | regex.IGNORECASE
SECRET_NAMES = {
    r["name"]
    for r in json.loads((main.THEMES_DIR / "extension" / "secrets.json").read_text(encoding="utf-8"))[
        "ad_hoc_recognizers"
    ]
}
# Four kinds of secret an exported configuration, a ticket or a procedure may carry.
SECRETS = {
    "mot de passe": ("Accès au serveur de sauvegarde, mot de passe : ", "Fictif-Sauv3garde!2026"),
    "clé d'API": ("Clé d'API du service de messagerie : ", fs.GOOGLE_API_KEY),
    "jeton": ("Jeton d'accès (en-tête Authorization) : Bearer ", fs.JWT_EXTENSION),
    "chaîne de connexion": (
        "Chaîne de connexion : ",
        fs.credentials_uri("postgresql", "app_dossier", "Fictif-Pg-2026", "db.chu.invalid"),
    ),
}


class _Response:
    def __init__(self, payload: list[dict[str, Any]]) -> None:
        self._payload = payload

    def raise_for_status(self) -> None:
        return None

    def json(self) -> list[dict[str, Any]]:
        return self._payload


@pytest.fixture
def payloads(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    """Every request sent to the analyzer; each answered by its own pattern recognizers."""
    sent: list[dict[str, Any]] = []

    def post(url: str, json: dict[str, Any], timeout: float) -> _Response:
        sent.append(json)
        found = [
            {"entity_type": r["supported_entity"], "start": m.start(), "end": m.end(), "score": p["score"]}
            for r in json.get("ad_hoc_recognizers", [])
            for p in r.get("patterns", [])
            for m in regex.finditer(p["regex"], json["text"], PRESIDIO_FLAGS)
        ]
        return _Response(found)

    monkeypatch.setattr("main.requests.post", post)
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield sent
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _req() -> Request:
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _cycle(raw: bytes, name: str) -> Path:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_req(), raw, name, "", job_id=job_id, render=False)
    response = main._finalize_document_sync(_req(), job_id, "", "[]", "", "json")
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.*")
    return Path(path)


def _final_text(path: Path) -> str:
    if path.suffix == ".pdf":
        doc: Any = pymupdf.open(path)  # type: ignore[no-untyped-call]
        return "\n".join(page.get_text() for page in doc)
    if path.suffix == ".docx":
        document: Any = docx.Document(str(path))
        cells = [cell.text for table in document.tables for row in table.rows for cell in row.cells]
        return "\n".join([p.text for p in document.paragraphs] + cells)
    return path.read_text(encoding="utf-8")


def _pdf(lines: list[str]) -> bytes:
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((40, 60 + 24 * i), line, fontsize=7)
    raw: bytes = doc.tobytes()
    doc.close()
    return raw


def _table() -> list[tuple[str, str]]:
    """(short label, value): a table row as an export or a ticket holds it."""
    return [(kind.capitalize(), value) for kind, (_, value) in SECRETS.items()]


def _docx(lines: list[str]) -> bytes:
    document: Any = docx.Document()
    for line in lines:
        document.add_paragraph(line)
    table = document.add_table(rows=len(SECRETS), cols=2)
    for row, (label, value) in zip(table.rows, _table(), strict=True):
        row.cells[0].text, row.cells[1].text = label, value
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _csv(lines: list[str]) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerow(["Libellé", "Valeur"])
    writer.writerows(["Note", line] for line in lines)
    writer.writerows(_table())
    return out.getvalue().encode("utf-8")


# --- point 1, EXT-42: the secret recognizers in every flow ------------------------------------


def test_flux_documents_envoie_les_reconnaisseurs_de_secrets_une_seule_fois(payloads: list[dict[str, Any]]) -> None:
    main._analyze_text("texte sans secret", theme=main.THEMES.get("medical"))
    names = [r["name"] for r in payloads[-1]["ad_hoc_recognizers"]]
    assert set(names) >= SECRET_NAMES
    assert len(names) == len(set(names)), "a recognizer sent twice returns each of its matches twice"


def test_api_texte_requete_inchangee_aucun_doublon(payloads: list[dict[str, Any]]) -> None:
    """The text API already sent them (theme + extension recognizers): same set, each once."""
    extension = text_api.load_extension_recognizers(main.THEMES_DIR / "extension", main.THEMES)
    theme = {**main.THEMES["it"], "ad_hoc_recognizers": [*main.THEMES["it"]["ad_hoc_recognizers"], *extension]}
    main._analyze_text("texte sans secret", theme=theme)
    names = [r["name"] for r in payloads[-1]["ad_hoc_recognizers"]]
    assert len(names) == len(set(names))
    assert set(names) == {r["name"] for r in [*main.COMMON_RECOGNIZERS, *theme["ad_hoc_recognizers"]]}


@pytest.mark.parametrize("build,name", [(_pdf, "f.pdf"), (_docx, "f.docx"), (_csv, "f.csv")])
def test_secrets_absents_du_fichier_final(payloads: list[dict[str, Any]], build: Any, name: str) -> None:
    lines = [label + value for label, value in SECRETS.values()]
    final = _final_text(_cycle(build(lines), name))
    # A secret masked in part only counts as not covered: its characters must all be gone (D-091).
    for kind, (_, value) in SECRETS.items():
        secret = value.split("@")[0] if kind == "chaîne de connexion" else value
        assert secret not in final, kind
        assert not any(len(piece) >= 6 and piece in final for piece in regex.split(r"[:/.@]", secret)), kind


# --- point 2: name hints in the document flow ------------------------------------------------

LOWER_NAME = "jean dupont"  # typed in lower case after a cue: only the name hints find it


@pytest.mark.parametrize("build,name", [(_pdf, "f.pdf"), (_docx, "f.docx"), (_csv, "f.csv")])
def test_nom_en_minuscules_absent_du_fichier_final(payloads: list[dict[str, Any]], build: Any, name: str) -> None:
    line = f"Note du service : dis à {LOWER_NAME} de rappeler le secrétariat"
    final = _final_text(_cycle(build([line]), name))
    assert LOWER_NAME not in final.lower()


# The three PERSON values still exposed on the document bench at the close of D-091: the same
# name after the abbreviation "AS" (aide-soignant·e), typed with a narrow no-break space, a
# zero-width space or decomposed accents. Normalization already gives the analyzer the same
# text as the base variant, which was missed too: the NER does not see the name and "AS" was
# not a role cue (EXT-90).
AS_VARIANTS = {
    "base": "AS Anaïs Mercier",
    "espaces_insecables": "AS Anaïs\u202fMercier",
    "largeur_nulle": "AS Anaïs \u200bMercier",
    "nfd": "AS Anai\u0308s Mercier",
}


DEJAVU = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"


def _pdf_embedded(lines: list[str]) -> bytes:
    """Like a real document, the font is embedded and has every glyph (the base-14 Helvetica of
    _pdf cannot encode U+202F, U+200B or a combining accent: PyMuPDF writes a dot instead, and
    the document then holds another text)."""
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    page.insert_font(fontname="dejavu", fontfile=DEJAVU)
    for i, line in enumerate(lines):
        page.insert_text((40, 60 + 24 * i), line, fontname="dejavu", fontsize=7)
    raw: bytes = doc.tobytes()
    doc.close()
    return raw


@pytest.mark.parametrize("variant", sorted(AS_VARIANTS))
@pytest.mark.parametrize("build,name", [(_pdf_embedded, "f.pdf"), (_docx, "f.docx"), (_csv, "f.csv")])
def test_nom_apres_as_absent_du_fichier_final(
    payloads: list[dict[str, Any]], build: Any, name: str, variant: str
) -> None:
    line = f"Équipe de jour : Médecin Paul Blanc – poste 3772 ; {AS_VARIANTS[variant]} – poste 8542"
    final = _final_text(_cycle(build([line]), name))
    assert "Mercier" not in final, variant


# --- point 3, EXT-41: a value cut by a line break inside a PDF text block --------------------

PHONE = "06 39 98 12 34"  # fiction range (Arcep 2019-0954)
PHONE_RE = regex.compile(r"0\d(?: \d\d){4}")


@pytest.fixture
def phone_analyzer(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """A pattern like Presidio's phone recognizer: it does not cross a line break."""
    seen: list[str] = []

    def analyze(text: str, theme: Any = None, **kwargs: Any) -> list[dict[str, Any]]:
        seen.append(text)
        return [
            {"entity_type": "PHONE_NUMBER", "start": m.start(), "end": m.end(), "score": 0.75}
            for m in PHONE_RE.finditer(text)
        ]

    monkeypatch.setattr(main, "_analyze_text", analyze)
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    yield seen
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _wrapped_pdf() -> bytes:
    """A paragraph whose phone number wraps, and a two-cell table row: the
    left cell, too narrow, wraps its phone number; the right cell is a
    neighbour that holds no value."""
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    page.insert_textbox((50, 50, 262, 120), f"Rappeler le secrétariat du service au {PHONE} avant midi.", fontsize=11)
    left, right = (50, 200, 112, 260), (112, 200, 300, 260)
    for cell in (left, right):
        page.draw_rect(cell, color=(0, 0, 0), width=0.5)
    page.insert_textbox((53, 203, 109, 257), PHONE, fontsize=11)
    page.insert_textbox((115, 203, 297, 257), "Cardiologie, deuxième étage", fontsize=11)
    raw: bytes = doc.tobytes()
    doc.close()
    return raw


def test_numero_coupe_par_un_retour_a_la_ligne_masque_dans_le_fichier_final(phone_analyzer: list[str]) -> None:
    raw = _wrapped_pdf()
    source: Any = pymupdf.open(stream=raw, filetype="pdf")  # type: ignore[no-untyped-call]
    assert PHONE not in source[0].get_text(), "the test needs a phone number really cut by line breaks"
    final = _final_text(_cycle(raw, "f.pdf"))
    digits = "".join(ch for ch in final if ch.isdigit())
    assert "0639" not in digits and "1234" not in digits, "a piece of a phone number left in the final file"
    assert "Cardiologie" in final and "deuxième étage" in final, "the neighbouring cell must stay"
    assert "Rappeler le secrétariat" in final


def test_analyse_seule_jointe_positions_identiques(phone_analyzer: list[str]) -> None:
    """The analyzer gets the joined copy, of the same length as the page text."""
    raw = _wrapped_pdf()
    _cycle(raw, "f.pdf")
    page_text = pymupdf.open(stream=raw, filetype="pdf")[0].get_text()  # type: ignore[no-untyped-call]
    joined = [text for text in phone_analyzer if len(text) == len(page_text)]
    assert joined and PHONE in joined[0] and "\n" in joined[0], "line breaks between blocks are kept"


# --- point 4, EXT-40: a single recognized header in a CSV or a DOCX table --------------------


@pytest.fixture
def no_ner(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """The NER finds nothing: only the table structure can mask."""
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kwargs: [])
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    yield
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


ROWS = [["nom", "note"], ["Camille Martin", "suivi"], ["Jean Durand", "contrôle"]]
KEY_VALUE = [["Nom", "Dupont"], ["Ville", "Lyon"], ["Motif", "consultation"]]


def _rows_csv(rows: list[list[str]]) -> bytes:
    out = io.StringIO()
    csv.writer(out, delimiter=";").writerows(rows)
    return out.getvalue().encode("utf-8")


def _rows_docx(rows: list[list[str]]) -> bytes:
    document: Any = docx.Document()
    table = document.add_table(rows=len(rows), cols=2)
    for row, values in zip(table.rows, rows, strict=True):
        row.cells[0].text, row.cells[1].text = values
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


@pytest.mark.parametrize("build,name", [(_rows_csv, "f.csv"), (_rows_docx, "f.docx")])
def test_une_seule_colonne_reconnue_masquee(no_ner: None, build: Any, name: str) -> None:
    final = _final_text(_cycle(build(ROWS), name))
    assert "Camille Martin" not in final and "Jean Durand" not in final
    assert "suivi" in final and "contrôle" in final


@pytest.mark.parametrize("build,name", [(_rows_csv, "f.csv"), (_rows_docx, "f.docx")])
def test_libelle_valeur_rien_de_perdu(no_ner: None, build: Any, name: str) -> None:
    final = _final_text(_cycle(build(KEY_VALUE), name))
    assert "Dupont" not in final and "Lyon" not in final
    assert "consultation" in final


# --- point 5, EXT-85: faint text, TIFF and JPEG 2000 metadata --------------------------------

CANARY = "QZCANARIQZ"  # a word no recognizer knows: only the hidden-content rules can remove it


def _page_with(color: tuple[float, float, float], under: tuple[float, float, float] | None = None) -> bytes:
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    page.insert_text((50, 60), "Compte rendu fictif de consultation, sans valeur.", fontsize=11)
    if under is not None:
        page.draw_rect((45, 90, 300, 120), color=under, fill=under)
    page.insert_text((50, 110), f"Annotation {CANARY}", fontsize=11, color=color)
    raw: bytes = doc.tobytes()
    doc.close()
    return raw


@pytest.mark.parametrize(
    "color,under",
    [
        ((1, 1, 1), None),  # white on white
        ((0.95, 0.95, 0.95), None),  # very light grey on white: almost invisible
        ((0.2, 0.4, 0.6), (0.2, 0.4, 0.6)),  # the colour of the shape under it
    ],
)
def test_texte_invisible_ou_presque_absent_du_fichier_final(
    no_ner: None, color: tuple[float, float, float], under: tuple[float, float, float] | None
) -> None:
    final = _final_text(_cycle(_page_with(color, under), "f.pdf"))
    assert CANARY not in final, "the page must be rebuilt from what it shows"


@pytest.mark.parametrize(
    "color,under",
    [((0, 0, 0), None), ((1, 1, 1), (0, 0, 0)), ((0.8, 0.8, 0.8), None)],  # black; white on black; readable light grey
)
def test_texte_visible_garde_sa_couche_de_texte(
    no_ner: None, color: tuple[float, float, float], under: tuple[float, float, float] | None
) -> None:
    final = _final_text(_cycle(_page_with(color, under), "f.pdf"))
    assert CANARY in final and "Compte rendu fictif" in final


def _tiff_docx() -> bytes:
    from PIL import Image

    first, second = Image.new("RGB", (40, 20), (200, 30, 30)), Image.new("RGB", (40, 20), (30, 30, 200))
    tiff = io.BytesIO()
    first.save(tiff, format="TIFF", save_all=True, append_images=[second], tiffinfo={270: CANARY, 305: CANARY})
    document: Any = docx.Document()
    document.add_paragraph("Compte rendu fictif")
    document.add_picture(io.BytesIO(tiff.getvalue()))
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def test_tiff_sans_metadonnees_et_seulement_la_page_affichee(no_ner: None) -> None:
    from PIL import Image

    final: Any = docx.Document(str(_cycle(_tiff_docx(), "f.docx")))
    (blob,) = [part.blob for part in main._collect_docx_image_parts(final)]
    assert CANARY.encode() not in blob
    with Image.open(io.BytesIO(blob)) as image:
        assert getattr(image, "n_frames", 1) == 1
        assert image.convert("RGB").getpixel((5, 5)) == (200, 30, 30), "the displayed page, pixels unchanged"


def _jp2_with_xml() -> bytes:
    from PIL import Image

    buffer = io.BytesIO()
    Image.new("RGB", (32, 32), (90, 120, 150)).save(buffer, format="JPEG2000")
    jp2 = buffer.getvalue()
    xml = f"<x>{CANARY}</x>".encode()
    box = (8 + len(xml)).to_bytes(4, "big") + b"xml " + xml
    signature_and_ftyp = 12 + int.from_bytes(jp2[12:16], "big")
    return jp2[:signature_and_ftyp] + box + jp2[signature_and_ftyp:]


def test_jpeg2000_d_un_pdf_sans_boite_de_metadonnees(no_ner: None) -> None:
    from PIL import Image

    jp2 = _jp2_with_xml()
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    page.insert_text((50, 60), "Compte rendu fictif de consultation, sans valeur.", fontsize=11)
    page.insert_image((50, 100, 150, 200), stream=jp2)
    raw: bytes = doc.tobytes()
    xrefs = [x[0] for x in page.get_images()]
    filters = [doc.xref_get_key(x, "Filter")[1] for x in xrefs]
    doc.close()
    assert filters == ["/JPXDecode"], f"the test needs a JPX image kept as such, got {filters}"
    final: Any = pymupdf.open(_cycle(raw, "f.pdf"))  # type: ignore[no-untyped-call]
    (xref,) = [x[0] for x in final[0].get_images()]
    stream = final.xref_stream_raw(xref)
    assert CANARY.encode() not in stream
    with Image.open(io.BytesIO(stream)) as image:
        assert image.size == (32, 32)


def test_jpeg2000_brut_commentaire_retire() -> None:
    import hidden_content

    comment = b"\xff\x64" + (4 + len(CANARY)).to_bytes(2, "big") + b"\x00\x01" + CANARY.encode()
    siz = b"\xff\x51\x00\x04\x00\x00"
    codestream = b"\xff\x4f" + siz + comment + b"\xff\x90\x00\x0aTILEDATA"
    assert hidden_content.strip_j2k(codestream) == b"\xff\x4f" + siz + b"\xff\x90\x00\x0aTILEDATA"

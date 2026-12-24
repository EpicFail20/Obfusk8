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
PDF pages read as images (EXT-74) and the cost ceiling of a PDF (EXT-75),
decision D-069. Every case is checked on the FINAL file: no extractable text
under a zone, the pixels under each zone black, and the name no longer read
by an OCR of the result. Synthetic documents only, built here.

The analyzer is replaced by a regular expression on the fictitious name: the
subject is the reading and the redaction of the pages, not the detection.
"""

import io
import json
import re
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import pdf_pages
import pymupdf
import pytesseract
import pytest
from fastapi import HTTPException, Request
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import main
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

NAME = "Camille Martin"
ALICE = "alice@exemple.invalid"
FONT = ImageFont.load_default(size=28)
# Text-page sentence without the name, long enough to be exploitable text.
FILLER = "Compte rendu fictif de consultation, sans valeur, pour les tests."


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    analyzed: list[str] = []

    def fake(text: str, theme: Any = None, **kwargs: Any) -> list[dict[str, Any]]:
        analyzed.append(text)
        return [
            {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85}
            for m in re.finditer(NAME, text)
        ]

    monkeypatch.setattr(main, "_analyze_text", fake)
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield analyzed
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


# --- synthetic documents ------------------------------------------------------


def _text_image(lines: list[str], size: tuple[int, int] = (1240, 1754), mode: str = "L") -> Image.Image:
    """A page of text as a scanner sees it (150 dpi A4 by default)."""
    image = Image.new(mode, size, 255 if mode == "L" else (255, 255, 255))
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        draw.text((80, 80 + 52 * i), line, font=FONT, fill=0 if mode == "L" else (20, 20, 20))
    return image


def _jpeg(image: Image.Image, quality: int = 70) -> bytes:
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=quality)
    return buffer.getvalue()


def _scan_lines(page: int) -> list[str]:
    return [f"Page {page}, ligne {i + 1} : dossier fictif." for i in range(6)] + [
        f"Patient : {NAME}, compte rendu fictif."
    ]


def _scanned_pdf(pages: int = 2) -> bytes:
    doc: Any = pymupdf.open()
    for number in range(pages):
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=_jpeg(_text_image(_scan_lines(number + 1))))
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _photo_pdf() -> bytes:
    """A photo of a document saved as a PDF: color, a dark table around the
    sheet, sensor noise and a slight blur, the page size the photo's.
    (Salt-and-pepper noise on 1 % of the pixels makes the OCR read "Marti a":
    the case the reviewer's warning is for, not one to test the burning on.)"""
    photo = Image.new("RGB", (1600, 1200), (90, 80, 70))
    sheet = _text_image(_scan_lines(1), size=(1300, 1000), mode="RGB")
    photo.paste(sheet, (150, 100))
    noise = Image.effect_noise((1600, 1200), 12).convert("RGB")
    photo = Image.blend(photo, noise, 0.08).filter(ImageFilter.GaussianBlur(0.8))
    doc: Any = pymupdf.open()
    page = doc.new_page(width=800, height=600)
    page.insert_image(page.rect, stream=_jpeg(photo, quality=80))
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _searchable_pdf(shift: float = 0.0) -> bytes:
    """A "searchable" scan: the image fills the page, an invisible text layer
    (render mode 3, what a scanner's OCR writes) lies over it, moved down by
    `shift` points (a misaligned layer)."""
    lines = _scan_lines(1)
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=_jpeg(_text_image(lines)))
    scale = 595 / 1240
    for i, line in enumerate(lines):
        page.insert_text((80 * scale, (80 + 52 * i + 24) * scale + shift), line, fontsize=28 * scale, render_mode=3)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _stamp() -> bytes:
    image = Image.new("RGB", (400, 120), (255, 255, 255))
    draw = ImageDraw.Draw(image)
    draw.rectangle((0, 0, 399, 119), outline=(0, 0, 160), width=6)
    draw.text((20, 40), f"Etiquette {NAME}", font=FONT, fill=(0, 0, 160))
    return _jpeg(image, quality=90)


STAMP_RECT = (300.0, 600.0, 500.0, 660.0)


def _mixed_pdf() -> bytes:
    """A text page carrying a small inserted image (a patient label)."""
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 80), f"Patient : {NAME}.", fontsize=11)
    for i in range(8):
        page.insert_text((50, 110 + 18 * i), FILLER, fontsize=11)
    page.insert_image(pymupdf.Rect(*STAMP_RECT), stream=_stamp())
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _text_then_scan_pdf() -> bytes:
    """Page 1: text with the name; page 2: a scan with the same name."""
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_text((50, 80), f"Patient : {NAME}.", fontsize=11)
    for i in range(8):
        page.insert_text((50, 110 + 18 * i), FILLER, fontsize=11)
    scan = doc.new_page(width=595, height=842)
    scan.insert_image(scan.rect, stream=_jpeg(_text_image(_scan_lines(2))))
    data: bytes = doc.tobytes()
    doc.close()
    return data


# --- flow helpers ---------------------------------------------------------------


def _req() -> Request:
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _detect(raw: bytes) -> tuple[str, dict[str, Any]]:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_req(), raw, "f.pdf", "", job_id=job_id, render=False)
    return job_id, main.PENDING_JOBS[job_id]


def _finalize(job_id: str, manual_zones: list[dict[str, Any]] | None = None) -> bytes:
    response = main._finalize_document_sync(_req(), job_id, "", json.dumps(manual_zones or []), "", "json")
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.pdf")
    return Path(path).read_bytes()


def _darkest_share(page: Any, rect: list[float]) -> float:
    """Share of the pixels inside `rect` (page units) that are near black,
    in a rendering of the final page at 2x; the rectangle is shrunk by one
    pixel, its edge is antialiased."""
    zoom = 2.0
    pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom), colorspace=pymupdf.csGRAY)
    x0, y0 = int(rect[0] * zoom) + 1, int(rect[1] * zoom) + 1
    x1, y1 = int(rect[2] * zoom) - 1, int(rect[3] * zoom) - 1
    values = [pix.pixel(x, y)[0] for x in range(x0, x1) for y in range(y0, y1)]
    assert values
    return sum(1 for value in values if value <= 40) / len(values)


def _ocr_text(page: Any) -> str:
    pix = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), colorspace=pymupdf.csGRAY)
    image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
    return str(pytesseract.image_to_string(image, lang="fra", config="--psm 6"))


def _check_image_page(final: Any, index: int, zones: list[list[float]]) -> None:
    page = final[index]
    assert page.get_text() == "", "an image page keeps no text layer"
    assert len(page.get_images()) == 1, "the rebuilt page holds its rendering only"
    for rect in zones:
        assert _darkest_share(page, rect) > 0.98, rect
    read = _ocr_text(page)
    assert "Camille" not in read and "Martin" not in read, read


def _zones(job: dict[str, Any], page: int) -> list[list[float]]:
    return [d["page_rect"] for d in job["detections"] if d["page"] == page]


# --- EXT-74: page classification --------------------------------------------


def test_classification_des_pages() -> None:
    raw_scan = _scanned_pdf(1)
    raw_mixed = _mixed_pdf()
    raw_searchable = _searchable_pdf()
    scan = pdf_pages.scan_page(pymupdf.open(stream=raw_scan, filetype="pdf")[0])
    mixed = pdf_pages.scan_page(pymupdf.open(stream=raw_mixed, filetype="pdf")[0])
    searchable = pdf_pages.scan_page(pymupdf.open(stream=raw_searchable, filetype="pdf")[0])
    assert (scan.image_page, scan.images, scan.text_chars) == (True, 1, 0)
    assert (mixed.image_page, mixed.images) == (False, 1)
    assert mixed.text_chars > 500
    # Its invisible layer is text, but the image fills the page.
    assert searchable.image_page and searchable.text_chars > 100


@pytest.mark.parametrize(("chars", "image_page"), [(19, True), (20, False)])
def test_seuil_de_texte_exploitable(chars: int, image_page: bool) -> None:
    doc: Any = pymupdf.open()
    page = doc.new_page()
    # Punctuation and white space are no exploitable text.
    page.insert_text((50, 80), " - ".join("x" * chars) + " ... ///", fontsize=10)
    assert pdf_pages.scan_page(page).image_page is image_page


def test_page_vide_lue_comme_une_image() -> None:
    doc: Any = pymupdf.open()
    assert pdf_pages.scan_page(doc.new_page()).image_page


def test_liste_de_pages() -> None:
    assert pdf_pages.page_list([]) == ""
    assert pdf_pages.page_list([2]) == "3"
    assert pdf_pages.page_list([1, 2, 3, 4, 6]) == "2\u20135, 7"
    assert pdf_pages.page_list([5, 0, 1]) == "1\u20132, 6"


def test_boite_en_pixels_arrondie_vers_l_exterieur_et_bornee() -> None:
    assert pdf_pages.pixel_box([10.2, 10.8, 20.1, 20.9], 2.0, 100, 100) == (20, 21, 41, 42)
    assert pdf_pages.pixel_box([-5, -5, 10, 10], 1.0, 8, 8) == (0, 0, 8, 8)
    assert pdf_pages.pixel_box([50, 50, 60, 60], 1.0, 40, 40) is None


def test_zoom_borne_par_le_plafond_de_pixels() -> None:
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    assert pdf_pages.ocr_zoom(page, 40_000_000) == pytest.approx(300 / 72)
    zoom = pdf_pages.ocr_zoom(page, 1_000_000)
    assert 595 * 842 * zoom * zoom == pytest.approx(1_000_000)


# --- EXT-74: the five cases on the final file --------------------------------


def test_pdf_numerise_lu_par_ocr_et_reconstruit_en_image(_setup: list[str]) -> None:
    """Reproduces EXT-74: before the fix, 0 zone and the name readable."""
    job_id, job = _detect(_scanned_pdf(2))
    assert job["image_pages"] == [0, 1]
    assert job["review"]["scanned_pages"] == [0, 1]
    assert job["review"]["unanalyzed_image_pages"] == []
    assert any(NAME in text for text in _setup), "the OCR text reached the analyzer"
    zones = {page: _zones(job, page) for page in (0, 1)}
    assert all(zones.values()), zones
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    for page in (0, 1):
        _check_image_page(final, page, zones[page])
    assert final[0].rect == pymupdf.Rect(0, 0, 595, 842)


def test_photo_enregistree_en_pdf() -> None:
    job_id, job = _detect(_photo_pdf())
    assert job["image_pages"] == [0]
    zones = _zones(job, 0)
    assert zones
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    _check_image_page(final, 0, zones)


@pytest.mark.parametrize("shift", [0.0, 40.0])
def test_pdf_avec_recherche_lu_par_ses_pixels(shift: float) -> None:
    """The scanner's invisible layer is never trusted: aligned or not (moved
    down by 40 points here), the page is read by our OCR, and the name is
    burnt where it is SEEN; the invisible layer is gone."""
    raw = _searchable_pdf(shift)
    original: Any = pymupdf.open(stream=raw, filetype="pdf")
    assert NAME in original[0].get_text()
    job_id, job = _detect(raw)
    assert job["image_pages"] == [0]
    zones = _zones(job, 0)
    assert zones
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    _check_image_page(final, 0, zones)


def test_pdf_avec_recherche_le_chemin_texte_noircit_aussi_les_pixels_alignes() -> None:
    """Measure behind D-069 point 1 (searchable PDFs): through the text path,
    PyMuPDF's redaction does blacken the image pixels under a zone of an
    ALIGNED layer. The page goes through the image path anyway: a
    misaligned layer (case above) would put the zone beside the name."""
    doc: Any = pymupdf.open(stream=_searchable_pdf(), filetype="pdf")
    page = doc[0]
    hits = page.search_for(NAME)
    assert hits
    for rect in hits:
        page.add_redact_annot(rect, fill=(0, 0, 0))
    page.apply_redactions()
    assert all(_darkest_share(page, [r.x0, r.y0, r.x1, r.y1]) > 0.98 for r in hits)


def test_pdf_mixte_images_signalees_texte_caviarde_zone_manuelle_sur_l_image() -> None:
    job_id, job = _detect(_mixed_pdf())
    assert job["image_pages"] == []
    # Passe finale, lot 3 (D-080): the label is now READ (it was only signalled): nothing left unanalyzed;
    # its values become zones and the page is rebuilt as an image at finalization.
    assert job["review"]["unanalyzed_image_pages"] == []
    assert job["review"]["scanned_pages"] == []
    zoom = main.PREVIEW_ZOOM
    stamp = {"page": 0, "rect": [value * zoom for value in STAMP_RECT]}
    final: Any = pymupdf.open(stream=_finalize(job_id, [stamp]), filetype="pdf")
    page = final[0]
    assert NAME not in page.get_text()
    for rect in _zones(job, 0):
        assert _darkest_share(page, rect) > 0.98
    # The manual zone blackens the label's pixels (text path, default
    # image redaction of PyMuPDF).
    assert _darkest_share(page, list(STAMP_RECT)) > 0.98
    assert "Martin" not in _ocr_text(page)


def test_ocr_en_echec_sur_une_page_document_refuse_en_la_nommant(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = {"n": 0}
    real = pytesseract.image_to_data

    def flaky(*args: Any, **kwargs: Any) -> Any:
        calls["n"] += 1
        # Each clean page is read twice since D-071 (plain, then thresholded):
        # the third call is page 2's first reading (it was the second call).
        if calls["n"] == 3:
            raise pytesseract.TesseractError(1, "erreur simulee")
        return real(*args, **kwargs)

    monkeypatch.setattr(pytesseract, "image_to_data", flaky)
    with pytest.raises(HTTPException) as caught:
        _detect(_scanned_pdf(3))
    assert caught.value.status_code == 400
    assert caught.value.detail == main.STRINGS["pdf_page_ocr_failed"].format(
        page=2, reason=main.STRINGS["ocr_analysis_failed"]
    )
    assert not main.PENDING_JOBS, "no job kept, the pending place released"
    with main._PENDING_JOBS_LOCK:
        assert not main._PENDING_RESERVATIONS.get(ALICE)


def test_ocr_expire_sur_une_page_document_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    def timeout(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("Tesseract process timeout")

    monkeypatch.setattr(pytesseract, "image_to_data", timeout)
    with pytest.raises(HTTPException) as caught:
        _detect(_scanned_pdf(1))
    assert "1" in str(caught.value.detail)
    assert not main.PENDING_JOBS


def test_propagation_d_une_page_texte_vers_une_page_numerisee(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A name confirmed on a text page is found again in the OCR text of a
    scanned page, even where the analyzer would miss it there."""

    def first_page_only(text: str, theme: Any = None, **kwargs: Any) -> list[dict[str, Any]]:
        if FILLER not in text:
            return []
        return [
            {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85}
            for m in re.finditer(NAME, text)
        ]

    monkeypatch.setattr(main, "_analyze_text", first_page_only)
    job_id, job = _detect(_text_then_scan_pdf())
    assert job["image_pages"] == [1]
    scan_zones = _zones(job, 1)
    assert scan_zones and all(d["group_key"] == NAME for d in job["detections"] if d["page"] == 1)
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    assert NAME not in final[0].get_text()
    _check_image_page(final, 1, scan_zones)


def test_page_numerisee_tournee_reconstruite_droite() -> None:
    """A scanner that stores the page sideways and sets /Rotate 90 so that it
    is shown upright: the page is read and rebuilt as it is seen."""
    doc: Any = pymupdf.open()
    page = doc.new_page(width=842, height=595)
    sideways = _text_image(_scan_lines(1)).rotate(90, expand=True)
    page.insert_image(page.rect, stream=_jpeg(sideways))
    page.set_rotation(90)
    assert page.rect == pymupdf.Rect(0, 0, 595, 842)
    job_id, job = _detect(doc.tobytes())
    zones = _zones(job, 0)
    assert zones
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    assert final[0].rotation == 0
    assert final[0].rect == pymupdf.Rect(0, 0, 595, 842)
    _check_image_page(final, 0, zones)


def test_zone_manuelle_et_zone_exclue_sur_une_page_numerisee() -> None:
    job_id, job = _detect(_scanned_pdf(1))
    clusters = job["clusters"]
    excluded = next(iter(clusters))
    kept = [d["page_rect"] for d in job["detections"] if d["id"] not in clusters[excluded]]
    manual_rect = [40.0, 40.0, 300.0, 60.0]
    response = main._finalize_document_sync(
        _req(),
        job_id,
        excluded,
        json.dumps([{"page": 0, "rect": [v * main.PREVIEW_ZOOM for v in manual_rect]}]),
        "",
        "json",
    )
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.pdf")
    final: Any = pymupdf.open(path)
    page = final[0]
    assert page.get_text() == ""
    for rect in [*kept, manual_rect]:
        assert _darkest_share(page, rect) > 0.98
    excluded_rect = next(d["page_rect"] for d in job["detections"] if d["id"] in clusters[excluded])
    assert _darkest_share(page, excluded_rect) < 0.5, "an excluded zone stays readable"


def test_page_de_revision_web_porte_les_avertissements() -> None:
    raw = _text_then_scan_pdf()
    html_scan = main._detect_document_sync(_req(), raw, "f.pdf", "")
    body = bytes(html_scan.body).decode("utf-8")
    assert main.STRINGS["pdf_scanned_pages_warning"].format(pages="2") in body.replace("&#x27;", "'")
    # Since lot 3 (D-080) only a placement too small to be read is still "not analyzed": an icon of 10 pt.
    doc: Any = pymupdf.open(stream=_mixed_pdf(), filetype="pdf")
    doc[0].insert_image(pymupdf.Rect(500, 40, 510, 50), stream=_stamp())
    html_mixed = main._detect_document_sync(_req(), doc.tobytes(), "f.pdf", "")
    body = bytes(html_mixed.body).decode("utf-8")
    assert main.STRINGS["pdf_unanalyzed_images_warning"].format(pages="1") in body.replace("&#x27;", "'")


def test_audit_compte_les_pages_sans_contenu(caplog: pytest.LogCaptureFixture) -> None:
    job_id, _ = _detect(_text_then_scan_pdf())
    with caplog.at_level("INFO"):
        _finalize(job_id)
    lines = [json.loads(r.getMessage()) for r in caplog.records if r.name == "anonymiseur.audit"]
    assert lines[-1]["ocr_pages"] == 1
    assert "unanalyzed_image_pages" not in lines[-1]
    logged = "\n".join(r.getMessage() for r in caplog.records)
    assert "Camille" not in logged and "Martin" not in logged


def test_pdf_texte_sans_image_inchange() -> None:
    """A plain text PDF keeps the text path: no OCR, no new review field
    set, its final text layer kept outside the zones."""
    doc: Any = pymupdf.open()
    page = doc.new_page()
    page.insert_text((50, 80), f"Patient : {NAME}.", fontsize=11)
    for i in range(8):
        page.insert_text((50, 110 + 18 * i), FILLER, fontsize=11)
    job_id, job = _detect(doc.tobytes())
    assert job["image_pages"] == [] and job["image_on_text_pages"] == []
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    text = final[0].get_text()
    assert NAME not in text and FILLER in text


# --- EXT-75: cost ceiling at the entrance ----------------------------------------


def test_pdf_trop_long_refuse_avant_toute_analyse(monkeypatch: pytest.MonkeyPatch, _setup: list[str]) -> None:
    doc: Any = pymupdf.open()
    for _ in range(3):
        page = doc.new_page()
        for i in range(10):
            page.insert_text((50, 80 + 18 * i), FILLER, fontsize=11)
    raw = doc.tobytes()
    reopened: Any = pymupdf.open(stream=raw, filetype="pdf")
    chars = sum(len(page.get_text()) for page in reopened)
    monkeypatch.setattr(main, "MAX_PDF_ANALYSIS_CHARS", chars - 1)
    with pytest.raises(HTTPException) as caught:
        _detect(raw)
    assert caught.value.status_code == 400
    assert caught.value.detail == main.STRINGS["pdf_too_long"].format(
        cost=chars,
        max_cost=chars - 1,
        ocr_page_cost=main.PDF_OCR_PAGE_COST_CHARS,
        max_scanned_pages=(chars - 1) // main.PDF_OCR_PAGE_COST_CHARS,
    )
    assert _setup == [], "refused before any call to the analyzer"
    assert not main.PENDING_JOBS
    monkeypatch.setattr(main, "MAX_PDF_ANALYSIS_CHARS", chars)
    _detect(raw)


def test_pages_numerisees_comptent_plus_lourd(monkeypatch: pytest.MonkeyPatch, _setup: list[str]) -> None:
    monkeypatch.setattr(main, "PDF_OCR_PAGE_COST_CHARS", 5000)
    monkeypatch.setattr(main, "MAX_PDF_ANALYSIS_CHARS", 9999)
    with pytest.raises(HTTPException) as caught:
        _detect(_scanned_pdf(2))
    assert "10000" in str(caught.value.detail)
    assert _setup == []
    _detect(_scanned_pdf(1))


def test_cout_d_analyse() -> None:
    scans = [
        pdf_pages.PageScan(text_chars=1200, image_page=False, images=0),
        pdf_pages.PageScan(text_chars=30, image_page=True, images=1),
    ]
    assert pdf_pages.analysis_cost(scans, 4000) == 5200


def test_api_documents_sert_les_pages_signalees() -> None:
    """The extension gets the same notices, as data (D-068 review)."""
    _, job = _detect(_text_then_scan_pdf())
    assert job["review"]["scanned_pages"] == [1]
    assert job["review"]["unanalyzed_image_pages"] == []


def test_page_reconstruite_sans_annotation_lien_ni_champ() -> None:
    """An annotation, a link or a form field of an image page can carry text
    (a note with the patient's name): the rebuilt page keeps none of them. A
    manual zone off the page used to burn nothing and count for nothing; since
    D-092 (EXT-89) it blocks the generation, the job staying in the queue."""
    doc: Any = pymupdf.open(stream=_scanned_pdf(1), filetype="pdf")
    page = doc[0]
    page.add_text_annot((50, 50), f"Note : {NAME}")
    page.insert_link(
        {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(50, 700, 200, 720), "uri": "https://exemple.invalid/"}
    )
    widget = pymupdf.Widget()
    widget.field_name = "patient"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT  # type: ignore[attr-defined]  # absent from the stubs, present at run time
    widget.field_value = NAME
    widget.rect = pymupdf.Rect(50, 750, 300, 780)
    page.add_widget(widget)
    job_id, job = _detect(doc.tobytes())
    off_page = {"page": 0, "rect": [v * main.PREVIEW_ZOOM for v in (700.0, 900.0, 800.0, 950.0)]}
    with pytest.raises(HTTPException) as caught:
        _finalize(job_id, [off_page])
    assert caught.value.status_code == 400 and job_id in main.PENDING_JOBS
    final: Any = pymupdf.open(stream=_finalize(job_id), filetype="pdf")
    rebuilt = final[0]
    assert rebuilt.first_annot is None
    assert not list(rebuilt.widgets())
    assert rebuilt.get_links() == []
    assert NAME not in final.tobytes(garbage=4, expand=255).decode("latin-1")
    _check_image_page(final, 0, _zones(job, 0))


# --- D-070: wording of the refusal and of the scanned-page warning ------------------


@pytest.mark.parametrize(
    ("language", "split", "handwriting"),
    [("fr", "Découpez-le", "écriture manuscrite n'est pas lue"), ("en", "Split it", "handwriting is not read")],
)
def test_messages_decoupage_et_ecriture_manuscrite(language: str, split: str, handwriting: str) -> None:
    """D-070 point 2: the refusal proposes splitting the document and says how
    many scanned pages fit; the scanned-page warning says that handwriting is
    not read. Both languages."""
    strings = json.loads((Path(main.__file__).parent / "i18n" / f"{language}.json").read_text(encoding="utf-8"))
    refusal = strings["pdf_too_long"].format(cost=49500, max_cost=45000, ocr_page_cost=4500, max_scanned_pages=10)
    assert split in refusal and "10" in refusal
    assert handwriting in strings["pdf_scanned_pages_warning"].format(pages="1\u20132")


def test_refus_donne_le_nombre_de_pages_numerisees_admises(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "PDF_OCR_PAGE_COST_CHARS", 4500)
    monkeypatch.setattr(main, "MAX_PDF_ANALYSIS_CHARS", 9000)
    with pytest.raises(HTTPException) as caught:
        _detect(_scanned_pdf(3))
    assert caught.value.detail == main.STRINGS["pdf_too_long"].format(
        cost=13500, max_cost=9000, ocr_page_cost=4500, max_scanned_pages=2
    )

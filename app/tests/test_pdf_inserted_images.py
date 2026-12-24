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
Passe finale, lot 3 (D-045 point 28, backlog de détection point 11): the
images inserted in a TEXT page of a PDF (a stamp, a patient label, a pasted
screenshot) are read by the OCR, through page_reading as a scanned page, in
the region where the page displays them (cropped or turned included); a value
found there is a zone, burnt into the pixels of the final file; text read too
poorly refuses the document naming the page; an image without readable text
asks for the agent's confirmation (D-073). Checked on the final file by an
OCR of its page. Synthetic values only; the OCR is the real one.
"""

import io
import re
import unicodedata
import uuid
from collections.abc import Iterator
from typing import Any, cast

import page_reading
import pdf_pages
import pymupdf
import pytest
from fastapi import HTTPException, Request
from PIL import Image, ImageDraw, ImageFilter, ImageFont

import main
from tests import synthetic_photos as photos
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "id-fictif-alice"
NAME = "Zébulon Canari-Témoin"
PHONE = "06 98 76 54 32"
BODY = [
    "Compte rendu de consultation fictif, service des essais.",
    "Le patient se présente pour un contrôle annuel sans plainte.",
    "Examen clinique normal ; traitement inchangé ; revoir dans un an.",
]
LABEL_RECT = (60, 300, 360, 420)  # a patient label pasted in the page (page units)


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    analyzed: list[str] = []

    def fake(text: str, theme: Any = None, **kwargs: Any) -> list[dict[str, Any]]:
        analyzed.append(text)
        found = []
        for value, kind in ((NAME, "PERSON"), (PHONE, "PHONE_NUMBER")):
            pattern = r"\s*".join(re.escape(part) for part in value.split())
            found += [
                {"entity_type": kind, "start": m.start(), "end": m.end(), "score": 0.85}
                for m in re.finditer(pattern, text)
            ]
        return found

    monkeypatch.setattr(main, "_analyze_text", fake)
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield analyzed
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _label(blur: float = 0.0) -> bytes:
    """A patient label as an image (PNG), 200 dpi: the name and the phone."""
    image = Image.new("RGB", (900, 360), (255, 255, 240))
    draw = ImageDraw.Draw(image)
    font = ImageFont.truetype(str(photos.FONT_DIR / "DejaVuSans.ttf"), 44)
    draw.rectangle((4, 4, 895, 355), outline=(30, 30, 30), width=4)
    for row, line in enumerate(("ÉTIQUETTE PATIENT", f"Nom : {NAME}", f"Tél. : {PHONE}")):
        draw.text((30, 30 + row * 105), line, font=font, fill=(20, 20, 20))
    if blur:
        image = image.filter(ImageFilter.GaussianBlur(blur))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _photo_without_text() -> bytes:
    """A picture with no text at all (a face or a signature would be personal data)."""
    image = Image.new("RGB", (600, 400), (200, 210, 220))
    draw = ImageDraw.Draw(image)
    for i in range(0, 600, 40):
        draw.ellipse((i, 100 + i // 6, i + 120, 220 + i // 6), fill=(90 + i // 8, 60, 120))
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    return buffer.getvalue()


def _pdf(
    image: bytes, rect: tuple[float, float, float, float] = LABEL_RECT, rotate: int = 0, crop: float = 1.0
) -> bytes:
    """A text page with `image` shown at `rect`: turned by `rotate`, or cropped to its top `crop` share
    (the image is a page shown with a clip: the PDF keeps the whole image, the reader sees the crop)."""
    doc: Any = pymupdf.open()
    page = doc.new_page()
    for row, line in enumerate(BODY):
        page.insert_text((60, 90 + row * 20), line, fontsize=11)
    if crop < 1.0:
        holder: Any = pymupdf.open()
        sheet = holder.new_page(width=900, height=360)
        sheet.insert_image(sheet.rect, stream=image)
        page.show_pdf_page(pymupdf.Rect(*rect), holder, 0, clip=pymupdf.Rect(0, 0, 900, 360 * crop))
    else:
        page.insert_image(pymupdf.Rect(*rect), stream=image, rotate=rotate)
    data: bytes = doc.tobytes()
    return data


def _req() -> Request:
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _detect(raw: bytes) -> tuple[str, dict[str, Any]]:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_req(), raw, "f.pdf", "", job_id=job_id, render=False)
    return job_id, main.PENDING_JOBS[job_id]


def _finalize(job_id: str, image_checked: bool = False) -> Any:
    response = main._finalize_document_sync(_req(), job_id, "", "[]", "", "json", image_checked=image_checked)
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.pdf")
    return pymupdf.open(path)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"[\W_]+", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def _read_final(page: Any) -> str:
    zoom = pdf_pages.ocr_zoom(page, main.MAX_IMAGE_PIXELS)
    gray = pdf_pages.render_page(page, zoom, gray=True)
    reading = page_reading.read_page(gray, lambda im: main._run_ocr(im, max_upscale=1.0), main._osd_rotation)
    return _fold(" ".join(str(word["text"]) for word in reading.words))


@pytest.mark.parametrize(
    ("name", "placement"),
    [
        ("placee", {}),
        ("tournee", {"rotate": 90}),
        ("recadree", {"crop": 0.72}),
    ],
)
def test_valeurs_d_une_image_inseree_masquees_dans_le_fichier_final(name: str, placement: dict[str, Any]) -> None:
    rect = (60, 300, 260, 700) if name == "tournee" else LABEL_RECT
    job_id, job = _detect(_pdf(_label(), rect, **placement))
    assert job["image_pages"] == [], "a text page stays a text page"
    in_image = [d for d in job["detections"] if pymupdf.Rect(d["page_rect"]).intersects(pymupdf.Rect(*rect))]
    assert {d["entity_type"] for d in in_image} >= {"PERSON"}, f"{name}: the label's name is a zone"
    assert job["review"]["unanalyzed_image_pages"] == [], "the image was read"
    final = _finalize(job_id)
    read = _read_final(final[0])
    assert _fold("Zébulon") not in read and _fold("Canari") not in read, f"{name}: the name is still readable"
    if name != "recadree":  # the phone line is cropped out of view
        assert _fold(PHONE) not in read, f"{name}: the phone is still readable"
    # The page's own text is kept (only the label's values are burnt).
    assert _fold("annuel") in read


@pytest.mark.parametrize("blur", [0, 7], ids=["sans-texte", "texte-illisible-au-point-de-n-etre-pas-lu"])
def test_image_sans_texte_demande_la_confirmation_de_l_agent(blur: float) -> None:
    job_id, job = _detect(_pdf(_photo_without_text() if blur == 0 else _label(blur=blur)))
    assert job.get("unreadable_image") is True
    with pytest.raises(HTTPException) as refusal:
        _finalize(job_id)
    assert refusal.value.status_code == 400
    assert _finalize(job_id, image_checked=True) is not None


def test_texte_illisible_dans_une_image_refuse_en_nommant_la_page() -> None:
    with pytest.raises(HTTPException) as refusal:
        _detect(_pdf(_label(blur=5)))
    assert refusal.value.status_code == 400
    assert refusal.value.detail == main.STRINGS["pdf_inserted_image_unreadable"].format(page=1)
    assert not main.PENDING_JOBS


def test_petite_image_decorative_ignoree_et_signalee() -> None:
    """A tiny placement (a bullet, an icon) is not read: still signalled to the reviewer."""
    _, job = _detect(_pdf(_photo_without_text(), (60, 300, 72, 310)))
    assert job["review"]["unanalyzed_image_pages"] == [0]
    assert not job.get("unreadable_image")


def test_cout_d_analyse_compte_la_surface_des_images() -> None:
    doc: Any = pymupdf.open(stream=_pdf(_label()), filetype="pdf")
    scan = pdf_pages.scan_page(doc[0])
    expected = scan.text_chars + round(main.PDF_OCR_PAGE_COST_CHARS * scan.image_share)
    assert pdf_pages.analysis_cost([scan], main.PDF_OCR_PAGE_COST_CHARS) == expected
    assert 0 < scan.image_share < pdf_pages.PDF_IMAGE_PAGE_COVERAGE

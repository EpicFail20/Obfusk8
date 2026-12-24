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
Photos of a letter saved as PDFs (manual test of 2026-12-19, EXT-74, D-071):
the letter's name, address, dates and card number went out in clear, the
agent not warned. Each case is checked on the FINAL file, read again by an
OCR that turns the page upright first (a sideways letter would otherwise
"pass" by being unreadable to the check too). An unreadable photo is refused
with the message of the decision. Synthetic photos only
(tests/synthetic_photos.py), real Tesseract of the image.

The analyzer is replaced by an exact search of the letter's values: the
subject is the reading of the page, not the detection.
"""

import io
import json
import logging
import re
import unicodedata
import uuid
from collections.abc import Iterator
from typing import Any, cast

import pymupdf
import pytest
from fastapi import HTTPException, Request
from PIL import Image, ImageDraw, ImageFont

import main
import page_reading
import pdf_pages
from tests import synthetic_photos as photos
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "alice@exemple.invalid"
SHEET = photos.letter_image()
UNREADABLE = (
    "Lecture insuffisante de la page {page} : reprenez la photo bien à plat, nette et éclairée, ou utilisez un scanner."
)


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    analyzed: list[str] = []

    def fake(text: str, theme: Any = None, **kwargs: Any) -> list[dict[str, Any]]:
        analyzed.append(text)
        found = []
        for value in [*photos.SENSITIVE.values(), BENCH_NAME]:
            pattern = r"\s+".join(re.escape(part) for part in value.split())
            found += [
                {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85}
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


def _req() -> Request:
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _detect(raw: bytes) -> tuple[str, dict[str, Any]]:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_req(), raw, "f.pdf", "", job_id=job_id, render=False)
    return job_id, main.PENDING_JOBS[job_id]


def _finalize(job_id: str) -> Any:
    response = main._finalize_document_sync(_req(), job_id, "", "[]", "", "json")
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.pdf")
    return pymupdf.open(path)


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"[\W_]+", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def _read_upright(page: Any) -> str:
    """The final page read as the application reads a page (orientation and
    deskew included), so that a letter left sideways cannot hide a value
    from the check."""
    zoom = pdf_pages.ocr_zoom(page, main.MAX_IMAGE_PIXELS)
    gray = pdf_pages.render_page(page, zoom, gray=True)
    reading = page_reading.read_page(gray, lambda im: main._run_ocr(im, max_upscale=1.0), main._osd_rotation)
    return " ".join(str(word["text"]) for word in reading.words)


def _values_left(page: Any) -> list[str]:
    read = _fold(_read_upright(page))
    return [key for key, value in photos.SENSITIVE.items() if _fold(value) in read]


# --- non-regression: the letter's values never leave in clear ----------------

# Before the fix (measured, ocr_page_diagnostic.py): "exif-ignore" and
# "tete-en-bas" read as noise, no value detected; "tournee-7" lost the street.
# Under a strong shadow, the plain reading skipped the dark side and still
# passed the thresholds with the card number lost (two noise draws of the
# measure): the second, thresholded reading is what reads it.
SHOTS = {shot.name: shot for shot in photos.SHOTS} | {
    "tete-en-bas": photos.Shot("tete-en-bas", turn=180.0),
    **{f"ombre-forte-{seed}": photos.Shot("ombre-forte", light=0.8, turn=-2.0, seed=seed) for seed in range(3)},
    **{f"ombre-forte-bis-{seed}": photos.Shot("ombre-forte-bis", light=0.7, turn=3.0, seed=seed) for seed in range(3)},
}
MASKED = [
    "exif-ignore",
    "exif-respecte",
    "tete-en-bas",
    "tournee-7",
    "perspective",
    "fond-colore",
    "ombre",
    "page-photo",
    "droite",
    *(f"ombre-forte-{seed}" for seed in range(3)),
    *(f"ombre-forte-bis-{seed}" for seed in range(3)),
]


@pytest.mark.parametrize("name", MASKED)
def test_photo_de_lettre_valeurs_masquees_dans_le_fichier_final(name: str, _setup: list[str]) -> None:
    job_id, job = _detect(photos.photo_pdf(SHOTS[name], SHEET))
    assert job["image_pages"] == [0]
    assert job["review"]["scanned_pages"] == [0]
    analyzed = _fold(" ".join(_setup))
    assert [k for k, v in photos.SENSITIVE.items() if _fold(v) not in analyzed] == [], "every value read"
    final = _finalize(job_id)
    page = final[0]
    assert page.get_text() == "", "no text layer"
    assert _values_left(page) == [], "no value read again in the final file"


def _darkest_share(page: Any, rect: list[float]) -> float:
    """Share of near-black pixels inside `rect` (page units) of the final page
    rendered at 2x, the 1-pixel antialiased edge left out (as the bench)."""
    pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), colorspace=pymupdf.csGRAY)
    x0, y0, x1, y1 = (int(v * 2) for v in rect)
    values = [pix.pixel(x, y)[0] for x in range(x0 + 1, x1 - 1) for y in range(y0 + 1, y1 - 1)]
    return sum(1 for v in values if v <= 40) / len(values) if values else 1.0


BENCH_NAME = "Camille Martin"  # the name of the documents API bench's scan


def _clean_scan() -> bytes:
    """The scanned page of the documents API bench (e2e_documents_api.py
    scanned_pdf): 30 lines of the default font at 150 dpi, a name on each."""
    image = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(image)
    font = ImageFont.load_default(size=28)
    for line in range(30):
        draw.text((80, 80 + 52 * line), f"Page 1, ligne {line + 1} : {BENCH_NAME}, compte rendu fictif.", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buffer.getvalue())
    data: bytes = doc.tobytes()
    return data


@pytest.mark.parametrize("name", ["scan", "droite", "ombre-forte-1"])
def test_chaque_zone_montree_est_noire_dans_le_fichier_final(name: str) -> None:
    """The zones the reviewer sees (groups of detections) are wholly black in
    the result, edges included. Observed on the bench of the documents API
    (2026-12-19): with two readings, the shown zone of a word was the larger
    of its two boxes, its edge on the edge of the burnt area, and the edge row
    of the rebuilt page (JPEG, then rendering) came out dark gray (52 to 57)."""
    job_id, job = _detect(_clean_scan() if name == "scan" else photos.photo_pdf(SHOTS[name], SHEET))
    zones = [z["rect"] for z in job["review"]["zones"]]
    assert zones
    page = _finalize(job_id)[0]
    pale = [rect for rect in zones if _darkest_share(page, rect) < 0.98]
    assert pale == [], f"{len(pale)} zone(s) shown but not wholly black"


def test_photo_illisible_refusee_en_nommant_la_page(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.INFO)
    with pytest.raises(HTTPException) as caught:
        _detect(photos.photo_pdf(SHOTS["illisible"], SHEET))
    assert caught.value.status_code == 400
    assert caught.value.detail == UNREADABLE.format(page=1)
    assert caught.value.detail == main.STRINGS["pdf_page_unreadable"].format(page=1)
    assert not main.PENDING_JOBS, "no job kept"
    with main._PENDING_JOBS_LOCK:
        assert not main._PENDING_RESERVATIONS.get(ALICE)
    # Figures only in the log: no value of the letter, no OCR text.
    logged = " ".join(record.getMessage() for record in caplog.records)
    assert "Lecture insuffisante de la page 1" in logged
    for value in photos.SENSITIVE.values():
        assert value not in logged


def test_page_illisible_parmi_d_autres_nommee(_setup: list[str]) -> None:
    """The second page unreadable: the document is refused, naming page 2."""
    good: Any = pymupdf.open(stream=photos.photo_pdf(SHOTS["droite"], SHEET), filetype="pdf")
    bad: Any = pymupdf.open(stream=photos.photo_pdf(SHOTS["illisible"], SHEET), filetype="pdf")
    good.insert_pdf(bad)
    with pytest.raises(HTTPException) as caught:
        _detect(good.tobytes())
    assert caught.value.detail == UNREADABLE.format(page=2)


def test_message_en_anglais(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "UI_LANG", "en")
    english = main._load_strings()["pdf_page_unreadable"].format(page=3)
    assert english.startswith("Page 3 could not be read reliably")


def test_page_blanche_numerisee_acceptee_sans_zone() -> None:
    blank = Image.new("L", (1240, 1754), 250)
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    buffer = io.BytesIO()
    blank.save(buffer, format="JPEG", quality=70)
    page.insert_image(page.rect, stream=buffer.getvalue())
    job_id, job = _detect(doc.tobytes())
    assert job["image_pages"] == [0]
    assert job["detections"] == []
    assert _finalize(job_id)[0].get_text() == ""


def test_pages_numerisees_propres_inchangees(monkeypatch: pytest.MonkeyPatch) -> None:
    """A clean, straight scan: no orientation asked, no deskew; read twice
    (plain, then thresholded: the second reading is always made, D-071)."""
    calls = {"ocr": 0, "osd": 0}
    real_ocr, real_osd = main._run_ocr, main._osd_rotation

    def counted_ocr(*args: Any, **kwargs: Any) -> Any:
        calls["ocr"] += 1
        return real_ocr(*args, **kwargs)

    def counted_osd(*args: Any, **kwargs: Any) -> Any:
        calls["osd"] += 1
        return real_osd(*args, **kwargs)

    monkeypatch.setattr(main, "_run_ocr", counted_ocr)
    monkeypatch.setattr(main, "_osd_rotation", counted_osd)
    sheet = photos.letter_image(dpi=150).convert("L")
    doc: Any = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    buffer = io.BytesIO()
    sheet.save(buffer, format="JPEG", quality=80)
    page.insert_image(page.rect, stream=buffer.getvalue())
    job_id, _ = _detect(doc.tobytes())
    assert calls == {"ocr": 2, "osd": 0}
    assert _values_left(_finalize(job_id)[0]) == []


# --- page_reading: units ------------------------------------------------------


def _word(text: str, conf: float, left: int = 0, top: int = 0, line: int = 1, width: int = 40) -> dict[str, Any]:
    return {
        "text": text,
        "conf": conf,
        "left": left,
        "top": top,
        "width": width,
        "height": 20,
        "block_num": 1,
        "par_num": 1,
        "line_num": line,
    }


def test_chiffres_de_confiance() -> None:
    assert page_reading.figures([]) == (0.0, 0.0)
    mean, share = page_reading.figures([_word("a", 90), _word("b", 50), _word("c", -1)])
    assert (mean, share) == (70.0, 0.5)


def test_lecture_suffisante_aux_seuils() -> None:
    assert page_reading.Reading([], 80.0, 0.80, ()).sufficient
    assert not page_reading.Reading([], 79.9, 0.95, ()).sufficient
    assert not page_reading.Reading([], 95.0, 0.79, ()).sufficient


def test_pente_des_lignes() -> None:
    # Three lines of four words going down 10 px every 100 px: atan(0.1).
    words = [_word("mot", 95, left=100 * i, top=200 * line + 10 * i, line=line) for line in range(3) for i in range(4)]
    assert page_reading.line_skew(words) == pytest.approx(5.71, abs=0.01)
    assert page_reading.line_skew(words[:8]) == 0.0, "two lines: too few to tell"
    low = [{**w, "conf": 30.0} for w in words]
    assert page_reading.line_skew(low) == 0.0, "unsure words do not count"


@pytest.mark.parametrize("angle", [90, 180, 270, -90, 7.0, -12.5])
def test_rotation_ramene_les_boites_sur_l_image_d_origine(angle: float) -> None:
    """A black square drawn on the page, found in the turned image, brought
    back: it covers the square, a little larger at most."""
    image = Image.new("L", (600, 400), 255)
    square = (420, 90, 470, 130)
    ImageDraw.Draw(image).rectangle((square[0], square[1], square[2] - 1, square[3] - 1), fill=0)
    turned = page_reading.rotate(image, angle)
    assert turned.size == image.rotate(angle, expand=True).size
    box = turned.point(lambda v: 255 if v < 128 else 0).getbbox()
    assert box is not None
    word = _word("x", 90, left=box[0], top=box[1], width=box[2] - box[0])
    word["height"] = box[3] - box[1]
    (back,) = page_reading.map_words([word], [page_reading.rotation_matrix(image.size, angle)], image.size)
    got = (back["left"], back["top"], back["left"] + back["width"], back["top"] + back["height"])
    assert got[0] <= square[0] and got[1] <= square[1] and got[2] >= square[2] and got[3] >= square[3], got
    grow = 12 if angle % 90 else 2
    assert got[0] >= square[0] - grow and got[3] <= square[3] + grow, got


def test_boite_hors_de_la_page_ecartee() -> None:
    word = _word("x", 90, left=-50, top=-50, width=10)
    assert page_reading.map_words([word], [(1, 0, 0, 0, 1, 0)], (100, 100)) == []


def test_orientation_proposee_rejetee_si_la_lecture_est_pire() -> None:
    """Measured on a blurred page: Tesseract proposed 180 degrees and the turned
    reading lost everything. A turned reading is kept only when it is better."""
    seen: list[tuple[int, int]] = []

    def ocr(image: Image.Image) -> list[dict[str, Any]]:
        seen.append(image.size)
        if len(seen) == 1:
            return [_word("lu", 75)]  # insufficient, but the best
        return [_word("bruit", 20)]

    reading = page_reading.read_page(Image.new("L", (300, 200), 255), ocr, lambda image: 180)
    assert seen == [(300, 200)] * 3, "plain, turned (180: same size), then the second reading"
    assert reading.steps == ("orientation 180 rejected",)
    assert reading.mean_confidence == 75.0 and not reading.sufficient
    assert [w["text"] for w in reading.words] == ["lu", "bruit"]


def test_orientation_non_demandee_sur_une_lecture_suffisante() -> None:
    asked: list[int] = []

    def orientation(image: Image.Image) -> int:
        asked.append(1)
        return 90

    reading = page_reading.read_page(Image.new("L", (300, 200), 255), lambda image: [_word("Nom", 95)], orientation)
    assert asked == [] and reading.sufficient and reading.steps == ()


def test_orientation_retenue_boites_ramenees_pour_les_deux_lectures() -> None:
    calls: list[tuple[int, int]] = []

    def ocr(image: Image.Image) -> list[dict[str, Any]]:
        calls.append(image.size)
        if image.size == (300, 200):
            return [_word("bruit", 30)]
        return [_word("Nom", 96, left=10, top=20)]  # read on the turned image (200 x 300)

    reading = page_reading.read_page(Image.new("L", (300, 200), 255), ocr, lambda image: 90)
    assert calls == [(300, 200), (200, 300), (200, 300)], "the second reading reads the turned image"
    assert reading.steps == ("orientation 90",)
    assert reading.sufficient
    # Turned 90 degrees clockwise to read: a point (x, y) of the turned image
    # was (y, 200 - x) on the original one. Both readings brought back.
    assert [(w["left"], w["top"], w["width"], w["height"]) for w in reading.words] == [(20, 150, 20, 40)] * 2
    assert [w["block_num"] for w in reading.words] == [1, 100_001], "the second reading's lines stay apart"


def _binary(image: Image.Image) -> bool:
    return all(count == 0 for level, count in enumerate(image.histogram()) if level not in (0, 255))


def test_seconde_lecture_seuillee_porte_le_seuil_quand_elle_lit_mieux() -> None:
    """Under a strong shadow the thresholded reading reads what the plain one
    missed: its words are analyzed too, and its figures carry the gate."""

    def ocr(image: Image.Image) -> list[dict[str, Any]]:
        return [_word("net", 92)] if _binary(image) else [_word("flou", 50)]

    image = Image.new("L", (300, 200), 200)
    ImageDraw.Draw(image).rectangle((40, 40, 120, 60), fill=60)
    reading = page_reading.read_page(image, ocr, lambda image: 0)
    assert reading.steps == ("threshold reads better",)
    assert reading.sufficient and reading.mean_confidence == 92.0
    assert [w["text"] for w in reading.words] == ["flou", "net"]


def test_redressement_puis_seconde_lecture_de_la_page_redressee() -> None:
    kinds: list[tuple[bool, tuple[int, int]]] = []
    tilted = [_word("mot", 95, left=100 * i, top=200 * line + 10 * i, line=line) for line in range(3) for i in range(4)]

    def ocr(image: Image.Image) -> list[dict[str, Any]]:
        kinds.append((_binary(image), image.size))
        return [{**w, "conf": 85.0 if len(kinds) == 1 else 97.0} for w in tilted]

    image = Image.new("L", (600, 800), 200)
    reading = page_reading.read_page(image, ocr, lambda image: 0)
    assert reading.steps == ("deskew 5.7",)
    turned = page_reading.rotate(image, page_reading.line_skew(tilted)).size
    assert kinds == [(False, (600, 800)), (False, turned), (True, turned)]
    assert reading.mean_confidence == 97.0
    assert all(w["left"] >= 0 and w["top"] >= 0 for w in reading.words)


def test_page_blanche() -> None:
    assert page_reading.is_blank(Image.new("L", (100, 100), 250))
    noisy = Image.effect_noise((100, 100), 40)
    assert not page_reading.is_blank(noisy)


# --- EXT-78 (D-072): photos uploaded directly as images ------------------------


def _image_bytes(shot: photos.Shot, fmt: str = "JPEG") -> bytes:
    """The photo as the phone (JPEG, EXIF orientation when sideways) or a
    converter (PNG, pixels as stored, no orientation) writes it."""
    if fmt == "JPEG":
        return photos.jpeg(photos.photograph(shot, SHEET), shot)
    picture = photos.photograph(shot, SHEET)
    if shot.exif_sideways:
        picture = picture.rotate(90, expand=True)
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def _detect_image(raw: bytes, name: str = "photo.jpg") -> tuple[str, dict[str, Any]]:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_req(), raw, name, "", job_id=job_id, render=False)
    return job_id, main.PENDING_JOBS[job_id]


def _final_image(job_id: str) -> Image.Image:
    response = main._finalize_document_sync(_req(), job_id, "", "[]", "", "json")
    assert response.status_code == 200
    (path,) = [p for p in main.WORKDIR.glob(f"{job_id}-*-anonymise.*") if p.suffix in (".jpg", ".png")]
    final = Image.open(path)
    final.load()
    return final


def _values_left_in_image(final: Image.Image) -> list[str]:
    gray, _ = main._prepare_image_for_ocr(final, 1.0)
    reading = page_reading.read_page(gray, lambda im: main._run_ocr(im, max_upscale=1.0), main._osd_rotation)
    read = _fold(" ".join(str(word["text"]) for word in reading.words))
    return [key for key, value in photos.SENSITIVE.items() if _fold(value) in read]


IMAGE_SHOTS = {
    # A phone's JPEG: pixels stored sideways, EXIF orientation 6.
    "jpeg-exif-couche": (photos.Shot("exif", exif_sideways=True, turn=1.5), "JPEG"),
    # A PNG of a sideways photo: no orientation to rely on, the OCR's own.
    "png-couche": (photos.Shot("png-couche", exif_sideways=True, resolution=(1500, 2000)), "PNG"),
    "jpeg-envers": (photos.Shot("tete-en-bas", turn=180.0, resolution=(1500, 2000)), "JPEG"),
    "jpeg-ombre-forte": (photos.Shot("ombre-forte", light=0.8, turn=-2.0, seed=1), "JPEG"),
}


@pytest.mark.parametrize("name", list(IMAGE_SHOTS))
def test_image_photo_valeurs_masquees_dans_le_fichier_final(name: str, _setup: list[str]) -> None:
    shot, fmt = IMAGE_SHOTS[name]
    job_id, job = _detect_image(_image_bytes(shot, fmt), "photo.jpg" if fmt == "JPEG" else "photo.png")
    analyzed = _fold(" ".join(_setup))
    assert [k for k, v in photos.SENSITIVE.items() if _fold(v) not in analyzed] == [], "every value read"
    final = _final_image(job_id)
    if fmt == "JPEG":
        assert final.height > final.width, "upright (portrait): the EXIF orientation applied"
    else:
        assert final.size == Image.open(io.BytesIO(_image_bytes(shot, fmt))).size, "a PNG has no orientation: as stored"
    assert "exif" not in final.info
    assert _values_left_in_image(final) == [], "no value read again in the final image"
    for zone in job["review"]["zones"]:
        box = tuple(round(v) for v in zone["rect"])
        crop = final.convert("L").crop((box[0] + 1, box[1] + 1, box[2] - 1, box[3] - 1))
        darkest, palest = cast(tuple[int, int], crop.getextrema())
        assert palest <= 40, f"zone {box} not wholly black ({darkest} to {palest})"


def test_image_exif_apercu_et_zones_dans_le_meme_repere() -> None:
    """The preview served is the upright image without EXIF: a browser does
    not turn it again, the zones (computed on the upright pixels) land on it.
    Before D-072 the preview was the stored sideways JPEG, shown turned by
    the browser, while the zones were on the stored pixels."""
    shot, _ = IMAGE_SHOTS["jpeg-exif-couche"]
    raw = _image_bytes(shot, "JPEG")
    assert Image.open(io.BytesIO(raw)).getexif().get(0x0112) == 6
    job_id, job = _detect_image(raw)
    response = main._preview_image_sync(job_id, 0, _req())
    preview = Image.open(io.BytesIO(response.body))
    assert preview.getexif().get(0x0112) is None
    assert preview.size == (4000 * 3 // 4, 4000) == tuple(job["review"]["pages"][0])


def test_image_illisible_acceptee_avec_confirmation_exigee() -> None:
    """D-072 refused it; D-073: accepted, the reviewer's confirmation required
    (tests/test_image_check.py for both accesses)."""
    blurred = photos.Shot("illisible", blur=7.0, noise=0.3, quality=25, resolution=(900, 1200))
    _, job = _detect_image(_image_bytes(blurred, "JPEG"))
    assert job["unreadable_image"] is True and job["review"]["unreadable_image"] is True


def test_image_blanche_acceptee_sans_zone() -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (800, 600), (255, 255, 255)).save(buffer, format="PNG")
    _, job = _detect_image(buffer.getvalue(), "blanc.png")
    assert job["detections"] == []
    assert job["unreadable_image"] is True, "nothing to read: the reviewer confirms (D-073)"


def test_agrandissement_reserve_aux_petites_images() -> None:
    """Measured (D-072): upscaling a 12 Mpx photo twice lost a value (5/6
    against 6/6) for twice the time; a screen capture keeps its upscaling."""
    assert main._image_ocr_upscale((1920, 1080)) == main.OCR_MAX_UPSCALE
    assert main._image_ocr_upscale((3000, 4000)) == 1.0


def test_pdf_hors_delai_propose_de_decouper(monkeypatch: pytest.MonkeyPatch) -> None:
    """D-072: a PDF refused for exceeding the detection time proposes to split it."""
    monkeypatch.setattr(main, "MAX_DETECTION_SECONDS", -1)
    with pytest.raises(HTTPException) as caught:
        _detect(_clean_scan())
    assert caught.value.status_code == 400
    assert caught.value.detail == main.STRINGS["pdf_detection_timeout"].format(max_seconds=-1)
    assert "Découpez-le en plusieurs documents" in caught.value.detail


def test_zone_gravee_est_la_zone_montree_et_groupe_exclu_jamais_grave() -> None:
    detections = [
        {"id": "a", "page_rect": [10.0, 10.0, 50.0, 20.0], "entity_type": "PERSON"},
        {"id": "b", "page_rect": [9.0, 11.0, 52.0, 21.0], "entity_type": "PERSON"},
        {"id": "c", "page_rect": [100.0, 10.0, 120.0, 20.0], "entity_type": "DATE_TIME"},
    ]
    shown = main._shown_zone_rects(detections, {"g1": ["a", "b"], "g2": ["c"]})
    assert [d["page_rect"] for d in shown] == [[9.0, 10.0, 52.0, 21.0]] * 2 + [[100.0, 10.0, 120.0, 20.0]]
    image = Image.new("L", (200, 40), 255)
    main._apply_selected_image_redactions(ImageDraw.Draw(image), "L", shown, {"c"})
    assert image.crop((9, 10, 53, 22)).getextrema() == (0, 0), "the shown zone wholly black"
    assert image.crop((100, 10, 121, 21)).getextrema() == (255, 255), "the excluded group untouched"


def _last_audit(job_id: str) -> dict[str, Any]:
    lines = (main.AUDIT_DIR / "audit.log").read_text(encoding="utf-8").splitlines()
    events = [json.loads(line) for line in lines]
    (event,) = [e for e in events if e.get("job_id") == job_id]
    return cast(dict[str, Any], event)


@pytest.mark.parametrize("kind", ["image", "pdf"])
def test_comptage_par_zone_audit_compris(kind: str) -> None:
    """D-073: one shown zone counts once, journal included. With two readings
    (D-071, D-072) a word was detected, and counted, twice."""
    if kind == "image":
        job_id, job = _detect_image(_image_bytes(photos.Shot("droite", resolution=(1500, 2000)), "JPEG"))
    else:
        job_id, job = _detect(_clean_scan())
    zones = job["review"]["zones"]
    assert len(job["detections"]) > len(zones), "several detections per zone (the case counted)"
    response = main._finalize_document_sync(_req(), job_id, zones[0]["id"], "[]", "", "json")
    assert response.status_code == 200
    event = _last_audit(job_id)
    assert event["total_redactions"] == len(zones) - 1, "one per kept zone, the excluded one not counted"
    assert sum(event["entities_found"].values()) == len(zones) - 1

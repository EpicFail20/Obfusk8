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
EXT-89 (decision of 2026-12-22, D-092): a redaction the reviewer asked for and
that is not applied BLOCKS the generation with a message; it is never dropped
in silence. Observed: _apply_manual_redactions kept manual_zones[:200] while
MAX_MANUAL_ZONES is 500 (zones 201 to 500 of a PDF ignored), invalid zones
and malformed JSON were skipped, an unknown DOCX image id was ignored, and the
images of a DOCX beyond MAX_DOCX_IMAGES were never offered. Every refusal
comes BEFORE the job leaves the queue: a mistake costs a click, not the job.
Checked on the FINAL file. Synthetic documents only.
"""

import io
import json
import uuid
from pathlib import Path
from typing import Any, cast

import docx
import pymupdf
import pytest
from fastapi import HTTPException, Request
from PIL import Image

import main
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "alice@exemple.invalid"
COLUMNS, ROWS = 10, 25  # 250 markers on one page, more than the former cut of 200


@pytest.fixture(autouse=True)
def _setup(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kwargs: [])
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _req() -> Request:
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _marker(i: int) -> str:
    return f"Q{i:03d}X"


def _markers_pdf() -> tuple[bytes, list[list[float]]]:
    """One page holding 250 distinct markers; their rectangles in page units."""
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page()
    rects = []
    for i in range(COLUMNS * ROWS):
        x, y = 40 + (i % COLUMNS) * 52, 60 + (i // COLUMNS) * 28
        page.insert_text((x, y), _marker(i), fontsize=9)
        (found,) = page.search_for(_marker(i))
        rects.append([found.x0 - 1, found.y0 - 1, found.x1 + 1, found.y1 + 1])
    raw: bytes = doc.tobytes()
    doc.close()
    return raw, rects


def _detect(raw: bytes, name: str) -> str:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_req(), raw, name, "", job_id=job_id, render=False)
    return job_id


def _finalize(job_id: str, zones: Any = None, images: str = "") -> Path:
    raw_zones = zones if isinstance(zones, str) else json.dumps(zones or [])
    response = main._finalize_document_sync(_req(), job_id, "", raw_zones, images, "json", image_checked=True)
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.*")
    return Path(path)


def _refused(job_id: str, zones: Any = None, images: str = "") -> str:
    raw_zones = zones if isinstance(zones, str) else json.dumps(zones or [])
    with pytest.raises(HTTPException) as caught:
        main._finalize_document_sync(_req(), job_id, "", raw_zones, images, "json", image_checked=True)
    assert caught.value.status_code == 400
    assert job_id in main.PENDING_JOBS, "the job must stay in the queue: the reviewer corrects and generates again"
    return str(caught.value.detail)


def _zone(rect: list[float], page: int = 0) -> dict[str, Any]:
    return {"page": page, "rect": [v * main.PREVIEW_ZOOM for v in rect]}


def test_les_250_zones_manuelles_d_un_pdf_sont_toutes_appliquees() -> None:
    raw, rects = _markers_pdf()
    job_id = _detect(raw, "f.pdf")
    final: Any = pymupdf.open(_finalize(job_id, [_zone(r) for r in rects]))  # type: ignore[no-untyped-call]
    left = [i for i in range(len(rects)) if _marker(i) in final[0].get_text()]
    assert left == [], f"{len(left)} marker(s) left in the final file, first: {left[:3]}"


@pytest.mark.parametrize(
    "zones",
    [
        "{pas du json",
        "[" * 200_000,  # deeply nested: RecursionError, formerly "no zone"
        json.dumps({"page": 0, "rect": [0, 0, 10, 10]}),  # not a list
        json.dumps(["zone"]),
        json.dumps([{"page": "0", "rect": [0, 0, 10, 10]}]),
        json.dumps([{"page": 0, "rect": [0, 0, 10]}]),
        json.dumps([{"page": 0, "rect": [0, 0, "a", 10]}]),
        json.dumps([{"page": 0, "rect": [0, 0, float("inf"), 10]}]),
        json.dumps([{"page": 7, "rect": [0, 0, 10, 10]}]),  # no such page
        json.dumps([{"page": 0, "rect": [50_000, 50_000, 50_010, 50_010]}]),  # outside the page
        json.dumps([{"page": 0, "rect": [20, 20, 20, 30]}]),  # empty
    ],
)
def test_une_zone_invalide_bloque_la_generation_et_garde_le_travail(zones: str) -> None:
    raw, _ = _markers_pdf()
    job_id = _detect(raw, "f.pdf")
    assert "zone" in _refused(job_id, zones).lower()


def test_trop_de_zones_bloque_avant_de_perdre_le_travail() -> None:
    raw, rects = _markers_pdf()
    job_id = _detect(raw, "f.pdf")
    _refused(job_id, [_zone(rects[0])] * (main.MAX_MANUAL_ZONES + 1))


def test_zone_manuelle_sur_un_docx_ou_un_csv_refusee() -> None:
    job_id = _detect(b"nom;ville\nJean;Paris\n", "f.csv")
    _refused(job_id, [{"page": 0, "rect": [0, 0, 10, 10]}])


def test_image_zone_hors_de_l_image_ou_page_autre_que_zero_refusee() -> None:
    buffer = io.BytesIO()
    Image.new("RGB", (200, 100), "white").save(buffer, format="PNG")
    job_id = _detect(buffer.getvalue(), "f.png")
    _refused(job_id, [{"page": 1, "rect": [0, 0, 10, 10]}])
    _refused(job_id, [{"page": 0, "rect": [300, 300, 310, 310]}])
    _finalize(job_id, [{"page": 0, "rect": [0, 0, 10, 10]}])


def _docx_with_images(count: int) -> bytes:
    document: Any = docx.Document()
    for i in range(count):
        picture = io.BytesIO()
        Image.new("RGB", (4, 4), (i % 256, i // 256, 7)).save(picture, format="PNG")
        picture.seek(0)
        document.add_picture(picture)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def test_image_docx_inconnue_bloque_la_generation() -> None:
    job_id = _detect(_docx_with_images(2), "f.docx")
    _refused(job_id, images="/word/media/inexistante.png")


def test_images_docx_au_dela_du_plafond_document_refuse_a_l_analyse() -> None:
    with pytest.raises(HTTPException) as caught:
        _detect(_docx_with_images(main.MAX_DOCX_IMAGES + 1), "f.docx")
    assert caught.value.status_code == 400
    assert str(main.MAX_DOCX_IMAGES) in str(caught.value.detail)


def test_toutes_les_images_docx_choisies_sont_noircies() -> None:
    job_id = _detect(_docx_with_images(3), "f.docx")
    names = [image["id"] for image in main.PENDING_JOBS[job_id]["review"]["images"]]
    final: Any = docx.Document(str(_finalize(job_id, images=",".join(names))))
    blobs = [part.blob for part in main._collect_docx_image_parts(final)]
    assert len(blobs) == 3
    assert all(blob == blobs[0] for blob in blobs), "every chosen image replaced by the same black placeholder"

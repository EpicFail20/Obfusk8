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
An image without readable text (D-073, decision of 2026-12-19): no longer
refused, but the result is generated only once the reviewer has ticked a
mandatory box, in both accesses (web review page, extension's document API).
The OCR cannot tell "nothing to read" from "unreadable", and obfusk8 detects
neither faces nor visual elements: the reviewer says so explicitly. Manual
zones stay possible; the confirmation goes into the audit (identity, no
content). Synthetic images only.
"""

import io
import json
import logging
import uuid
from collections.abc import Iterator
from typing import Any, cast

import pytest
from fastapi import FastAPI, HTTPException, Request
from PIL import Image, ImageDraw

import main
from tests import synthetic_photos as photos
from tests.doc_headers import doc_headers
from tests.test_documents_api import ALICE as API_USER
from tests.test_documents_api import BASE, _app, _audit_lines, _call, _finalize, _headers, _upload
from tests.test_main_units import _FakeRequest

ALICE = "alice@exemple.invalid"
CHECK_FR = (
    "Aucun texte lisible détecté. obfusk8 ne détecte ni les visages ni les éléments visuels. "
    "Je confirme avoir vérifié cette image."
)


@pytest.fixture(autouse=True)
def _flow(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kwargs: [])
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    monkeypatch.setattr(main, "MAX_PENDING_JOBS", 10)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _jpeg(image: Image.Image) -> bytes:
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def _blurred_letter() -> bytes:
    shot = photos.Shot("illisible", blur=7.0, noise=0.3, quality=25, resolution=(900, 1200))
    return photos.jpeg(photos.photograph(shot), shot)


def _object_photo() -> bytes:
    """A photo with no text at all (shapes on a coloured background): not uniform, nothing to read."""
    image = Image.new("RGB", (800, 600), (90, 120, 160))
    draw = ImageDraw.Draw(image)
    draw.ellipse((250, 120, 550, 480), fill=(220, 180, 150))
    draw.rectangle((100, 450, 700, 560), fill=(60, 60, 60))
    return _jpeg(image)


def _blank() -> bytes:
    return _jpeg(Image.new("RGB", (800, 600), (255, 255, 255)))


def _readable() -> bytes:
    shot = photos.Shot("droite", resolution=(1500, 2000))
    return photos.jpeg(photos.photograph(shot), shot)


def _req() -> Request:
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _web_detect(raw: bytes) -> tuple[str, str]:
    job_id = uuid.uuid4().hex
    page = main._detect_document_sync(_req(), raw, "photo.jpg", "", job_id=job_id)
    return job_id, bytes(page.body).decode()


UNREADABLE = {"floue": _blurred_letter, "objet": _object_photo, "blanche": _blank}


@pytest.mark.parametrize("name", list(UNREADABLE))
def test_web_case_obligatoire_puis_generation(name: str) -> None:
    job_id, page = _web_detect(UNREADABLE[name]())
    assert main.PENDING_JOBS[job_id]["unreadable_image"] is True
    assert CHECK_FR in page
    assert 'id="image_checked"' in page and "required" in page
    with pytest.raises(HTTPException) as caught:
        main._finalize_document_sync(_req(), job_id, "", "[]", "", "json")
    assert caught.value.status_code == 400
    assert caught.value.detail == main.STRINGS["image_check_required"]
    assert job_id in main.PENDING_JOBS, "the job is kept: the reviewer ticks the box and generates again"
    before = len(_audit_lines())
    zone = {"page": 0, "rect": [10, 10, 60, 40]}
    response = main._finalize_document_sync(_req(), job_id, "", json.dumps([zone]), "", "json", image_checked=True)
    assert response.status_code == 200
    (event,) = [e for e in _audit_lines()[before:] if e.get("job_id") == job_id]
    assert event["image_check_confirmed"] is True
    assert event["user"] == ALICE
    assert event["manually_added"] == 1, "manual zones stay possible"


def test_web_image_lisible_sans_case_et_audit_inchange() -> None:
    job_id, page = _web_detect(_readable())
    assert "unreadable_image" not in main.PENDING_JOBS[job_id]
    assert CHECK_FR not in page and 'id="image_checked"' not in page
    before = len(_audit_lines())
    assert main._finalize_document_sync(_req(), job_id, "", "[]", "", "json").status_code == 200
    (event,) = [e for e in _audit_lines()[before:] if e.get("job_id") == job_id]
    assert "image_check_confirmed" not in event


def test_message_en_anglais(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "UI_LANG", "en")
    strings = main._load_strings()
    assert strings["image_check_label"] == (
        "No readable text detected. obfusk8 detects neither faces nor visual elements. "
        "I confirm I have checked this image."
    )
    assert strings["image_check_required"]


def test_refus_d_une_page_pdf_inchange() -> None:
    """The decision concerns images: a PDF page read too poorly is still refused (D-071)."""
    assert main.STRINGS["pdf_page_unreadable"].startswith("Lecture insuffisante de la page")


# --- extension's document API --------------------------------------------------


@pytest.fixture
def app() -> FastAPI:
    return _app()


def test_api_champ_de_revision_et_confirmation_exigee(app: FastAPI) -> None:
    status, _, review = _upload(app, _object_photo(), filename="photo.jpg")
    assert status == 200  # review read by the state request (passe finale, lot 2)
    assert review["unreadable_image"] is True
    job = review["job_id"]
    status, body = _finalize(app, job, {})
    assert status == 400 and body["detail"] == main.STRINGS["image_check_required"]
    assert _call(app, "GET", f"{BASE}/{job}", headers=_headers(origin=None))[0] == 200, "job kept"
    before = len(_audit_lines())
    status, body = _finalize(app, job, {"image_checked": True})
    assert status == 200, body
    (event,) = [e for e in _audit_lines()[before:] if e.get("job_id") == job]
    assert event["image_check_confirmed"] is True and event["user"] == API_USER and event["channel"] == "extension"


def test_api_champ_absent_pour_une_image_lisible_et_booleen_strict(app: FastAPI) -> None:
    status, _, review = _upload(app, _readable(), filename="photo.jpg")
    assert status == 200 and "unreadable_image" not in review
    assert _finalize(app, review["job_id"], {"image_checked": "true"})[0] == 400, "strict boolean"
    assert _finalize(app, review["job_id"], {"image_checked": True})[0] == 200, "ignored when not asked"


def test_confirmation_ecrite_aussi_au_journal_des_evenements_de_securite(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, tmp_path: Any
) -> None:
    """Passe finale, lot 4 (D-045 point 36): with the security events journal on, the confirmation of an
    image without readable text is also written there, by the server itself; the job's id links it to the
    document audit; nothing of the image."""

    journal = logging.getLogger("test.security_events.image_check")
    journal.handlers.clear()
    journal.propagate = False
    path = tmp_path / "security-events.log"
    handler = logging.FileHandler(path, encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    journal.addHandler(handler)
    journal.setLevel(logging.INFO)
    monkeypatch.setattr(main, "_SECURITY_EVENTS_JOURNAL", journal)
    try:
        _, _, review = _upload(app, _object_photo(), filename="photo.jpg")
        job = review["job_id"]
        assert _finalize(app, job, {"image_checked": True})[0] == 200
        (line,) = [json.loads(text) for text in path.read_text(encoding="utf-8").splitlines()]
        assert {k: line[k] for k in ("event", "user", "request_id", "channel")} == {
            "event": "image_confirmation",
            "user": API_USER,
            "request_id": job,
            "channel": "extension",
        }
    finally:
        journal.removeHandler(handler)
        handler.close()

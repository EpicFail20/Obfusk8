# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
EXT-95: the previews (review and final file) are rendered by a child process.
MuPDF holds Python's global lock while it renders and encodes a page: done in
the application's process, it stopped every other request.
"""

import asyncio
import io
import logging
import time
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pymupdf
import pytest
import uvloop
from fastapi import HTTPException
from PIL import Image

import document_worker
import main
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "id-fictif-alice"


@pytest.fixture(autouse=True)
def _real_child(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)
    yield
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _pdf() -> bytes:
    """A text page and a scanned one, of different sizes."""
    doc = pymupdf.open()
    doc.new_page(width=595, height=842).insert_text((60, 90), "Patient : Camille Martin, texte fictif.", fontsize=11)
    noise = Image.effect_noise((1240, 1754), 40).convert("L")
    buffer = io.BytesIO()
    noise.save(buffer, format="JPEG", quality=70)
    page = doc.new_page(width=420, height=595)
    page.insert_image(page.rect, stream=buffer.getvalue())
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _job(raw: bytes) -> str:
    job_id = uuid.uuid4().hex
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS[job_id] = {
            "kind": "pdf", "raw_pdf": raw, "user_sub": ALICE, "created_at": time.time(), "size_mb": 0.1,
        }  # fmt: skip
    return job_id


def _request() -> Any:
    return _FakeRequest(doc_headers(ALICE))


def _preview(job_id: str, page: int) -> Any:
    loop = uvloop.new_event_loop()
    try:
        return loop.run_until_complete(main.preview_image(job_id, page, _request()))
    finally:
        loop.close()


@pytest.mark.parametrize("page", [0, 1])
def test_apercu_identique_au_rendu_de_mupdf(page: int) -> None:
    """Same pixels and same size as before: the zones, placed from the page's
    size times the zoom, stay where they were."""
    raw = _pdf()
    response = _preview(_job(raw), page)
    assert response.media_type == "image/png"
    shown = Image.open(io.BytesIO(response.body))
    doc = pymupdf.open(stream=raw, filetype="pdf")
    pix = doc[page].get_pixmap(matrix=pymupdf.Matrix(main.PREVIEW_ZOOM, main.PREVIEW_ZOOM))
    assert (shown.format, shown.mode, shown.size) == ("PNG", "RGB", (pix.width, pix.height))
    assert shown.tobytes() == pix.samples
    doc.close()


def test_rien_n_est_rendu_dans_le_processus_de_l_application(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    raw = _pdf()
    job_id = _job(raw)
    final = tmp_path / "final.pdf"
    final.write_bytes(raw)
    here: list[object] = []  # filled in this process only: a child has its own copy
    real_open = pymupdf.open

    def recording_open(*args: Any, **kwargs: Any) -> Any:
        here.append(1)
        return real_open(*args, **kwargs)

    monkeypatch.setattr(pymupdf, "open", recording_open)
    before = sorted(p.name for folder in (main.WORKDIR, Path("/tmp")) for p in folder.iterdir())  # noqa: S108
    assert _preview(job_id, 1).status_code == 200
    assert main._render_page_isolated(str(final), 1) == bytes(_preview(job_id, 1).body)
    assert here == [], "PyMuPDF used in the application's process"
    after = sorted(p.name for folder in (main.WORKDIR, Path("/tmp")) for p in folder.iterdir())  # noqa: S108
    assert after == before, "a preview wrote a file"


def test_page_inexistante_et_document_illisible(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(HTTPException) as missing:
        _preview(_job(_pdf()), 2)
    assert missing.value.status_code == 404
    with caplog.at_level(logging.WARNING), pytest.raises(HTTPException) as broken:
        _preview(_job(b"%PDF-1.7 Camille Martin"), 0)
    assert (broken.value.status_code, broken.value.detail) == (400, main.STRINGS["page_preview_invalid_structure"])
    assert "Camille" not in caplog.text


def test_rendu_bloque_arrete_a_l_echeance(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "PREVIEW_DEADLINE_SECONDS", 0.3)
    monkeypatch.setattr(main, "_render_page", lambda source, page: time.sleep(30))
    started = time.monotonic()
    with pytest.raises(HTTPException) as late:
        main._render_page_isolated(b"", 0)
    assert late.value.status_code == 400 and time.monotonic() - started < 5


def test_la_boucle_sert_pendant_les_apercus(monkeypatch: pytest.MonkeyPatch) -> None:
    """Whatever the time a page takes, the event loop keeps serving."""

    def slow(source: bytes, page: int) -> bytes:
        time.sleep(0.5)
        return b"png"

    monkeypatch.setattr(main, "_render_page", slow)
    job_id = _job(_pdf())

    async def scenario() -> int:
        shown = asyncio.gather(*(main.preview_image(job_id, 0, _request()) for _ in range(2)))
        ticks = 0
        while not shown.done():
            await asyncio.sleep(0.01)
            ticks += 1
        await shown
        return ticks

    loop = uvloop.new_event_loop()
    try:
        assert loop.run_until_complete(scenario()) > 20
    finally:
        loop.close()

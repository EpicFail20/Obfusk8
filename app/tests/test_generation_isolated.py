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
EXT-93 (decision of 2026-12-24): the generation of the final file runs in a
child process, stopped at its deadline, off the document thread; the final
file is the one generated before; any failure gives the review back.
"""

import asyncio
import hashlib
import re
import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pymupdf
import pytest
from fastapi import HTTPException

import document_worker
import main
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "id-fictif-alice"
NAME = "Camille Martin"
CSV = f"nom;note\n{NAME};fictif\n".encode()


def _fake_analyze(text: str, theme: dict[str, Any] | None = None, **kwargs: object) -> list[dict[str, Any]]:
    return [
        {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85} for m in re.finditer(NAME, text)
    ]


@pytest.fixture(autouse=True)
def _flow(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(main, "_analyze_text", _fake_analyze)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _pdf(pages: int = 3) -> bytes:
    doc = pymupdf.open()
    for number in range(pages):
        doc.new_page().insert_text((72, 72), f"Page {number + 1} : {NAME}, compte rendu fictif.")
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _job(raw: bytes, name: str) -> str:
    job_id = uuid.uuid4().hex
    main._detect_document_sync(_FakeRequest(doc_headers(ALICE)), raw, name, "", job_id=job_id, render=False)
    return job_id


def _generate(job_id: str) -> dict[str, Any]:
    out: dict[str, Any] = main._finalize_document_sync(
        _FakeRequest(doc_headers(ALICE)), job_id, "", "[]", "", "json", channel="extension"
    )
    return out


def _pages(path: Any) -> list[str]:
    doc = pymupdf.open(path)
    try:
        return [hashlib.sha256(page.get_pixmap().samples).hexdigest() + page.get_text() for page in doc]
    finally:
        doc.close()


@pytest.mark.parametrize(("name", "kind"), [("f.pdf", "pdf"), ("f.csv", "csv")])
def test_fichier_final_identique_dans_un_processus_fils(monkeypatch: pytest.MonkeyPatch, name: str, kind: str) -> None:
    raw = _pdf() if kind == "pdf" else CSV
    before = _job(raw, name)
    job = dict(main.PENDING_JOBS[before])
    _, here, _ = main._generate_kind(job, before, kind, set(), [], set(), set(), ({}, 0))
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)  # a real child process
    out = _generate(_job(raw, name))
    if kind == "pdf":
        assert _pages(out["output_path"]) == _pages(here)
    else:
        assert out["output_path"].read_bytes() == here.read_bytes()


def test_le_fil_documents_reste_libre_pendant_une_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    job_id = _job(CSV, "f.csv")
    release = threading.Event()
    generate = main._generate_kind

    def slow(*args: Any) -> Any:
        release.wait(30)
        return generate(*args)

    monkeypatch.setattr(main, "_generate_kind", slow)

    async def both() -> tuple[Any, str]:
        generation = asyncio.ensure_future(
            main._run_generation_work(
                main._finalize_document_sync,
                _FakeRequest(doc_headers(ALICE)),
                job_id,
                "",
                "[]",
                "",
                "json",
                "extension",
            )
        )
        free = await asyncio.wait_for(main._run_document_work(lambda: "libre"), timeout=5)
        release.set()
        return await generation, free

    result, free = asyncio.run(both())
    assert free == "libre" and result["kind"] == "csv"


@pytest.mark.parametrize(
    ("failure", "status", "message"),
    [
        (document_worker.WorkTimedOut, 500, "generation_timeout"),
        (document_worker.WorkCrashed, 500, "generation_failed"),
        (RuntimeError, 500, "generation_failed"),
    ],
)
def test_revision_conservee_si_la_generation_echoue(
    monkeypatch: pytest.MonkeyPatch, failure: type[BaseException], status: int, message: str
) -> None:
    job_id = _job(_pdf(), "f.pdf")
    job = main.PENDING_JOBS[job_id]

    def fails(*args: Any, **kwargs: Any) -> Any:
        (main.WORKDIR / f"{job_id}-document-anonymise.pdf").write_bytes(b"partiel")
        raise failure

    monkeypatch.setattr(document_worker, "run_isolated", fails)
    with pytest.raises(HTTPException) as refused:
        _generate(job_id)
    assert refused.value.status_code == status
    assert refused.value.detail == main.STRINGS[message].format(max_seconds=main.MAX_DETECTION_SECONDS)
    assert main.PENDING_JOBS[job_id] is job, "the review is kept"
    assert not list(main.WORKDIR.glob(f"{job_id}-*")), "no partial file left"


def test_revision_conservee_si_le_fils_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    """A refusal raised by the generation itself (corrupt file, 400) keeps the review too."""
    job_id = _job(CSV, "f.csv")

    def refuses(*args: Any) -> Any:
        raise HTTPException(status_code=400, detail=main.STRINGS["csv_finalize_corrupt"])

    monkeypatch.setattr(main, "_generate_kind", refuses)
    with pytest.raises(HTTPException) as refused:
        _generate(job_id)
    assert refused.value.status_code == 400
    assert job_id in main.PENDING_JOBS


def test_generation_arretee_a_l_echeance(monkeypatch: pytest.MonkeyPatch) -> None:
    """A real child that never ends is killed at the deadline; the review stays."""
    job_id = _job(CSV, "f.csv")
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)
    monkeypatch.setattr(main, "MAX_DETECTION_SECONDS", 1)
    monkeypatch.setattr(main, "DETECTION_KILL_MARGIN_SECONDS", 0)
    monkeypatch.setattr(main, "_generate_kind", lambda *args: threading.Event().wait(60))
    with pytest.raises(HTTPException) as refused:
        _generate(job_id)
    assert refused.value.detail == main.STRINGS["generation_timeout"].format(max_seconds=1)
    assert job_id in main.PENDING_JOBS

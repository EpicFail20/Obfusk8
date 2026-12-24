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
EXT-83 (D-084): charts and SmartArt of a DOCX. Removed by default; kept only
when the reviewer says so, with a confirmation the server checks when
something was detected in them; a kept chart carries neither its workbook nor
a link. Checked on the FINAL file, in both accesses. Synthetic data only.
"""

import io
import json
import logging
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from docx import Document
from fastapi import FastAPI, HTTPException, Request

import main
from tests import docx_samples
from tests.doc_headers import doc_headers
from tests.test_documents_api import _app, _audit_lines, _finalize, _upload
from tests.test_main_units import _FakeRequest

NAME = "Zébulon Canari"
CONFIRM = (
    "Cet objet contient des données détectées et ne peut pas être caviardé partiellement. Je confirme le conserver."
)


@pytest.fixture(autouse=True)
def _flow(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    def analyze(text: str, theme: Any = None, **_: object) -> list[dict[str, Any]]:
        return [
            {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85}
            for m in re.finditer(NAME, text)
        ]

    monkeypatch.setattr(main, "_analyze_text", analyze)
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    monkeypatch.setattr(main, "MAX_PENDING_JOBS_PER_USER", 50, raising=False)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


@pytest.fixture
def app() -> FastAPI:
    return _app()


def _docx(header_chart: bool = False) -> bytes:
    """Page 1: a chart without a name; page 2: a SmartArt with a name."""
    document = Document()
    document.add_paragraph("Compte rendu ordinaire")
    docx_samples.add_chart(document, "Effectifs par service", ["Accueil", "Pharmacie"], [12, 7])
    document.add_page_break()
    docx_samples.add_smartart(document, ["Direction", NAME])
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _content(raw: bytes) -> str:
    """Every part of the file, embedded workbooks opened."""
    archive, out = zipfile.ZipFile(io.BytesIO(raw)), []
    for name in archive.namelist():
        data = archive.read(name)
        out.append(name + _content(data) if data[:2] == b"PK" else name + data.decode("utf-8", "replace"))
    return "\n".join(out)


def _final(job_id: str) -> str:
    (path,) = [p for p in main.WORKDIR.rglob(f"{job_id}-*") if p.is_file()]
    return _content(path.read_bytes())


def test_la_source_contient_bien_les_temoins() -> None:
    source = _content(_docx())
    for word in ("Pharmacie", NAME, "ZZCLASSEUR", "xl/workbook.xml", 'TargetMode="External"'):
        assert word in source


def test_objets_montres_avec_texte_page_et_detections(app: FastAPI) -> None:
    status, _, review = _upload(app, _docx(), filename="essai.docx")
    assert status == 200
    chart, smartart = review["objects"]
    assert (chart["kind"], chart["location"], chart["page"], chart["zones"]) == ("chart", "body", 1, [])
    assert chart["text"].split("\n") == ["Effectifs par service", "Effectif", "Accueil", "Pharmacie", "12", "7"]
    assert (smartart["kind"], smartart["page"], smartart["text"]) == ("smartart", 2, f"Direction\n{NAME}")
    (zone,) = smartart["zones"]
    assert smartart["text"][zone["start_utf16"] : zone["end_utf16"]] == NAME
    assert review["zones"] == [], "an object's detection is not a zone to redact"


def test_retires_par_defaut(app: FastAPI) -> None:
    _, _, review = _upload(app, _docx(), filename="essai.docx")
    status, body = _finalize(app, review["job_id"], {})
    assert status == 200
    assert body["removed_objects"] == [
        {"kind": "chart", "location": "body", "page": 1},
        {"kind": "smartart", "location": "body", "page": 2},
    ]
    final = _final(review["job_id"])
    for word in ("Pharmacie", NAME, "ZZ", "word/charts", "word/diagrams", "word/embeddings", "graphicData"):
        assert word not in final, word
    assert "Compte rendu ordinaire" in final


def test_graphique_conserve_sans_classeur_ni_lien(app: FastAPI) -> None:
    _, _, review = _upload(app, _docx(), filename="essai.docx")
    status, body = _finalize(app, review["job_id"], {"kept_objects": [0]})
    assert status == 200, body
    final = _final(review["job_id"])
    assert "word/charts/chart1.xml" in final and "Pharmacie" in final, "what it displays is kept"
    for word in ("ZZ", "embeddings", "externalData", "External", ".xlsx", NAME, "word/diagrams"):
        assert word not in final, word


def test_objet_avec_detection_refuse_sans_confirmation(app: FastAPI) -> None:
    _, _, review = _upload(app, _docx(), filename="essai.docx")
    job = review["job_id"]
    for payload in ({"kept_objects": [1]}, {"kept_objects": [0, 1], "confirmed_objects": [0]}):
        status, body = _finalize(app, job, payload)
        assert (status, body["detail"]) == (400, main.STRINGS["docx_object_confirmation_required"])
    status, _ = _finalize(app, job, {"kept_objects": [1], "confirmed_objects": [1]})
    assert status == 200, "the refusals kept the job"
    final = _final(job)
    assert final.count(NAME) == 2, "data and rendering of the SmartArt"
    assert "word/diagrams/drawing2.xml" in final and "word/charts" not in final


def test_objet_inconnu_refuse(app: FastAPI) -> None:
    _, _, review = _upload(app, _docx(), filename="essai.docx")
    status, body = _finalize(app, review["job_id"], {"kept_objects": [2]})
    assert (status, body["detail"]) == (400, main.STRINGS["docx_object_unknown"])


def test_audit_et_journal_sans_contenu(app: FastAPI, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    journal = logging.getLogger("test.security_events.docx_objects")
    handler = logging.FileHandler(tmp_path / "events.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    journal.handlers, journal.propagate = [handler], False
    journal.setLevel(logging.INFO)
    monkeypatch.setattr(main, "_SECURITY_EVENTS_JOURNAL", journal)
    _, _, review = _upload(app, _docx(), filename="essai.docx")
    _finalize(app, review["job_id"], {"kept_objects": [0, 1], "confirmed_objects": [1]})
    handler.close()
    raw = (tmp_path / "events.log").read_text(encoding="utf-8")
    events = [json.loads(line) for line in raw.splitlines()]
    assert [(e["event"], e["object"], e["detections"]) for e in events] == [
        ("object_kept", "chart", False),
        ("object_kept", "smartart", True),
    ]
    assert all(e["user"] and e["request_id"] == review["job_id"] and e["channel"] == "extension" for e in events)
    audit = [line for line in _audit_lines() if line.get("job_id") == review["job_id"]][-1]
    assert audit["objects_removed"] == 0
    assert audit["objects_kept"] == [
        {"object": "chart", "detections": False},
        {"object": "smartart", "detections": True},
    ]
    for word in (NAME, "Pharmacie", "Effectifs"):
        assert word not in raw and word not in json.dumps(audit, ensure_ascii=False)


def _request() -> Request:
    request: Request = _FakeRequest(doc_headers("alice@exemple.invalid"))
    return request


def test_web_objets_a_retirer_confirmation_et_message_final() -> None:
    page = main._detect_document_sync(_request(), _docx(), "essai.docx", "")
    text = page.body.decode()
    job = re.search(r'name="job_id" value="([0-9a-f]{32})"', text)
    assert job is not None
    assert text.count('class="docx-object-remove"') == 2 and text.count("checked onchange") == 2
    assert "graphique, page 1 (estimée); SmartArt, page 2 (estimée)" in text
    assert text.count(CONFIRM) == 1, "only for the object with a detection"
    assert f'<mark title="PERSON">{NAME}</mark>' in text

    def finalize(kept: str, confirmed: str) -> Any:
        return main._finalize_document_sync(
            _request(), job.group(1), "", "[]", "", "html", kept_object_ids=kept, confirmed_object_ids=confirmed
        )

    with pytest.raises(HTTPException) as refused:
        finalize("1", "")
    assert refused.value.status_code == 400
    assert "Objets retirés du document : graphique, page 1 (estimée)." in finalize("1", "1").body.decode()
    assert NAME in _final(job.group(1))

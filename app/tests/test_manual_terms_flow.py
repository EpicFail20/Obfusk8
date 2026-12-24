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
Terms the reviewer adds to a DOCX or a CSV (D-092), through the document
flow: the occurrences the server returns are exactly those masked in the
FINAL file; an occurrence unchecked stays, a term cancelled masks nothing;
web route and extension route; refusals before the job leaves the queue; a
redaction that cannot be applied keeps the review (500, job back in the
queue); nothing of the term in the logs, the audit or an error message.

The analyzer finds nothing here: every value is one the detection missed.
Synthetic values only.
"""

import csv
import dataclasses
import io
import json
import logging
import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any, cast

import docx
import pytest
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from fastapi import FastAPI, HTTPException, Request

import documents_api
import main
from tests import docx_samples
from tests.doc_headers import doc_headers
from tests.test_documents_api import EXT_ORIGIN, _call, _headers
from tests.test_main_units import _asgi_request as _untyped_asgi_request
from tests.test_main_units import _FakeRequest

ALICE = "id-fictif-alice"
BOB = "id-fictif-bob"
MISSED = "Kélorn Vexit"  # the value the detection missed (no cue, no listed given name, no column label)
NOT_NAME = "MonsieurKélorn Vexit"  # glued to another word: not the term
STRINGS = main.STRINGS
_asgi_request: Any = _untyped_asgi_request  # untyped helper of test_main_units


@pytest.fixture(autouse=True)
def _flow(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[dict[str, Any]]]:
    """Terms enabled, an analyzer that finds nothing, audit events captured."""
    audit: list[dict[str, Any]] = []
    monkeypatch.setattr(main, "ENABLE_MANUAL_TERMS", True)
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kwargs: [])
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    monkeypatch.setattr(main, "_record_audit_event", lambda **fields: audit.append(fields))
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield audit
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _req(user: str = ALICE) -> Request:
    return cast(Request, _FakeRequest(doc_headers(user)))


def _detect(raw: bytes, name: str, render: bool = False) -> tuple[str, str | None]:
    job_id = uuid.uuid4().hex
    response = main._detect_document_sync(_req(), raw, name, "", job_id=job_id, render=render)
    return job_id, bytes(response.body).decode("utf-8") if response is not None else None


def _finalize(job_id: str, terms: str = "", unchecked: str = "", kept: str = "", confirmed: str = "") -> Path:
    response = main._finalize_document_sync(
        _req(),
        job_id,
        "",
        "[]",
        "",
        "json",
        None,
        False,
        kept,
        confirmed,
        manual_term_ids=terms,
        excluded_term_occurrence_ids=unchecked,
    )
    assert response.status_code == 200
    (path,) = main.WORKDIR.glob(f"{job_id}-*-anonymise.*")
    return Path(path)


def _refused(call: Any) -> tuple[int, str]:
    with pytest.raises(HTTPException) as caught:
        call()
    return caught.value.status_code, str(caught.value.detail)


def _bold_split(paragraph: Any, text: str, cut: int) -> None:
    """`text` in two runs, the second in bold: Word splits a word like this."""
    paragraph.add_run(text[:cut])
    paragraph.add_run(text[cut:]).bold = True


def _footnote_docx(document: Any, text: str) -> None:
    """A footnotes part with one note holding `text` (python-docx has no API for notes)."""
    from docx.opc.constants import RELATIONSHIP_TYPE as RT
    from docx.opc.packuri import PackURI
    from docx.opc.part import Part

    w = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
    xml = (
        f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:footnotes xmlns:w="{w}">'
        '<w:footnote w:id="-1" w:type="separator"><w:p><w:r><w:separator/></w:r></w:p></w:footnote>'
        '<w:footnote w:id="0" w:type="continuationSeparator"><w:p><w:r><w:continuationSeparator/></w:r></w:p>'
        f'</w:footnote><w:footnote w:id="1"><w:p><w:r><w:t xml:space="preserve">{text}</w:t></w:r></w:p></w:footnote>'
        "</w:footnotes>"
    )
    part = Part(
        PackURI("/word/footnotes.xml"),
        "application/vnd.openxmlformats-officedocument.wordprocessingml.footnotes+xml",
        xml.encode(),
        document.part.package,
    )
    document.part.relate_to(part, RT.FOOTNOTES)
    run = document.add_paragraph("Renvoi").add_run()
    reference = OxmlElement("w:footnoteReference")
    reference.set(qn("w:id"), "1")
    run._r.append(reference)


def _docx(chart_text: str | None = None) -> bytes:
    """The missed value everywhere a DOCX holds text, in every form."""
    document: Any = docx.Document()
    document.add_paragraph(f"Référence : {MISSED}, revu le 3 mars.")
    _bold_split(document.add_paragraph("Courrier adressé à "), MISSED, 4)
    document.add_paragraph("Rappel : KÉLORN\u202fVEXIT puis kelorn vexit.")  # case, accents, NBSP
    document.add_paragraph("Forme décomposée : Ke\u0301lorn Ve\u200bxit.")  # NFD, zero-width
    document.add_paragraph(f"Qualité, Kélorn2 puis {NOT_NAME} ne sont pas le nom.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Code", MISSED
    document.sections[0].header.paragraphs[0].text = f"Dossier {MISSED}"
    document.sections[0].footer.paragraphs[0].text = f"Page 1 — {MISSED}"
    _footnote_docx(document, f"Note : {MISSED}")
    if chart_text is not None:
        docx_samples.add_chart(document, chart_text, ["A", "B"], [1, 2])
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _docx_text(path: Path) -> str:
    """Every text of the final DOCX: the XML parts themselves, not python-docx's view."""
    import zipfile

    with zipfile.ZipFile(path) as archive:
        return "\n".join(archive.read(name).decode("utf-8") for name in archive.namelist() if name.endswith(".xml"))


def _csv() -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, delimiter=";")
    writer.writerows(
        [
            ["personne", "commentaire"],
            [MISSED, "rien"],
            ["autre", f"vu avec {MISSED.upper()} hier"],
            ["qualité", "Kélorn2"],
        ]
    )
    return out.getvalue().encode("utf-8")


def _gone(final: str) -> bool:
    folded = final.lower()
    return not any(word in folded for word in ("kélorn", "kelorn", "ke\u0301lorn", "vexit", "ve\u200bxit"))


# --- the occurrences shown are the occurrences masked ----------------------------------------


def test_docx_toutes_les_occurrences_partout_absentes_du_fichier_final() -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    # body x5 (one split in two runs, NBSP + capitals, no accents, NFD + zero-width), table, header, footer, note
    assert found["count"] == 9 and found["hidden"] == 0 and found["objects"] == []
    assert len(found["occurrences"]) == 9
    final = _docx_text(_finalize(job_id, found["term_id"]))
    assert _gone(final.replace(NOT_NAME, "").replace("Kélorn2", "")), "every occurrence masked"
    assert "Qualité" in final and "Kélorn2" in final and NOT_NAME in final, "whole words only"


def test_occurrence_decochee_reste_les_autres_masquees() -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    table_cell = next(o for o in found["occurrences"] if o["start"] == 0)
    final = _docx_text(_finalize(job_id, found["term_id"], table_cell["id"]))
    assert final.replace(NOT_NAME, "").count(MISSED) == 1, "the unchecked occurrence only"


def test_terme_annule_rien_masque() -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    main.manual_term_for(job_id, _req(), MISSED)
    final = _docx_text(_finalize(job_id))  # the reviewer cancelled it: the id is not sent
    assert final.count(MISSED) >= 5


def test_meme_selection_deux_fois_meme_terme() -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    first = main.manual_term_for(job_id, _req(), MISSED)
    again = main.manual_term_for(job_id, _req(), MISSED.upper())
    assert again["term_id"] == first["term_id"]
    assert len(main.PENDING_JOBS[job_id]["manual_terms"]) == 1


def test_csv_toutes_les_occurrences_absentes_du_fichier_final() -> None:
    job_id, _ = _detect(_csv(), "f.csv")
    found = main.manual_term_for(job_id, _req(), "kelorn vexit")
    assert found["count"] == 2
    assert {o["block"] for o in found["occurrences"]} == {"1:0", "2:1"}
    final = _finalize(job_id, found["term_id"]).read_text(encoding="utf-8-sig")
    assert _gone(final.replace("Kélorn2", ""))
    assert "qualité" in final and "Kélorn2" in final


def test_positions_utf16_pour_le_navigateur() -> None:
    raw = "personne;commentaire\n😀 Kélorn Vexit;x\n".encode()
    job_id, _ = _detect(raw, "f.csv")
    (occurrence,) = main.manual_term_for(job_id, _req(), MISSED)["occurrences"]
    assert (occurrence["start"], occurrence["end"]) == (2, 14)
    assert (occurrence["start_utf16"], occurrence["end_utf16"]) == (3, 15)


def test_occurrences_au_dela_de_l_apercu_masquees_et_comptees(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_REVIEW_ROWS", 2)
    job_id, _ = _detect(_csv(), "f.csv")
    found = main.manual_term_for(job_id, _req(), MISSED)
    assert (found["count"], found["hidden"], len(found["occurrences"])) == (2, 1, 1)
    final = _finalize(job_id, found["term_id"]).read_text(encoding="utf-8-sig")
    assert MISSED.upper() not in final


# --- charts and SmartArt: the confirmation of EXT-83 -------------------------------------------


def test_terme_dans_un_graphique_conserve_demande_la_confirmation() -> None:
    job_id, _ = _detect(_docx(chart_text=f"Suivi {MISSED}"), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    assert found["objects"] == [0]
    status, detail = _refused(lambda: _finalize(job_id, found["term_id"], kept="0"))
    assert (status, detail) == (400, STRINGS["docx_object_confirmation_required"])
    assert job_id in main.PENDING_JOBS
    _finalize(job_id, found["term_id"], kept="0", confirmed="0")


def test_terme_dans_un_graphique_supprime_par_defaut() -> None:
    job_id, _ = _detect(_docx(chart_text=f"Suivi {MISSED}"), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    final = _docx_text(_finalize(job_id, found["term_id"]))
    assert _gone(final.replace(NOT_NAME, "").replace("Kélorn2", ""))


# --- refusals, before the job leaves the queue -----------------------------------------------


@pytest.mark.parametrize(
    ("term", "key"),
    [
        ("a", "manual_term_too_short"),
        ("  -  ", "manual_term_too_short"),
        ("Personne Absente", "manual_term_not_found"),
        ("x" * 201, "manual_term_too_long"),
    ],
)
def test_recherche_refusee(term: str, key: str) -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    status, detail = _refused(lambda: main.manual_term_for(job_id, _req(), term))
    assert status == 400 and detail == STRINGS[key].format(max_chars=main.MAX_TERM_CHARS)


def test_terme_tres_frequent_jamais_refuse_tout_masque(monkeypatch: pytest.MonkeyPatch) -> None:
    """A name hundreds of times in a long file (D-092): never refused; the first
    MAX_TERM_OCCURRENCES_SHOWN highlighted one by one, every occurrence masked."""
    monkeypatch.setattr(main, "MAX_TERM_OCCURRENCES_SHOWN", 3)
    document: Any = docx.Document()
    for i in range(400):
        document.add_paragraph(f"Visite {i} : {MISSED} revu, puis {MISSED.lower()} rappelé.")
    out = io.BytesIO()
    document.save(out)
    job_id, _ = _detect(out.getvalue(), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    assert (found["count"], len(found["occurrences"]), found["hidden"]) == (800, 3, 797)
    second = found["occurrences"][1]["id"]
    final = _docx_text(_finalize(job_id, found["term_id"], second))
    assert final.lower().count(MISSED.lower()) == 1, "the unchecked one only"
    assert final.count("[MASQUÉ]") == 799


def test_trop_de_termes_refuse(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_MANUAL_TERMS", 1)
    job_id, _ = _detect(_docx(), "f.docx")
    main.manual_term_for(job_id, _req(), MISSED)
    status, detail = _refused(lambda: main.manual_term_for(job_id, _req(), "Référence"))
    assert (status, detail) == (400, STRINGS["too_many_manual_terms"].format(max_terms=1))


def test_pdf_et_image_gardent_le_rectangle() -> None:
    import pymupdf

    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    doc.new_page().insert_text((40, 60), f"Patient {MISSED}")
    job_id, _ = _detect(doc.tobytes(), "f.pdf")
    status, detail = _refused(lambda: main.manual_term_for(job_id, _req(), MISSED))
    assert (status, detail) == (400, STRINGS["manual_terms_not_supported"])
    status, detail = _refused(lambda: _finalize(job_id, "a" * 12))
    assert (status, detail) == (400, STRINGS["manual_terms_not_supported"])


def test_terme_inconnu_a_la_generation_refuse_travail_conserve() -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    status, detail = _refused(lambda: _finalize(job_id, "0123456789ab"))
    assert (status, detail) == (400, STRINGS["manual_term_unknown"])
    assert job_id in main.PENDING_JOBS


def test_le_terme_d_un_autre_utilisateur_introuvable() -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    status, _ = _refused(lambda: main.manual_term_for(job_id, _req(BOB), MISSED))
    assert status == 404
    assert "manual_terms" not in main.PENDING_JOBS[job_id]


# --- a redaction that cannot be applied keeps the review (D-092, 500) ----------------------------


def test_masquage_impossible_500_et_revision_conservee(monkeypatch: pytest.MonkeyPatch) -> None:
    job_id, _ = _detect(_docx(), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    real = main._iter_docx_paragraphs
    monkeypatch.setattr(main, "_iter_docx_paragraphs", lambda document: (real(document)[0][:2], real(document)[1]))
    status, detail = _refused(lambda: _finalize(job_id, found["term_id"]))
    assert (status, detail) == (500, STRINGS["redaction_incomplete"])
    assert job_id in main.PENDING_JOBS, "the job is back in the queue: the review is not lost"
    assert not list(main.WORKDIR.glob(f"{job_id}-*")), "nothing written"
    monkeypatch.setattr(main, "_iter_docx_paragraphs", real)
    assert _gone(_docx_text(_finalize(job_id, found["term_id"])).replace(NOT_NAME, "").replace("Kélorn2", ""))


def test_image_docx_non_appliquee_500_et_revision_conservee(monkeypatch: pytest.MonkeyPatch) -> None:
    """Was a 400 "corrupt file" and the job was lost (the exception was caught as any other)."""
    document: Any = docx.Document()
    document.add_picture(io.BytesIO(_png()))
    out = io.BytesIO()
    document.save(out)
    job_id, _ = _detect(out.getvalue(), "f.docx")
    image = main.PENDING_JOBS[job_id]["review"]["images"][0]["id"]
    monkeypatch.setattr(main, "_apply_docx_image_redactions", lambda document, ids: 0)
    with pytest.raises(HTTPException) as caught:
        main._finalize_document_sync(_req(), job_id, "", "[]", image, "json")
    assert caught.value.status_code == 500
    assert job_id in main.PENDING_JOBS


def _png() -> bytes:
    from PIL import Image

    out = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(out, format="PNG")
    return out.getvalue()


# --- nothing of the term in the logs, the audit or the messages -------------------------------


def test_aucun_terme_dans_les_journaux_ni_l_audit(
    caplog: pytest.LogCaptureFixture, _flow: list[dict[str, Any]]
) -> None:
    caplog.set_level(logging.DEBUG)
    job_id, _ = _detect(_docx(), "f.docx")
    found = main.manual_term_for(job_id, _req(), MISSED)
    _finalize(job_id, found["term_id"])
    for refused in ("Personne Absente", "x" * 300):
        with pytest.raises(HTTPException):
            main.manual_term_for(job_id, _req(), refused)
    logged = "\n".join(record.getMessage() for record in caplog.records)
    assert "Kélorn" not in logged and "Personne Absente" not in logged and "xxxxxxxx" not in logged
    (event,) = [e for e in _flow if e.get("job_id") == job_id]
    assert event["manual_terms"] == 1 and event["manual_term_occurrences"] == 9
    assert MISSED not in json.dumps(event, ensure_ascii=False)


def test_le_terme_disparait_avec_le_travail() -> None:
    """D-015: the occurrences and the index go with the job; the term itself is never kept."""
    job_id, _ = _detect(_docx(), "f.docx")
    main.manual_term_for(job_id, _req(), MISSED)
    job = main.PENDING_JOBS[job_id]
    stored = json.dumps({k: v for k, v in job.items() if k == "manual_terms"}, default=str, ensure_ascii=False)
    assert MISSED not in stored and MISSED.lower() not in stored
    _finalize(job_id, next(iter(job["manual_terms"])))
    assert job_id not in main.PENDING_JOBS


# --- the review page (web) -------------------------------------------------------------------


def test_page_de_revision_outil_et_blocs_identifies() -> None:
    _, page = _detect(_docx(chart_text="Suivi"), "f.docx", render=True)
    assert page is not None
    assert 'id="manual-terms"' in page and "/api/terms/" in page
    assert 'class="doc-block" data-block="0"' in page
    assert 'data-term-only="1"' in page
    assert html_escape(STRINGS["term_images_note"]) in page
    _, page = _detect(_csv(), "f.csv", render=True)
    assert page is not None and 'data-block="1:0"' in page


def html_escape(text: str) -> str:
    import html

    return html.escape(text)


def test_desactive_page_strictement_inchangee_et_route_absente(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "ENABLE_MANUAL_TERMS", False)
    _, page = _detect(_docx(chart_text="Suivi"), "f.docx", render=True)
    assert page is not None
    assert "manual-terms" not in page and "data-block" not in page and "data-term-only" not in page
    job_id, _ = _detect(_docx(), "f.docx")
    assert "term_blocks" not in main.PENDING_JOBS[job_id]
    status, detail = _refused(lambda: _finalize(job_id, "0123456789ab"))
    assert (status, detail) == (400, STRINGS["manual_terms_not_supported"])
    monkeypatch.setattr(main, "GATEWAY_SECRET", "")
    body = json.dumps({"term": MISSED}).encode()
    headers = {"accept": "application/json", "content-type": "application/json", **doc_headers(ALICE)}
    status_off, _, answer, _ = _asgi_request("POST", f"/api/terms/{job_id}", headers, [body], len(body))
    assert (status_off, answer) == (404, b'{"detail":"Not Found"}')


# --- the web route ---------------------------------------------------------------------------


def _web_terms(job_id: str, body: bytes, headers: dict[str, str] | None = None) -> tuple[int, Any]:
    sent = headers if headers is not None else {"content-type": "application/json", **doc_headers(ALICE)}
    status, _, answer, _ = _asgi_request(
        "POST", f"/api/terms/{job_id}", {"accept": "application/json", **sent}, [body], len(body)
    )
    return status, json.loads(answer)


def test_route_web_terme_dans_le_corps(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "GATEWAY_SECRET", "")
    job_id, _ = _detect(_docx(), "f.docx")
    status, found = _web_terms(job_id, json.dumps({"term": MISSED}).encode())
    assert status == 200 and found["count"] == 9


@pytest.mark.parametrize(
    "body", [b"", b"[]", b'{"term": 3}', b'{"term": "x", "regex": true}', "Kélorn".encode(), b"\xff\xfe"]
)
def test_route_web_corps_invalide_400(monkeypatch: pytest.MonkeyPatch, body: bytes) -> None:
    monkeypatch.setattr(main, "GATEWAY_SECRET", "")
    job_id, _ = _detect(_docx(), "f.docx")
    status, answer = _web_terms(job_id, body)
    assert (status, answer["detail"]) == (400, STRINGS["manual_term_invalid"])


def test_route_web_origine_et_type_exiges(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "GATEWAY_SECRET", "")
    job_id, _ = _detect(_docx(), "f.docx")
    body = json.dumps({"term": MISSED}).encode()
    foreign = {"content-type": "application/json", "x-auth-request-user": ALICE, "origin": "https://ailleurs.invalid"}
    assert _web_terms(job_id, body, foreign)[0] == 403
    form = {"content-type": "application/x-www-form-urlencoded", **doc_headers(ALICE)}
    assert _web_terms(job_id, body, form)[0] == 400
    assert "manual_terms" not in main.PENDING_JOBS[job_id]


def test_route_web_corps_au_dela_du_plafond_413(monkeypatch: pytest.MonkeyPatch) -> None:
    """Same cap in the application as at the edge (terms-bodylimit)."""
    monkeypatch.setattr(main, "GATEWAY_SECRET", "")
    headers = {"accept": "application/json", "content-type": "application/json", **doc_headers(ALICE)}
    status, _, _, consumed = _asgi_request("POST", "/api/terms/" + "0" * 32, headers, [b"x" * 1024] * 9, 9 * 1024)
    assert (status, consumed) == (413, 0)


# --- the extension's route -------------------------------------------------------------------


def _api(**overrides: Any) -> FastAPI:
    deps = dataclasses.replace(
        main._documents_api_deps(),
        **{"allowed_origins": frozenset({EXT_ORIGIN}), "allowed_azp": frozenset({"obfusk8-extension"}), **overrides},
    )
    app = FastAPI()
    app.include_router(documents_api.create_router(deps))
    return app


def test_extension_recherche_puis_generation(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_record_audit_event", lambda **fields: None)
    app = _api()
    job_id, _ = _detect(_csv(), "f.csv")
    json_headers = {**_headers(ALICE), "content-type": "application/json"}
    body = json.dumps({"term": MISSED}).encode()
    status, _, raw = _call(app, "POST", f"/api/v1/documents/{job_id}/terms", body, json_headers)
    found = json.loads(raw)
    assert status == 200 and found["count"] == 2
    review_status, _, review = _call(app, "GET", f"/api/v1/documents/{job_id}", headers=_headers(ALICE))
    assert review_status == 200 and json.loads(review)["term_search"] is True
    first = found["occurrences"][0]["id"]
    payload = json.dumps({"manual_terms": [found["term_id"]], "excluded_term_occurrences": [first]}).encode()
    status, _, raw = _call(app, "POST", f"/api/v1/documents/{job_id}/finalize", payload, json_headers)
    assert status == 200 and json.loads(raw)["manually_added"] == 1


def test_extension_route_absente_si_desactive(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "ENABLE_MANUAL_TERMS", False)
    app = _api()
    job_id, _ = _detect(_csv(), "f.csv")
    json_headers = {**_headers(ALICE), "content-type": "application/json"}
    status, _, _ = _call(app, "POST", f"/api/v1/documents/{job_id}/terms", b'{"term": "x1"}', json_headers)
    assert status == 404
    review = json.loads(_call(app, "GET", f"/api/v1/documents/{job_id}", headers=_headers(ALICE))[2])
    assert review["term_search"] is False


@pytest.mark.parametrize("body", [b'{"term": 3}', b'{"term": "ab", "x": 1}', b"[]"])
def test_extension_corps_invalide_400_sans_echo(body: bytes) -> None:
    app = _api()
    job_id, _ = _detect(_csv(), "f.csv")
    json_headers = {**_headers(ALICE), "content-type": "application/json"}
    status, _, raw = _call(app, "POST", f"/api/v1/documents/{job_id}/terms", body, json_headers)
    assert status == 400 and json.loads(raw)["detail"] == STRINGS["documents_api_invalid_request"]


def test_routeur_traefik_dedie_aligne_sur_l_application() -> None:
    """CLAUDE.md §1: its own router (rate limit per user, body cap equal to the application's),
    oidc-auth and the gateway secret, the cookie only (strip-authorization), no error rewriting
    (fetch from the review page, like app-cancel)."""
    from tests.test_documents_api import _compose_labels

    labels = _compose_labels()
    assert labels["traefik.http.routers.app-terms.rule"] == "Host(`${APP_DOMAIN}`) && PathPrefix(`/api/terms/`)"
    chain = labels["traefik.http.routers.app-terms.middlewares"].split(",")
    assert chain == ["strip-authorization", "oidc-auth", "terms-ratelimit", "terms-bodylimit", "gateway-secret@file"]
    assert int(labels["traefik.http.middlewares.terms-bodylimit.buffering.maxRequestBodyBytes"]) == (
        main.MAX_TERMS_BODY_BYTES
    )
    assert labels["traefik.http.middlewares.terms-ratelimit.ratelimit.sourcecriterion.requestheadername"] == (
        "X-Auth-Request-User"
    )

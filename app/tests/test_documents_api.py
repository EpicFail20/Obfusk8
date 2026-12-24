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
Document API of the browser extension (/api/v1/documents, D-068).

The router is played through ASGI with main's real document flow (same
detection, review data, finalization, document thread, quotas, audit); only
the analyzer is replaced by a fake that finds "Camille Martin". What is
proved here: the access token is required everywhere (cookie refused), the
Origin rule, one user can never read, cancel, finalize or download another
user's work, quotas shared with the web interface, limits of size and type,
strict bodies, manual zones effective on the FINAL file, result deleted at
the first download and out of the web download's reach, nothing of a
document in the logs or the audit.
"""

import asyncio
import dataclasses
import io
import json
import logging
import os
import re
import threading
import time
from collections.abc import Iterator, MutableMapping
from pathlib import Path
from typing import Any, cast

import pymupdf
import pytest
import uvloop
from docx import Document as WordDocument
from fastapi import FastAPI, HTTPException, Request
from PIL import Image

import documents_api
import main
import text_api
from tests import fake_secrets
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

ALICE = "id-fictif-alice"
BOB = "id-fictif-bob"
EXT_ORIGIN = "chrome-extension://abcdefghijklmnopabcdefghijklmnop"
OTHER_ORIGIN = "chrome-extension://ponmlkjihgfedcbaponmlkjihgfedcba"
TOKEN = f"Bearer {fake_secrets.JWT_EXTENSION}"
BASE = "/api/v1/documents"
# Synthetic values: a name the fake analyzer finds, a value it misses (a
# false negative the reviewer masks by hand), a file name that must never
# be logged.
NAME = "Camille Martin"
MISSED = "Leurre Zebulon"
FILENAME = "dossier-Camille-Martin.pdf"
STRINGS = main.STRINGS


def _web_request() -> Request:
    """A web-flow request as the routes read it (headers only)."""
    return cast(Request, _FakeRequest(doc_headers(ALICE)))


def _fake_analyze(text: str, theme: dict[str, Any] | None = None, **kwargs: object) -> list[dict[str, Any]]:
    return [
        {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85} for m in re.finditer(NAME, text)
    ]


@pytest.fixture(autouse=True)
def _flow(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(main, "_analyze_text", _fake_analyze)
    monkeypatch.setattr(main, "MAX_PENDING_JOBS", 10)
    monkeypatch.setattr(main, "MAX_PENDING_JOBS_PER_USER", 3, raising=False)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _app(**overrides: Any) -> FastAPI:
    deps = dataclasses.replace(
        main._documents_api_deps(),
        **{"allowed_origins": frozenset({EXT_ORIGIN}), "allowed_azp": frozenset({"obfusk8-extension"}), **overrides},
    )
    app = FastAPI()
    app.include_router(documents_api.create_router(deps))
    return app


@pytest.fixture
def app() -> FastAPI:
    return _app()


def _headers(user: str | None = ALICE, token: bool = True, origin: str | None = EXT_ORIGIN) -> dict[str, str]:
    headers: dict[str, str] = {}
    if user is not None:
        headers["x-auth-request-user"] = user
    if token:
        headers["authorization"] = TOKEN
    if origin is not None:
        headers["origin"] = origin
    return headers


def _call(
    app: FastAPI, method: str, path: str, body: bytes = b"", headers: dict[str, str] | None = None
) -> tuple[int, dict[str, str], bytes]:
    raw_headers = [(k.lower().encode(), v.encode("latin-1")) for k, v in (headers or {}).items()]
    if body:
        raw_headers.append((b"content-length", str(len(body)).encode()))
    path, _, query = path.partition("?")  # a query string may follow the path
    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": query.encode(),
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 443),
    }
    done = {"sent": False}

    async def receive() -> dict[str, Any]:
        if not done["sent"]:
            done["sent"] = True
            return {"type": "http.request", "body": body, "more_body": False}
        await asyncio.sleep(3600)
        return {"type": "http.disconnect"}

    sent: list[MutableMapping[str, Any]] = []

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    loop = uvloop.new_event_loop()
    try:
        loop.run_until_complete(app(scope, receive, send))
    finally:
        loop.close()
    start = next(m for m in sent if m["type"] == "http.response.start")
    response_headers = {k.decode().lower(): v.decode() for k, v in start["headers"]}
    return (
        start["status"],
        response_headers,
        b"".join(m.get("body", b"") for m in sent if m["type"] == "http.response.body"),
    )


def _multipart(
    payload: bytes, filename: str = FILENAME, theme: str | None = None, extra: str | None = None
) -> tuple[bytes, str]:
    boundary = "XDOCBOUNDARYX"
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
        f"Content-Type: application/octet-stream\r\n\r\n".encode()
        + payload
        + b"\r\n"
    ]
    for name, value in (("theme", theme), ("extra", extra)):
        if value is not None:
            parts.append(f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n{value}\r\n'.encode())
    return b"".join(parts) + f"--{boundary}--\r\n".encode(), f"multipart/form-data; boundary={boundary}"


def _upload(app: FastAPI, payload: bytes, user: str = ALICE, **kwargs: Any) -> tuple[int, dict[str, str], Any]:
    headers_kw = {k: kwargs.pop(k) for k in ("token", "origin") if k in kwargs}
    body, content_type = _multipart(payload, **kwargs)
    status, headers, raw = _call(
        app, "POST", BASE, body, {**_headers(user, **headers_kw), "content-type": content_type}
    )
    answer = json.loads(raw)
    if status != 202:  # refused at admission (size, identity, quota, token, origin…)
        return status, headers, answer
    # Passe finale, lot 2: accepted at once, analysed in the background. The tests wait for the end of the
    # analysis on the document thread, then ask for its state as the extension does.
    return _analysed(app, answer["job_id"], user)


def _analysed(app: FastAPI, job_id: str, user: str = ALICE) -> tuple[int, dict[str, str], Any]:
    entry = main.ANALYSES.get(job_id)
    if entry is not None and "future" in entry:
        entry["future"].result(timeout=120)
    status, headers, raw = _call(app, "GET", f"{BASE}/{job_id}", headers=_headers(user))
    return status, headers, json.loads(raw)


def _finalize(app: FastAPI, job_id: str, payload: Any, user: str = ALICE, raw: bytes | None = None) -> tuple[int, Any]:
    body = raw if raw is not None else json.dumps(payload).encode()
    status, _, out = _call(
        app, "POST", f"{BASE}/{job_id}/finalize", body, {**_headers(user), "content-type": "application/json"}
    )
    return status, json.loads(out)


def _pdf(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((50, 80 + 30 * i), line, fontsize=11)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _png_bytes() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (8, 8), (200, 10, 10)).save(buffer, format="PNG")
    return buffer.getvalue()


def _docx(with_image: bool = True) -> bytes:
    document = WordDocument()
    document.add_paragraph(f"Patient : {NAME}")
    document.add_paragraph("")
    document.add_paragraph("Compte rendu fictif 😀 sans nom")
    if with_image:
        document.add_picture(io.BytesIO(_png_bytes()))
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


# Header not a column keyword: the zones come from the analyzer, whose UTF-16 positions are checked (with a single
# recognized header, the whole column is masked since EXT-40, test_limites_faciles.py).
CSV = f"personne,commentaire\n{NAME},rien\n😀 {NAME},fin\n".encode()


def _audit_lines() -> list[dict[str, Any]]:
    path = main.AUDIT_DIR / "audit.log"
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


# --- settings ------------------------------------------------------------------


def test_desactivee_par_defaut_et_routes_absentes() -> None:
    assert documents_api.DocumentsApiSettings.from_env({}).enabled is False
    assert not any(getattr(route, "path", "").startswith(BASE) for route in main.app.routes)


@pytest.mark.parametrize(
    ("env", "message"),
    [
        ({"ENABLE_DOCUMENTS_API": "true"}, "ENABLE_EXTENSION_API"),
        ({"ENABLE_DOCUMENTS_API": "true", "ENABLE_EXTENSION_API": "true"}, "ENABLE_EXTENSION_OIDC"),
        ({"ENABLE_DOCUMENTS_API": "oui"}, "'true' or 'false'"),
    ],
)
def test_configuration_invalide_refusee_au_demarrage(env: dict[str, str], message: str) -> None:
    with pytest.raises(text_api.TextApiConfigError, match=message):
        documents_api.DocumentsApiSettings.from_env(env)


def test_configuration_complete_acceptee() -> None:
    env = {"ENABLE_DOCUMENTS_API": "true", "ENABLE_EXTENSION_API": "true", "ENABLE_EXTENSION_OIDC": "true"}
    assert documents_api.DocumentsApiSettings.from_env(env).enabled is True


# --- access: identity, token (always), Origin ------------------------------------


def test_jeton_exige_partout_cookie_refuse(app: FastAPI) -> None:
    """D-068 point 2: a request without a token (session cookie only) is
    refused on every route, before anything is read."""
    status, _, body = _upload(app, _pdf(["x"]), token=False)
    assert (status, body["detail"]) == (401, STRINGS["text_api_bearer_required"])
    job = "0" * 32
    for method, path in (
        ("GET", f"{BASE}/{job}"),
        ("GET", f"{BASE}/{job}/pages/0"),
        ("GET", f"{BASE}/{job}/images/0"),
        ("GET", f"{BASE}/{job}/result"),
        ("GET", f"{BASE}/{job}/result/pages/0"),
        ("POST", f"{BASE}/{job}/finalize"),
        ("DELETE", f"{BASE}/{job}"),
    ):
        status, headers, raw = _call(app, method, path, headers=_headers(token=False))
        assert status == 401, path
        assert json.loads(raw)["request_id"] == headers["x-request-id"]


@pytest.mark.parametrize(
    "claims", [{"azp": "obfusk8-test-audiences-multiples"}, {}], ids=["autre-client", "sans-client"]
)
def test_jeton_d_un_autre_client_refuse_partout(app: FastAPI, claims: dict[str, object]) -> None:
    """EXT-80, D-077: a token obtained by a client outside EXTENSION_ALLOWED_AZP is refused (403) on every
    route, before anything is read."""
    headers = {**_headers(), "authorization": f"Bearer {fake_secrets.fictitious_jwt(sub='fictif', **claims)}"}
    job = "0" * 32
    for method, path in (("GET", f"{BASE}/{job}"), ("POST", f"{BASE}/{job}/finalize"), ("DELETE", f"{BASE}/{job}")):
        status, _, raw = _call(app, method, path, headers=headers)
        assert (status, json.loads(raw)["detail"]) == (403, STRINGS["text_api_client_refused"]), path


def test_plusieurs_en_tetes_authorization_refuses(app: FastAPI) -> None:
    headers = [("x-auth-request-user", ALICE), ("authorization", TOKEN), ("authorization", TOKEN)]
    status, _, _ = _call_raw_headers(app, "GET", f"{BASE}/{'0' * 32}", headers)
    assert status == 401


def _call_raw_headers(
    app: FastAPI, method: str, path: str, headers: list[tuple[str, str]]
) -> tuple[int, dict[str, str], bytes]:
    """Like _call, with repeated headers."""
    scope_headers = [(k.encode(), v.encode()) for k, v in headers]
    sent: list[MutableMapping[str, Any]] = []

    async def receive() -> dict[str, Any]:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: MutableMapping[str, Any]) -> None:
        sent.append(message)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": method,
        "scheme": "https",
        "path": path,
        "raw_path": path.encode(),
        "query_string": b"",
        "root_path": "",
        "headers": scope_headers,
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 443),
    }
    loop = uvloop.new_event_loop()
    try:
        loop.run_until_complete(app(scope, receive, send))
    finally:
        loop.close()
    start = next(m for m in sent if m["type"] == "http.response.start")
    return start["status"], {}, b""


def test_identite_absente_403(app: FastAPI) -> None:
    status, _, body = _upload(app, _pdf(["x"]), user="")
    assert (status, body["detail"]) == (403, STRINGS["text_api_identity_missing"])


@pytest.mark.parametrize("origin", [None, OTHER_ORIGIN, "https://obfusk8.test.invalid", "null"])
def test_origine_exigee_sur_les_requetes_qui_modifient(app: FastAPI, origin: str | None) -> None:
    status, _, body = _upload(app, _pdf(["x"]), origin=origin)
    assert (status, body["detail"]) == (403, STRINGS["text_api_origin_refused"])
    assert not main.PENDING_JOBS
    status, _, _ = _call(app, "DELETE", f"{BASE}/{'0' * 32}", headers=_headers(origin=origin))
    assert status == 403


def test_get_sans_origine_accepte_mais_origine_etrangere_refusee(app: FastAPI) -> None:
    _, _, review = _upload(app, _pdf([NAME]))
    path = f"{BASE}/{review['job_id']}"
    assert _call(app, "GET", path, headers=_headers(origin=None))[0] == 200
    assert _call(app, "GET", path, headers=_headers(origin=OTHER_ORIGIN))[0] == 403


FIREFOX_ORIGIN = "moz-extension://0b6e3f9a-1c2d-4e5f-8a9b-0c1d2e3f4a5b"


def test_firefox_origine_fixee_acceptee_autre_installation_refusee() -> None:
    # D-074: a pinned Firefox origin is listed like a Chrome one (the token is always required here).
    app = _app(allowed_origins=frozenset({EXT_ORIGIN, FIREFOX_ORIGIN}))
    status, _, review = _upload(app, _pdf([NAME]), origin=FIREFOX_ORIGIN)
    assert status == 200, review
    path = f"{BASE}/{review['job_id']}"
    other = "moz-extension://5a4f3e2d-1c0b-4a9f-8e7d-6c5b4a3f2e1d"
    assert _call(app, "GET", path, headers=_headers(origin=other))[0] == 403
    assert _call(app, "DELETE", path, headers=_headers(origin=other))[0] == 403
    assert _call(app, "GET", path, headers=_headers(origin=FIREFOX_ORIGIN, token=False))[0] == 401
    assert _call(app, "DELETE", path, headers=_headers(origin=FIREFOX_ORIGIN))[0] == 200


# --- review ----------------------------------------------------------------------


def test_pdf_zones_en_unites_de_page_identiques_au_flux_web(app: FastAPI) -> None:
    """Same engine and rules (D-068): the API's zones are the review page's
    clusters, divided by the preview zoom."""
    pdf = _pdf([f"Patient : {NAME}", "Sans nom"])
    status, headers, review = _upload(app, pdf)
    assert status == 200
    assert headers["cache-control"] == "no-store"
    assert review["kind"] == "pdf" and review["zoom"] == main.PREVIEW_ZOOM
    assert review["pages"] == [[595.0, 842.0]]
    (zone,) = review["zones"]
    assert zone["entity_types"] == ["PERSON"] and zone["page"] == 0
    x0, y0, x1, y1 = zone["rect"]
    assert 0 <= x0 < x1 <= 595 and 0 <= y0 < y1 <= 842

    web = main._detect_document_sync(_web_request(), pdf, "f.pdf", "")
    web_job = next(job for job_id, job in main.PENDING_JOBS.items() if job_id != review["job_id"])
    (web_zone,) = web_job["review"]["zones"]
    assert web_zone["rect"] == zone["rect"]
    assert web.status_code == 200
    page = bytes(web.body).decode()
    assert f"left:{x0 * 2:.0f}px" in page


def test_rendu_html_inchange_et_absent_sans_render() -> None:
    raw = _pdf([NAME])
    assert main._detect_document_sync(_web_request(), raw, "f.pdf", "", job_id="a" * 32, render=False) is None
    assert main.PENDING_JOBS["a" * 32]["review"]["zones"]


def test_csv_positions_utf16(app: FastAPI) -> None:
    status, _, review = _upload(app, CSV, filename="f.csv")
    assert status == 200 and review["kind"] == "csv"
    assert review["rows"][2] == [f"😀 {NAME}", "fin"]
    by_block = {zone["block"]: zone for zone in review["zones"]}
    assert (by_block["1:0"]["start"], by_block["1:0"]["start_utf16"]) == (0, 0)
    # The emoji is one code point and two UTF-16 units.
    assert (by_block["2:0"]["start"], by_block["2:0"]["start_utf16"]) == (2, 3)
    assert by_block["2:0"]["end_utf16"] - by_block["2:0"]["start_utf16"] == len(NAME)
    assert by_block["1:0"]["group"] == by_block["2:0"]["group"] != ""


def test_plafond_en_megaoctets_refuse_a_l_entree(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """MAX_PENDING_MB (decision of 2026-12-24): the review under way stays, the new document is refused
    at once with the clear message, never analysed."""
    status, _, review = _upload(app, _pdf([NAME]))
    assert status == 200
    job = main.PENDING_JOBS[review["job_id"]]
    assert job["memory_mb"] > job["size_mb"], "the job counts what it holds, not only its file"
    monkeypatch.setattr(main, "MAX_PENDING_MB", 1)
    status, _, answer = _upload(app, _pdf([NAME]) + b"%" + b"0" * (1024 * 1024), user=BOB)
    assert (status, answer["detail"]) == (503, main.STRINGS["too_many_pending_megabytes"].format(max_mb=1))
    assert _call(app, "GET", f"{BASE}/{review['job_id']}", headers=_headers())[0] == 200


def test_docx_blocs_et_images(app: FastAPI) -> None:
    status, _, review = _upload(app, _docx(), filename="f.docx")
    assert status == 200 and review["kind"] == "docx"
    assert [block["text"] for block in review["blocks"]] == [f"Patient : {NAME}", "Compte rendu fictif 😀 sans nom"]
    (zone,) = review["zones"]
    assert (zone["start"], zone["end"]) == (10, 10 + len(NAME))
    (image,) = review["images"]
    assert image == {"index": 0, "content_type": "image/png", "bytes": len(_png_bytes()), "previewable": True}
    assert review["hidden_images"] == 0  # EXT-94: pictures drawn nowhere, counted, not offered
    status, headers, body = _call(app, "GET", f"{BASE}/{review['job_id']}/images/0", headers=_headers(origin=None))
    assert (status, headers["content-type"], body) == (200, "image/png", _png_bytes())
    assert _call(app, "GET", f"{BASE}/{review['job_id']}/images/1", headers=_headers(origin=None))[0] == 404


def test_apercu_de_page(app: FastAPI) -> None:
    _, _, review = _upload(app, _pdf([NAME]))
    status, headers, body = _call(app, "GET", f"{BASE}/{review['job_id']}/pages/0", headers=_headers(origin=None))
    assert status == 200 and headers["content-type"] == "image/png" and body.startswith(b"\x89PNG")
    assert _call(app, "GET", f"{BASE}/{review['job_id']}/pages/1", headers=_headers(origin=None))[0] == 404


def test_theme_inconnu_422_et_champ_en_trop_400(app: FastAPI) -> None:
    status, _, body = _upload(app, CSV, filename="f.csv", theme="inexistant")
    assert (status, body["detail"]) == (422, STRINGS["documents_api_invalid_theme"])
    status, _, body = _upload(app, CSV, filename="f.csv", extra="x")
    assert (status, body["detail"]) == (400, STRINGS["documents_api_invalid_request"])
    status, _, _ = _call(app, "POST", BASE, b"{}", {**_headers(), "content-type": "application/json"})
    assert status == 400
    assert not main.PENDING_JOBS


def test_theme_connu_transmis(app: FastAPI) -> None:
    theme = next(iter(main.THEMES))
    status, _, review = _upload(app, CSV, filename="f.csv", theme=theme)
    assert (status, review["theme"]) == (200, theme)


def test_taille_et_type_comme_le_web(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    status, _, body = _upload(app, b"\x00\x01binaire inconnu" * 10, filename="f.bin")
    assert status == 400 and body["detail"]
    monkeypatch.setattr(main, "MAX_UPLOAD_MB", 0)
    status, _, body = _upload(app, CSV, filename="f.csv")
    assert status == 413
    assert not main.PENDING_JOBS


# --- isolation between users ----------------------------------------------------------


def test_un_utilisateur_ne_touche_jamais_le_travail_d_un_autre(app: FastAPI) -> None:
    """Bob knows Alice's job id: every route answers exactly as for an
    unknown job, and Alice's job and result are untouched."""
    _, _, review = _upload(app, _pdf([NAME]))
    job_id = review["job_id"]
    unknown = "f" * 32
    for method, suffix in (("GET", ""), ("GET", "/pages/0"), ("DELETE", "")):
        bob = _call(app, method, f"{BASE}/{job_id}{suffix}", headers=_headers(BOB))
        nobody = _call(app, method, f"{BASE}/{unknown}{suffix}", headers=_headers(BOB))
        assert bob[0] == nobody[0] == 404
        assert json.loads(bob[2])["detail"] == json.loads(nobody[2])["detail"]
    assert _finalize(app, job_id, {}, user=BOB)[0] == 404
    assert job_id in main.PENDING_JOBS

    assert _finalize(app, job_id, {})[0] == 200
    for method, suffix in (("GET", "/result"), ("GET", "/result/pages/0"), ("DELETE", "")):
        assert _call(app, method, f"{BASE}/{job_id}{suffix}", headers=_headers(BOB))[0] == 404
    status, _, body = _call(app, "GET", f"{BASE}/{job_id}/result", headers=_headers(origin=None))
    assert status == 200 and body.startswith(b"%PDF")


def test_identifiant_mal_forme_404(app: FastAPI) -> None:
    for job_id in ("abc", "0" * 31 + "G", "../" + "0" * 29):
        assert _call(app, "GET", f"{BASE}/{job_id}", headers=_headers())[0] == 404


# --- quotas shared with the web interface --------------------------------------------------


def test_quota_commun_au_web_et_a_l_extension(app: FastAPI) -> None:
    for _ in range(2):
        main._detect_document_sync(_web_request(), CSV, "f.csv", "")
    assert _upload(app, CSV, filename="f.csv")[0] == 200
    status, headers, body = _upload(app, CSV, filename="f.csv")
    assert status == 429 and int(headers["retry-after"]) > 0
    assert body["detail"] == STRINGS["too_many_pending_jobs_user"].format(count=3)
    assert _upload(app, CSV, filename="f.csv", user=BOB)[0] == 200


def test_annulation_libere_la_place(app: FastAPI) -> None:
    ids = [_upload(app, CSV, filename="f.csv")[2]["job_id"] for _ in range(3)]
    assert _upload(app, CSV, filename="f.csv")[0] == 429
    status, _, raw = _call(app, "DELETE", f"{BASE}/{ids[0]}", headers=_headers())
    assert (status, json.loads(raw)) == (200, {"status": "cancelled"})
    assert _upload(app, CSV, filename="f.csv")[0] == 200
    assert _call(app, "DELETE", f"{BASE}/{ids[0]}", headers=_headers())[0] == 404


# --- finalization, manual zones, result ------------------------------------------------------


def _text_in_rect(pdf: bytes, rect: list[float]) -> str:
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    try:
        text: str = doc[0].get_text("text", clip=pymupdf.Rect(*rect))
        return text
    finally:
        doc.close()


def test_zone_manuelle_effective_sur_le_fichier_final(app: FastAPI) -> None:
    """Lot c on the server side: a zone drawn in page units over a value the
    analyzer missed; in the final file the text under it is gone, the rest
    of the page is still there."""
    pdf = _pdf([f"Patient : {NAME}", f"Code : {MISSED}", "Service fictif"])
    _, _, review = _upload(app, pdf)
    doc = pymupdf.open(stream=pdf, filetype="pdf")
    (hit,) = doc[0].search_for(MISSED)
    doc.close()
    zone = [hit.x0 - 1, hit.y0 - 1, hit.x1 + 1, hit.y1 + 1]
    status, out = _finalize(app, review["job_id"], {"manual_zones": [{"page": 0, "rect": zone}]})
    assert status == 200
    assert out["manually_added"] == 1 and out["entities_found"] == {"MANUEL": 1, "PERSON": 1}
    assert re.fullmatch(rf"caviarde_document_{review['job_id'][:8]}\.pdf", out["filename"])
    status, headers, final = _call(app, "GET", f"{BASE}/{review['job_id']}/result", headers=_headers(origin=None))
    assert status == 200 and headers["content-disposition"].startswith("attachment")
    assert MISSED not in _text_in_rect(final, [0, 0, 595, 842])
    assert NAME not in _text_in_rect(final, [0, 0, 595, 842])
    assert "Service fictif" in _text_in_rect(final, [0, 0, 595, 842])


def test_zone_decochee_conservee(app: FastAPI) -> None:
    _, _, review = _upload(app, _pdf([f"Patient : {NAME}"]))
    (zone,) = review["zones"]
    status, out = _finalize(app, review["job_id"], {"excluded": [zone["id"]]})
    assert (status, out["total_redactions"], out["manually_excluded"]) == (200, 0, 1)
    _, _, final = _call(app, "GET", f"{BASE}/{review['job_id']}/result", headers=_headers(origin=None))
    assert NAME in _text_in_rect(final, [0, 0, 595, 842])


def test_resultat_hors_de_portee_du_telechargement_web_et_efface_au_premier_telechargement(app: FastAPI) -> None:
    _, _, review = _upload(app, _pdf([NAME]))
    job_id = review["job_id"]
    assert _finalize(app, job_id, {})[0] == 200
    assert not list(main.WORKDIR.glob(f"{job_id}-*"))
    # EXT-76: the web route now checks the owner; even the extension's own
    # user does not reach an extension result through it.
    with pytest.raises(HTTPException) as refused:
        main.download(job_id, _web_request())
    assert refused.value.status_code == 404
    (stored,) = (main.WORKDIR / main.EXTENSION_RESULTS_DIRNAME).glob(f"{job_id}-*")
    page = _call(app, "GET", f"{BASE}/{job_id}/result/pages/0", headers=_headers(origin=None))
    assert page[0] == 200 and page[2].startswith(b"\x89PNG")
    assert _call(app, "GET", f"{BASE}/{job_id}/result", headers=_headers(origin=None))[0] == 200
    assert not stored.exists()
    status, _, raw = _call(app, "GET", f"{BASE}/{job_id}/result", headers=_headers(origin=None))
    assert (status, json.loads(raw)["detail"]) == (404, STRINGS["file_not_found_purged"])


def test_effacement_du_resultat_a_tout_moment(app: FastAPI) -> None:
    _, _, review = _upload(app, CSV, filename="f.csv")
    job_id = review["job_id"]
    assert _finalize(app, job_id, {})[0] == 200
    status, _, raw = _call(app, "DELETE", f"{BASE}/{job_id}", headers=_headers())
    assert (status, json.loads(raw)) == (200, {"status": "deleted"})
    assert not list((main.WORKDIR / main.EXTENSION_RESULTS_DIRNAME).glob(f"{job_id}-*"))
    assert _call(app, "GET", f"{BASE}/{job_id}/result", headers=_headers(origin=None))[0] == 404
    assert _call(app, "GET", f"{BASE}/{job_id}/result/pages/0", headers=_headers(origin=None))[0] == 404


def test_docx_image_masquee(app: FastAPI) -> None:
    _, _, review = _upload(app, _docx(), filename="f.docx")
    status, out = _finalize(app, review["job_id"], {"redacted_images": [0]})
    assert status == 200 and out["entities_found"]["IMAGE"] == 1
    _, _, final = _call(app, "GET", f"{BASE}/{review['job_id']}/result", headers=_headers(origin=None))
    document = WordDocument(io.BytesIO(final))
    blobs = [rel.target_part.blob for rel in document.part.rels.values() if "image" in rel.reltype]
    assert blobs and _png_bytes() not in blobs
    assert NAME not in "\n".join(p.text for p in document.paragraphs)


@pytest.mark.parametrize(
    ("payload", "status"),
    [
        ({"manual_zones": [{"page": 0, "rect": [10, 10, 5, 20]}]}, 400),
        ({"manual_zones": [{"page": 0, "rect": [10, 10, 20]}]}, 400),
        ({"manual_zones": [{"page": 3, "rect": [10, 10, 20, 20]}]}, 400),
        ({"manual_zones": [{"page": 0, "rect": [10, 10, 20, 20], "x": 1}]}, 400),
        ({"excluded": ["pas-un-id"]}, 400),
        ({"score_threshold": 0.9}, 400),
        ({"redacted_images": [0]}, 400),
    ],
)
def test_corps_de_finalisation_strict(app: FastAPI, payload: Any, status: int) -> None:
    _, _, review = _upload(app, _pdf([NAME]))
    assert _finalize(app, review["job_id"], payload)[0] == status
    assert review["job_id"] in main.PENDING_JOBS


def test_corps_non_fini_refuse(app: FastAPI) -> None:
    _, _, review = _upload(app, _pdf([NAME]))
    raw = b'{"manual_zones": [{"page": 0, "rect": [1e400, 0, 2, 2]}]}'
    assert _finalize(app, review["job_id"], None, raw=raw)[0] == 400


def test_zones_sur_csv_non_prises_en_charge(app: FastAPI) -> None:
    _, _, review = _upload(app, CSV, filename="f.csv")
    status, body = _finalize(app, review["job_id"], {"manual_zones": [{"page": 0, "rect": [1, 1, 2, 2]}]})
    assert (status, body["detail"]) == (400, STRINGS["documents_api_not_supported"])


def test_plafonds_de_la_revision(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    small = _app(max_manual_zones=1)
    _, _, review = _upload(small, _pdf([NAME]))
    zones = [{"page": 0, "rect": [1, 1, 2, 2]}] * 2
    status, body = _finalize(small, review["job_id"], {"manual_zones": zones})
    assert (status, body["detail"]) == (400, STRINGS["too_many_manual_zones"].format(count=2, max_zones=1))
    big = b'{"excluded": [' + b",".join([b'"aaaaaaaaaaaa"'] * 9000) + b"]}"
    assert len(big) > documents_api.MAX_JSON_BODY_BYTES
    assert _finalize(app, review["job_id"], None, raw=big)[0] == 413
    status, _, _ = _call(
        app, "POST", f"{BASE}/{review['job_id']}/finalize", b"{}", {**_headers(), "content-type": "text/plain"}
    )
    assert status == 400


# --- audit and logs --------------------------------------------------------------------


def test_rien_du_document_dans_les_journaux_ni_l_audit(app: FastAPI, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    before = len(_audit_lines())
    _, _, review = _upload(app, _pdf([f"Patient : {NAME}", MISSED]))
    _finalize(app, review["job_id"], {})
    _, _, second = _upload(app, CSV, filename="f.csv")
    _call(app, "DELETE", f"{BASE}/{second['job_id']}", headers=_headers())
    events = _audit_lines()[before:]
    # The web flow's finalization event has no "event" key (unchanged format).
    assert [(e.get("event", "finalization"), e.get("channel")) for e in events] == [
        ("finalization", "extension"),
        ("cancellation", "extension"),
    ]
    text = caplog.text + json.dumps(events)
    for secret in (NAME, MISSED, FILENAME, "Camille", fake_secrets.JWT_EXTENSION):
        assert secret not in text


def test_erreur_inattendue_500_generique(app: FastAPI, caplog: pytest.LogCaptureFixture) -> None:
    def broken(*args: Any) -> Any:
        raise RuntimeError(f"contenu {NAME}")

    failing = _app(start_analysis=broken)
    status, headers, body = _upload(failing, CSV, filename="f.csv")
    assert (status, body["detail"]) == (500, STRINGS["text_api_internal_error"])
    assert body["request_id"] == headers["x-request-id"]
    assert NAME not in caplog.text


def test_erreur_inattendue_pendant_l_analyse(
    app: FastAPI, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Passe finale, lot 2: an unexpected error of the background analysis is answered once, generic,
    by the state request; nothing of the document in the logs."""

    def broken(*args: Any) -> Any:
        raise RuntimeError(f"contenu {NAME}")

    monkeypatch.setattr(main, "_detect_reserved", broken)
    status, _, body = _upload(app, CSV, filename="f.csv")
    assert (status, body["detail"]) == (500, STRINGS["document_worker_failed"])
    assert NAME not in caplog.text


# --- passe finale, lot 2: analysis in the background ------------------------------------------


def _blocked_analysis(monkeypatch: pytest.MonkeyPatch) -> threading.Event:
    """The analysis waits until the returned event is set (or 30 s), then fails: a slow document."""
    release = threading.Event()

    def slow(*args: Any, **kwargs: Any) -> Any:
        cancel = args[8] if len(args) > 8 else kwargs.get("cancel")
        for _ in range(300):
            if release.is_set() or (cancel is not None and cancel.is_set()):
                break
            time.sleep(0.1)
        if cancel is not None and cancel.is_set():
            raise main.document_worker.WorkCancelled
        raise HTTPException(status_code=400, detail="lent")

    monkeypatch.setattr(main, "_detect_reserved", slow)
    return release


def test_depot_repond_tout_de_suite_puis_etat(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    release = _blocked_analysis(monkeypatch)
    body, content_type = _multipart(CSV, filename="f.csv")
    started = time.monotonic()
    status, _, raw = _call(app, "POST", BASE, body, {**_headers(), "content-type": content_type})
    answer = json.loads(raw)
    assert time.monotonic() - started < 5, "the upload waited for the analysis"
    assert status == 202 and answer["state"] == "analysing" and len(answer["job_id"]) == 32
    job_id = answer["job_id"]
    status, _, raw = _call(app, "GET", f"{BASE}/{job_id}", headers=_headers())
    assert (status, json.loads(raw)) == (200, {"job_id": job_id, "state": "analysing"})
    # Someone else never sees it, nor cancels it.
    assert _call(app, "GET", f"{BASE}/{job_id}", headers=_headers(BOB))[0] == 404
    assert _call(app, "DELETE", f"{BASE}/{job_id}", headers=_headers(BOB))[0] == 404
    release.set()
    main.ANALYSES[job_id]["future"].result(timeout=30)
    # Its refusal is answered once, then the job is unknown.
    status, _, raw = _call(app, "GET", f"{BASE}/{job_id}", headers=_headers())
    assert (status, json.loads(raw)["detail"]) == (400, "lent")
    assert _call(app, "GET", f"{BASE}/{job_id}", headers=_headers())[0] == 404


def test_progression_sur_demande(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """perf/pdf-longs: `?progress=1` adds where the analysis stands; without it, exactly the two fields an
    extension of the previous version checks."""
    release = _blocked_analysis(monkeypatch)
    body, content_type = _multipart(CSV, filename="f.csv")
    _, _, raw = _call(app, "POST", BASE, body, {**_headers(), "content-type": content_type})
    job_id = json.loads(raw)["job_id"]
    try:
        status, _, raw = _call(app, "GET", f"{BASE}/{job_id}?progress=1", headers=_headers())
        assert (status, json.loads(raw)["progress"]) == (200, {"queued": False, "page": 0, "pages": 0})
        main._record_progress(job_id, (34, 80))
        status, _, raw = _call(app, "GET", f"{BASE}/{job_id}?progress=1", headers=_headers())
        assert json.loads(raw) == {
            "job_id": job_id,
            "state": "analysing",
            "progress": {"queued": False, "page": 34, "pages": 80},
        }
        status, _, raw = _call(app, "GET", f"{BASE}/{job_id}", headers=_headers())
        assert json.loads(raw) == {"job_id": job_id, "state": "analysing"}
    finally:
        release.set()
        main.ANALYSES[job_id]["future"].result(timeout=30)


def test_annulation_pendant_l_analyse_libere_la_place(app: FastAPI, monkeypatch: pytest.MonkeyPatch) -> None:
    """The extension's erasures (D-015) delete the job during the analysis: nothing left, place given back."""
    _blocked_analysis(monkeypatch)
    body, content_type = _multipart(CSV, filename="f.csv")
    _, _, raw = _call(app, "POST", BASE, body, {**_headers(), "content-type": content_type})
    job_id = json.loads(raw)["job_id"]
    future = main.ANALYSES[job_id]["future"]
    status, _, raw = _call(app, "DELETE", f"{BASE}/{job_id}", headers=_headers())
    assert (status, json.loads(raw)) == (200, {"status": "cancelled"})
    future.result(timeout=30)
    assert job_id not in main.ANALYSES and job_id not in main.PENDING_JOBS
    assert main._PENDING_RESERVATIONS.get(ALICE, 0) == 0
    assert _call(app, "GET", f"{BASE}/{job_id}", headers=_headers())[0] == 404


def test_reponse_sans_cache_ni_interpretation(app: FastAPI) -> None:
    _, headers, _ = _upload(app, CSV, filename="f.csv")
    assert headers["x-content-type-options"] == "nosniff"
    assert headers["content-security-policy"].startswith("default-src 'none'")


def test_utf16_offsets() -> None:
    assert documents_api.utf16_offsets("😀 ab", 2, 4) == (3, 5)


def test_registre_des_resultats_expire(tmp_path: Path) -> None:
    results = documents_api._Results()
    path = tmp_path / "f"
    path.write_bytes(b"x")
    results.add("a" * 32, documents_api._Result(ALICE, path, "pdf", "f", 0.0))
    assert results.get("a" * 32, ALICE) is None


# --- edge configuration ---------------------------------------------------------------


def _compose_labels() -> dict[str, str]:
    root = Path(os.environ.get("OBFUSK8_REPO", ""))
    compose = root / "docker-compose.yml"
    assert compose.is_file(), "OBFUSK8_REPO must point to the repository (see app/run-tests.sh)"
    labels = re.findall(r'^\s*- "(traefik\.[^="]+)=([^"]*)"', compose.read_text(encoding="utf-8"), re.MULTILINE)
    return dict(labels)


def test_routeurs_traefik_alignes_sur_l_application() -> None:
    """Double cap (CLAUDE.md §1): the edge body caps equal the app's own, and
    the routers keep the token (no strip-authorization) behind oidc-auth."""
    labels = _compose_labels()
    assert int(labels["traefik.http.middlewares.docs-bodylimit.buffering.maxRequestBodyBytes"]) == (
        documents_api.MAX_JSON_BODY_BYTES
    )
    assert int(labels["traefik.http.middlewares.upload-bodylimit.buffering.maxRequestBodyBytes"]) == (
        main.MAX_REQUEST_BODY_BYTES
    )
    for router in ("app-docs-upload", "app-docs"):
        chain = labels[f"traefik.http.routers.{router}.middlewares"].split(",")
        assert chain[0] == "oidc-auth" and chain[-1] == "gateway-secret@file"
        assert "strip-authorization" not in chain
        assert int(labels[f"traefik.http.routers.{router}.priority"]) > int(
            labels["traefik.http.routers.app-text.priority"]
        )
    assert labels["traefik.http.middlewares.docs-ratelimit.ratelimit.sourcecriterion.requestheadername"] == (
        "X-Auth-Request-User"
    )

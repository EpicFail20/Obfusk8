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
EXT-76 (D-069 point 3): /api/download had no owner check (audit 1.18:
"the file is already redacted"). Anyone who knew a job id (Traefik's access
logs, the browser's history, a shared screen) downloaded another user's
redacted document, with what the reviewer chose to leave readable. The
result now belongs to the user who finalized it: anyone else gets exactly
the answer of an unknown id (404), before the file is even looked for.
"""

import re
import time
from collections.abc import Coroutine, Iterator
from typing import Any, cast

import pytest
import uvloop
from fastapi import HTTPException, Request, UploadFile

import main
from tests.web_analysis import detect_review
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest, _SyncUpload

ALICE = "alice@exemple.invalid"
BOB = "bob@exemple.invalid"


def _run(coro: Coroutine[Any, Any, Any]) -> Any:
    loop = uvloop.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


def _req(user: str | None) -> Request:
    headers = doc_headers(user) if user is not None else {}
    return cast(Request, _FakeRequest(headers))


@pytest.fixture(autouse=True)
def _clean(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kwargs: [])
    # The purge threads would outlive the test: the file is removed below.
    monkeypatch.setattr(main, "_schedule_cleanup", lambda path, delay=0: None)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
    yield
    for path in main.WORKDIR.glob("*-anonymise.*"):
        path.unlink(missing_ok=True)
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()


def _finalized_by(user: str) -> str:
    """A CSV finalized by `user` through the web routes; its job id."""
    upload = cast(UploadFile, _SyncUpload("f.csv", b"nom,ville\nJean,Paris\n"))
    review = _run(detect_review(_req(user), file=upload, theme=""))
    match = re.search(r'name="job_id" value="([0-9a-f]{32})"', bytes(review.body).decode("utf-8"))
    assert match
    job_id = match.group(1)
    response = _run(
        main.finalize_document(
            _req(user),
            job_id=job_id,
            excluded_ids="",
            manual_zones="[]",
            redacted_image_ids="",
            response_format="json",
        )
    )
    assert response.status_code == 200
    return job_id


def _download(job_id: str, user: str | None) -> tuple[int, str]:
    try:
        response = main.download(job_id, _req(user))
    except HTTPException as exc:
        return exc.status_code, str(exc.detail)
    return response.status_code, ""


def test_ext76_le_proprietaire_telecharge_son_resultat() -> None:
    job_id = _finalized_by(ALICE)
    assert _download(job_id, ALICE) == (200, "")


def test_ext76_un_autre_utilisateur_recoit_la_reponse_d_un_identifiant_inconnu() -> None:
    """Reproduces EXT-76: before the fix Bob got Alice's file (200)."""
    job_id = _finalized_by(ALICE)
    unknown = "0" * 32
    expected = (404, main.STRINGS["file_not_found_purged"])
    assert _download(unknown, BOB) == expected
    assert _download(job_id, BOB) == expected
    # Bob's attempt destroys nothing: Alice still downloads her result.
    assert _download(job_id, ALICE) == (200, "")


def test_ext76_resultat_sans_proprietaire_connu_refuse() -> None:
    """A file present in the work directory but not finalized by the web flow
    (left by an earlier process, or the extension's results directory) has
    no known owner: refused like an unknown id, never served."""
    job_id = "ab" * 16
    path = main.WORKDIR / f"{job_id}-medical-anonymise.pdf"
    path.write_bytes(b"%PDF-1.4 fictif")
    assert _download(job_id, ALICE) == (404, main.STRINGS["file_not_found_purged"])


def test_ext76_identite_absente_refusee_403() -> None:
    job_id = _finalized_by(ALICE)
    assert _download(job_id, None) == (403, main.STRINGS["identity_missing"])


def test_ext76_proprietaire_oublie_apres_la_duree_de_conservation(monkeypatch: pytest.MonkeyPatch) -> None:
    """The owner registry never outlives the file: past FILE_TTL_SECONDS the
    entry is dropped (and the file purged by its own timer)."""
    job_id = _finalized_by(ALICE)
    later = time.time() + main.FILE_TTL_SECONDS + 1
    monkeypatch.setattr(time, "time", lambda: later)
    assert _download(job_id, ALICE) == (404, main.STRINGS["file_not_found_purged"])
    assert job_id not in main._RESULT_OWNERS

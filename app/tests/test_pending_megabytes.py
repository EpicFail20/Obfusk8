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
MAX_PENDING_MB (decision of 2026-12-24): the documents kept in memory for
review, analyses included, never add up past the cap. A new document is
refused at the entrance (503, clear message); a document already admitted,
under review or put back after a failed generation, is never dropped.
"""

from collections.abc import Iterator

import pytest
from fastapi import HTTPException

import main

ALICE, BOB = "id-fictif-alice", "id-fictif-bob"


@pytest.fixture(autouse=True)
def _empty(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    monkeypatch.setattr(main, "MAX_PENDING_MB", 100)
    monkeypatch.setattr(main, "MAX_PENDING_JOBS_PER_USER", 0)
    with main._PENDING_JOBS_LOCK:
        saved = dict(main.PENDING_JOBS)
        main.PENDING_JOBS.clear()
        main._PENDING_RESERVATIONS.clear()
        main._PENDING_RESERVED_MB.clear()
    yield
    with main._PENDING_JOBS_LOCK:
        main.PENDING_JOBS.clear()
        main.PENDING_JOBS.update(saved)
        main._PENDING_RESERVATIONS.clear()
        main._PENDING_RESERVED_MB.clear()


def _reserve(user: str, size_mb: float) -> None:
    with main._PENDING_JOBS_LOCK:
        main._reserve_pending_place(user, size_mb)


def _release(user: str, size_mb: float) -> None:
    with main._PENDING_JOBS_LOCK:
        main._release_pending_place(user, size_mb)


def test_documents_en_revision_et_analyses_comptes() -> None:
    main.PENDING_JOBS["j1"] = {"user_sub": BOB, "size_mb": 45.0, "created_at": 0.0}
    _reserve(BOB, 45.0)  # an analysis under way
    with pytest.raises(HTTPException) as refused:
        _reserve(ALICE, 10.5)
    assert refused.value.status_code == 503
    assert refused.value.detail == main.STRINGS["too_many_pending_megabytes"].format(max_mb=100)
    _reserve(ALICE, 10.0)  # exactly the cap
    assert main._PENDING_RESERVED_MB == {BOB: 45.0, ALICE: 10.0}


def test_place_rendue_a_la_fin_de_l_analyse() -> None:
    _reserve(BOB, 60.0)
    _reserve(BOB, 30.0)
    _release(BOB, 60.0)
    assert main._PENDING_RESERVED_MB == {BOB: 30.0}
    _reserve(ALICE, 70.0)
    _release(BOB, 30.0)
    _release(ALICE, 70.0)
    assert main._PENDING_RESERVED_MB == {} and main._PENDING_RESERVATIONS == {}


def test_zero_desactive_le_plafond(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_PENDING_MB", 0)
    main.PENDING_JOBS["j1"] = {"user_sub": BOB, "size_mb": 500.0, "created_at": 0.0}
    _reserve(ALICE, 50.0)


def test_une_revision_remise_en_attente_n_est_jamais_refusee() -> None:
    """A generation that fails puts the review back (_requeue_incomplete), even over the cap."""
    main.PENDING_JOBS["j1"] = {"user_sub": BOB, "size_mb": 90.0, "created_at": 0.0}
    job = {"user_sub": ALICE, "size_mb": 50.0, "created_at": 0.0}
    main._requeue_incomplete("j2", job)
    assert main.PENDING_JOBS["j2"] is job


def test_cout_reel_compte_les_detections_pas_seulement_le_fichier() -> None:
    raw = b"x" * (4 * 1024 * 1024)
    detections = [{"id": f"{i:012x}", "page": 0, "entity_type": "PERSON", "page_rect": [0.0, 1.0, 2.0, 3.0]} for i in range(20_000)]
    alone = main._memory_mb({"raw_pdf": raw})
    full = main._memory_mb({"raw_pdf": raw, "detections": detections})
    assert 4.0 <= alone < 4.1
    assert full > alone + 4, "20 000 detections weigh several MB"
    assert main._memory_mb({"a": raw, "b": raw}) == pytest.approx(alone, abs=0.01), "a shared object counts once"


def test_le_cout_reel_d_un_document_en_revision_est_compte() -> None:
    """A job holding far more than its file (memory_mb) blocks the cap by what it holds."""
    main.PENDING_JOBS["j1"] = {"user_sub": BOB, "size_mb": 10.0, "memory_mb": 95.0, "created_at": 0.0}
    with pytest.raises(HTTPException):
        _reserve(ALICE, 6.0)
    _reserve(ALICE, 5.0)


def test_une_analyse_reserve_deux_fois_son_fichier(monkeypatch: pytest.MonkeyPatch) -> None:
    """While its result comes back, the file is held twice (measured): an analysis reserves that."""
    from tests.doc_headers import doc_headers  # noqa: PLC0415
    from tests.test_main_units import _FakeRequest  # noqa: PLC0415

    main.PENDING_JOBS["j1"] = {"user_sub": BOB, "size_mb": 98.5, "created_at": 0.0}
    monkeypatch.setattr(main, "_run_antivirus_scan", lambda *args: None)
    with pytest.raises(HTTPException) as refused:
        main._start_analysis(_FakeRequest(doc_headers(ALICE)), b"x" * (1024 * 1024), "f.csv", "", "a" * 32, False)
    assert refused.value.status_code == 503
    assert "a" * 32 not in main.ANALYSES and main._PENDING_RESERVED_MB == {}

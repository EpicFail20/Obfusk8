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
EXT-75, D-045 point 29 (passe finale, lot 2): a document's processing runs
in a child process killed at the hard deadline or on cancellation; the
document thread is never held beyond it.
"""

import os
import threading
import time

import document_worker
import pytest
from fastapi import HTTPException
from fastapi.responses import HTMLResponse

import main
import metrics

TARGETS = "tests.worker_targets"


@pytest.fixture(autouse=True)
def _real_child_process(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)


def _alive(pid: int) -> bool:
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    # A reaped child is gone; a zombie would still answer: read its state.
    with open(f"/proc/{pid}/stat", encoding="ascii") as stat:
        return stat.read().split()[2] != "Z"


def test_value_returned() -> None:
    assert document_worker.run_isolated(TARGETS, "double", (21,), 10) == 42


def test_runs_in_another_process() -> None:
    assert document_worker.run_isolated(TARGETS, "pid", (), 10) != os.getpid()


def test_hard_deadline_kills_the_child() -> None:
    started = time.monotonic()
    with pytest.raises(document_worker.WorkTimedOut):
        document_worker.run_isolated(TARGETS, "sleep", (60,), 0.5)
    assert time.monotonic() - started < 6, "the parent waited for the child"
    assert not [c for c in __import__("multiprocessing").active_children() if c.is_alive()]


def test_cancellation_kills_the_child() -> None:
    cancel = threading.Event()
    threading.Timer(0.3, cancel.set).start()
    started = time.monotonic()
    with pytest.raises(document_worker.WorkCancelled):
        document_worker.run_isolated(TARGETS, "sleep", (60,), 30, cancel)
    assert time.monotonic() - started < 6


def test_refusal_passed_back_with_its_category() -> None:
    with pytest.raises(HTTPException) as refusal:
        document_worker.run_isolated(TARGETS, "refuse", (), 10)
    assert (refusal.value.status_code, refusal.value.detail) == (413, "trop gros")
    assert refusal.value.headers == {"Retry-After": "5"}
    assert refusal.value.reject_reason == "trop_volumineux"  # type: ignore[attr-defined]


def test_error_reported_by_class_name_only() -> None:
    with pytest.raises(RuntimeError) as error:
        document_worker.run_isolated(TARGETS, "fail", (), 10)
    assert "ValueError" in str(error.value)
    assert "jamais" not in str(error.value), "the child's exception message reached the parent"


def test_child_dying_without_answer() -> None:
    with pytest.raises(document_worker.WorkCrashed):
        document_worker.run_isolated(TARGETS, "die", (), 10)


# --- in the application --------------------------------------------------------------------------


def test_stuck_detection_stopped_at_the_hard_deadline(monkeypatch: pytest.MonkeyPatch) -> None:
    """A detection that never checks the deadline (the EXT-75 case) is stopped anyway: 400 with the PDF
    message, the refusal counted, nothing stored, the pending place given back by the caller."""
    monkeypatch.setattr(main, "MAX_DETECTION_SECONDS", 1)
    monkeypatch.setattr(main, "DETECTION_KILL_MARGIN_SECONDS", 0)
    monkeypatch.setattr(main, "_detect_compute", lambda *args: time.sleep(120))
    rejected = metrics.DOCUMENTS_REJECTED.labels(reason="trop_volumineux")
    before = rejected._value.get()
    started = time.monotonic()
    with pytest.raises(HTTPException) as refusal:
        main._detect_reserved(b"%PDF-", "pdf", "", "hash", "id-fictif", 0.1, "a" * 32)
    assert time.monotonic() - started < 8
    assert refusal.value.status_code == 400
    assert refusal.value.detail == main.STRINGS["pdf_detection_timeout"].format(max_seconds=1)
    assert rejected._value.get() == before + 1
    assert "a" * 32 not in main.PENDING_JOBS


def test_job_stored_by_the_parent(monkeypatch: pytest.MonkeyPatch) -> None:
    """The handlers store the job in the CHILD's memory: it is handed back and stored here."""

    def compute(
        raw: bytes, kind: str, theme: str, filename_hash: str, user_sub: str, size_mb: float, job_id: str, render: bool
    ) -> HTMLResponse | None:
        with main._PENDING_JOBS_LOCK:
            main.PENDING_JOBS[job_id] = {"kind": kind, "user_sub": user_sub, "created_at": time.time()}
        return HTMLResponse("<p>révision</p>") if render else None

    monkeypatch.setattr(main, "_detect_compute", compute)
    job_id = "b" * 32
    try:
        response = main._detect_reserved(b"x", "csv", "", "hash", "id-fictif", 0.1, job_id)
        assert bytes(response.body).decode() == "<p>révision</p>"
        assert main.PENDING_JOBS[job_id]["user_sub"] == "id-fictif"
    finally:
        main.PENDING_JOBS.pop(job_id, None)

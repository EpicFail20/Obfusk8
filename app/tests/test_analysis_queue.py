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
"""perf/pdf-longs: the analyses wait for their turn off the document thread
(MAX_CONCURRENT_ANALYSES, one per agent), and report their progress
(page X of Y) from the child process to the waiting page and the API."""

import threading
import time
from collections.abc import Iterator
from typing import Any

import pymupdf
import pytest

import document_worker
import main
from tests.doc_headers import doc_headers
from tests.test_main_units import _FakeRequest

TARGETS = "tests.worker_targets"
ALICE, BOB = "id-fictif-alice", "id-fictif-bob"


@pytest.fixture(autouse=True)
def _clean_turns() -> Iterator[None]:
    yield
    with main._ANALYSIS_TURNS:
        main._ANALYSING_USERS.clear()
        main._WAITING_ANALYSES.clear()
        main._LAST_TURNS.clear()
    with main._PENDING_JOBS_LOCK:
        main.ANALYSES.clear()


# --- progress from the child ----------------------------------------------------------------------


def test_child_reports_progress_before_its_answer(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)
    seen: list[Any] = []
    assert document_worker.run_isolated(TARGETS, "report", (3,), 10, progress=seen.append) == "fini"
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_progress_without_callback_is_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)
    assert document_worker.run_isolated(TARGETS, "report", (2,), 10) == "fini"


def test_deadline_applies_to_a_child_reporting_without_pause(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(document_worker, "INLINE_FOR_TESTS", False)
    started = time.monotonic()
    with pytest.raises(document_worker.WorkTimedOut):
        document_worker.run_isolated(TARGETS, "report_forever", (), 0.5, progress=lambda value: None)
    assert time.monotonic() - started < 6


def test_inline_mode_hands_the_progress_to_the_caller() -> None:
    seen: list[Any] = []
    assert document_worker.run_isolated(TARGETS, "report", (2,), 10, progress=seen.append) == "fini"
    assert seen == [(1, 2), (2, 2)]
    document_worker.report_progress((9, 9))  # outside a call: nothing to report to
    assert seen == [(1, 2), (2, 2)]


def test_detect_pdf_reports_every_page(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_analyze_text", lambda text, theme=None, **kwargs: [])
    doc = pymupdf.open()
    for i in range(3):
        doc.new_page().insert_text((50, 50), f"Page fictive {i}")
    seen: list[Any] = []
    monkeypatch.setattr(document_worker, "_inline_progress", seen.append)
    main._detect_pdf(doc)
    assert seen == [(1, 3), (2, 3), (3, 3)]


def test_recorded_progress_is_checked() -> None:
    with main._PENDING_JOBS_LOCK:
        main.ANALYSES["j"] = {"user_sub": ALICE, "state": "analysing"}
    for wrong in ((1,), (1, 2, 3), ("1", 2), (-1, 2), (True, 2), [1, 2], None):
        main._record_progress("j", wrong)
        assert "progress" not in main.ANALYSES["j"]
    main._record_progress("j", (4, 80))
    assert main.ANALYSES["j"]["progress"] == (4, 80)
    main._record_progress("inconnu", (1, 2))  # a finished analysis: nothing kept


# --- turns ------------------------------------------------------------------------------------------


_CANCELS: list[threading.Event] = []


@pytest.fixture(autouse=True)
def _no_waiter_left() -> Iterator[None]:
    """A waiter left by a failed test is cancelled: it would take a later test's turn."""
    yield
    for cancel in _CANCELS:
        cancel.set()
    _CANCELS.clear()


def _waiter(job_id: str, user: str, cancel: threading.Event, outcome: list[Any]) -> threading.Thread:
    def run() -> None:
        try:
            outcome.append(main._wait_analysis_turn(job_id, user, cancel))
        except document_worker.WorkCancelled:
            outcome.append("annulé")

    _CANCELS.append(cancel)
    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread


def test_one_turn_per_agent_and_queued_flag(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 2)
    with main._PENDING_JOBS_LOCK:
        main.ANALYSES.update({"a2": {"user_sub": ALICE}, "b1": {"user_sub": BOB}})
    assert main._wait_analysis_turn("a1", ALICE, threading.Event()) is True
    second: list[Any] = []
    thread = _waiter("a2", ALICE, threading.Event(), second)
    thread.join(1.0)
    assert second == [] and main.ANALYSES["a2"]["queued"] is True, "an agent's second analysis must wait"
    # Another agent gets the second turn at once.
    assert main._wait_analysis_turn("b1", BOB, threading.Event()) is True
    assert main.ANALYSES["b1"]["queued"] is False
    main._end_analysis_turn(ALICE)
    thread.join(5)
    assert second == [True] and main.ANALYSES["a2"]["queued"] is False


def test_global_cap(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 1)
    assert main._wait_analysis_turn("a1", ALICE, threading.Event())
    outcome: list[Any] = []
    thread = _waiter("b1", BOB, threading.Event(), outcome)
    thread.join(1.0)
    assert outcome == []
    main._end_analysis_turn(ALICE)
    thread.join(5)
    assert outcome == [True]


def test_cancelled_while_waiting(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 1)
    main._wait_analysis_turn("a1", ALICE, threading.Event())
    cancel = threading.Event()
    outcome: list[Any] = []
    thread = _waiter("b1", BOB, cancel, outcome)
    thread.join(0.6)
    cancel.set()
    thread.join(5)
    assert outcome == ["annulé"]
    assert {ALICE} == main._ANALYSING_USERS
    assert main._WAITING_ANALYSES == [] and BOB not in main._LAST_TURNS


@pytest.mark.parametrize("round_", range(10))
def test_freed_turn_goes_to_the_agent_not_served(monkeypatch: pytest.MonkeyPatch, round_: int) -> None:
    """Equity (decision of 2026-12-24): Alice's second document arrived before
    Bob's, yet the turn Alice frees goes to Bob, whose agent has not been
    served. Ten rounds: before the queue, the two waiters raced for it."""
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 1)
    assert main._wait_analysis_turn("a1", ALICE, threading.Event())
    alice: list[Any] = []
    bob: list[Any] = []
    alice_thread = _waiter("a2", ALICE, threading.Event(), alice)
    alice_thread.join(0.2)
    bob_thread = _waiter("b1", BOB, threading.Event(), bob)
    bob_thread.join(0.2)
    main._end_analysis_turn(ALICE)
    bob_thread.join(5)
    alice_thread.join(0.6)
    assert (bob, alice) == ([True], []), "Alice took a second turn while Bob waited"
    main._end_analysis_turn(BOB)
    alice_thread.join(5)
    assert alice == [True]


def test_two_agents_one_place_each_while_the_other_waits(monkeypatch: pytest.MonkeyPatch) -> None:
    """Two places, Alice sends three documents, then Bob one: Bob starts at
    once, and Alice never holds both places."""
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 2)
    outcomes: list[Any] = []
    threads = [_waiter(f"a{i}", ALICE, threading.Event(), outcomes) for i in range(3)]
    for thread in threads:
        thread.join(0.3)
    assert outcomes == [True], "one of Alice's documents runs, the others wait"
    assert main._wait_analysis_turn("b1", BOB, threading.Event()) is True
    assert {ALICE, BOB} == main._ANALYSING_USERS
    for _ in range(2):
        main._end_analysis_turn(ALICE)
        for thread in threads:
            thread.join(0.3)
        assert {ALICE, BOB} == main._ANALYSING_USERS
    main._end_analysis_turn(ALICE)
    main._end_analysis_turn(BOB)
    assert outcomes == [True, True, True]
    assert main._WAITING_ANALYSES == [] and main._LAST_TURNS == {}, "nothing kept once idle"


def test_cancelled_before_waiting() -> None:
    cancel = threading.Event()
    cancel.set()
    with pytest.raises(document_worker.WorkCancelled):
        main._wait_analysis_turn("a1", ALICE, cancel)
    assert not main._ANALYSING_USERS


def test_long_analysis_leaves_the_document_thread_free(monkeypatch: pytest.MonkeyPatch) -> None:
    """A long analysis waits on its own thread: a preview or a finalization of
    another agent (document thread) is served meanwhile."""
    release = threading.Event()

    def slow(*args: Any, **kwargs: Any) -> None:
        release.wait(30)

    monkeypatch.setattr(main, "_detect_reserved", slow)
    monkeypatch.setattr(main, "_run_antivirus_scan", lambda *args: None)
    request = _FakeRequest(doc_headers(ALICE))
    main._start_analysis(request, b"a;b\n1;2\n", "f.csv", "", "c" * 32, render=False)
    try:
        assert main._DOCUMENT_EXECUTOR.submit(lambda: "libre").result(timeout=5) == "libre"
    finally:
        release.set()
        main.ANALYSES["c" * 32]["future"].result(timeout=30)


def test_turn_released_after_the_analysis(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "_detect_reserved", lambda *args, **kwargs: None)
    monkeypatch.setattr(main, "_run_antivirus_scan", lambda *args: None)
    main._start_analysis(_FakeRequest(doc_headers(ALICE)), b"a;b\n", "f.csv", "", "d" * 32, render=False)
    with main._PENDING_JOBS_LOCK:
        future = main.ANALYSES.get("d" * 32, {}).get("future")
    if future is not None:
        future.result(timeout=30)
    assert not main._ANALYSING_USERS


# --- waiting page -----------------------------------------------------------------------------------


def test_waiting_page_shows_the_page_and_the_queue() -> None:
    body = bytes(main._waiting_page("e" * 32, entry={"progress": (34, 80)}).body).decode()
    assert main.STRINGS["analysis_progress_text"].format(page=34, pages=80) in body
    assert 'value="34" max="80"' in body
    body = bytes(main._waiting_page("e" * 32, entry={"queued": True}).body).decode()
    assert main.html.escape(main.STRINGS["analysis_queued_text"]) in body
    body = bytes(main._waiting_page("e" * 32).body).decode()
    assert "<progress aria-label" in body and "max=" not in body


def test_queue_never_empty_does_not_hold_a_document_for_ever(monkeypatch: pytest.MonkeyPatch) -> None:
    """EXT-96: one place, and a new agent arriving at every freed turn, so the
    queue never empties. Alice, already served once, waits with a second
    document: the new agents go first (equity) until her document is overdue,
    then it is served before any of them."""
    clock = [1000.0]
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 1)
    monkeypatch.setattr(main.time, "monotonic", lambda: clock[0])
    main._LAST_TURNS[ALICE] = 1
    main._WAITING_ANALYSES.append(main._WaitingAnalysis("a2", ALICE, clock[0]))
    served: list[tuple[str, float]] = []
    for number in range(200):
        main._WAITING_ANALYSES.append(main._WaitingAnalysis(f"n{number}", f"nouvel-agent-{number}", clock[0]))
        job = main._next_analysis()
        assert job is not None
        served.append((job, clock[0] - 1000.0))
        main._WAITING_ANALYSES[:] = [w for w in main._WAITING_ANALYSES if w.job_id != job]
        clock[0] += 5.0
    waited = dict(served).get("a2")
    assert waited is not None, "Alice's document waits for ever"
    assert served[0][0] == "n0", "equity kept: a new agent goes before an agent already served"
    assert main.OVERDUE_ANALYSIS_SECONDS <= waited <= main.OVERDUE_ANALYSIS_SECONDS + 5.0


def test_overdue_documents_keep_one_analysis_per_agent(monkeypatch: pytest.MonkeyPatch) -> None:
    """EXT-96: overdue or not, an agent never has two analyses running; the
    oldest overdue document of another agent goes instead."""
    monkeypatch.setattr(main, "MAX_CONCURRENT_ANALYSES", 2)
    long_ago = main.time.monotonic() - 10 * main.OVERDUE_ANALYSIS_SECONDS
    main._ANALYSING_USERS.add(ALICE)
    main._WAITING_ANALYSES.extend(
        [
            main._WaitingAnalysis("a2", ALICE, long_ago),
            main._WaitingAnalysis("b1", BOB, long_ago + 1),
            main._WaitingAnalysis("c1", "id-fictif-carole", main.time.monotonic()),
        ]
    )
    assert main._next_analysis() == "b1"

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
EXT-75, D-045 point 29 (passe finale, lot 2): a document's processing in a
CHILD PROCESS that can be stopped, so that its time limit is really applied.

Until now detection ran on the document thread (D-019) and its deadline was
cooperative (MAX_DETECTION_SECONDS checked between pages): the PDF zone
localization and grouping never checked it, and a long dense PDF held the
thread, hence every other document, for minutes. A Python thread cannot be
killed; a process can.

- One child per document, created by the "forkserver" start method: the
  server process is a clean, single-threaded copy of the application (main
  preloaded), so forking it is safe for PyMuPDF (whose documentation advises
  processes, never threads), and cheap (copy-on-write). Never "fork" from the
  application itself: it has threads (event loop, document thread), and a
  lock held by one of them at fork time would stay locked in the child.
  The tests use "fork" (DOCUMENT_WORKER_START), so that the child sees their
  substitutions.
- The parent (the document thread) waits for the child's answer until the
  hard deadline or a cancellation, then KILLS the child (SIGKILL): nothing of
  it survives, its memory (the original document) goes with it.
- The answer is a picklable value; an HTTPException of the child (refusal
  with its translated message) is passed back as such.
- Nothing of the document is ever logged here: kinds and durations only.
- perf/pdf-longs: the child may report its progress (report_progress, a
  picklable value such as (page, pages)) on the same pipe, before its answer;
  the parent hands each report to the `progress` callback of run_isolated.
"""

from __future__ import annotations

import importlib
import logging
import multiprocessing
import os
import threading
import time
from collections.abc import Callable
from multiprocessing.connection import Connection
from typing import Any

from fastapi import HTTPException

log = logging.getLogger("anonymiseur.document_worker")

START_METHOD = os.environ.get("DOCUMENT_WORKER_START", "forkserver")
_START_METHODS = ("forkserver", "fork", "spawn")
if START_METHOD not in _START_METHODS:
    raise RuntimeError(f"DOCUMENT_WORKER_START must be one of {_START_METHODS}")
_CONTEXT: Any = multiprocessing.get_context(START_METHOD)  # its Process/Pipe: typeshed types BaseContext without them
if START_METHOD == "forkserver":
    # The server imports the application once; each child is a fork of it.
    _CONTEXT.set_forkserver_preload(["main"])

# Tests only (set by app/tests/conftest.py, never by the environment: the
# application cannot turn the isolation off): run the function in the calling
# process, so that the tests observing what the detection does (values read,
# OCR calls) see it. The child process itself is tested by
# tests/test_document_child_process.py, which sets it back to False.
INLINE_FOR_TESTS = False

# How often the parent looks at the child, the deadline and the cancellation.
_POLL_SECONDS = 0.1
# Time given to a killed child to be reaped.
_REAP_SECONDS = 5


# The child's end of the pipe, set in the child only (report_progress), and in
# INLINE_FOR_TESTS mode the caller's progress callback.
_progress_connection: Connection | None = None
_inline_progress: Callable[[Any], None] | None = None


def report_progress(value: Any) -> None:
    """Reports the work's progress to the parent (perf/pdf-longs). Does
    nothing outside a child of run_isolated."""
    if _progress_connection is not None:
        _progress_connection.send(("progress", value))
    elif _inline_progress is not None:
        _inline_progress(value)


def _answer_of(
    receiver: Connection,
    process: Any,
    deadline: float,
    cancel: threading.Event | None,
    progress: Callable[[Any], None] | None,
) -> tuple[str, Any]:
    """Waits for the child's answer, handing its progress reports to
    `progress`, until the deadline (time.monotonic) or the cancellation."""
    while True:
        if receiver.poll(_POLL_SECONDS):
            try:
                outcome, payload = receiver.recv()
            except EOFError:
                raise WorkCrashed from None
            if outcome != "progress":
                return outcome, payload
            if progress is not None:
                progress(payload)
            # No `continue`: a child reporting without pause must still meet its deadline and cancellation.
        if cancel is not None and cancel.is_set():
            raise WorkCancelled
        if time.monotonic() > deadline:
            raise WorkTimedOut
        if not process.is_alive() and not receiver.poll(0):
            raise WorkCrashed


class WorkTimedOut(Exception):
    """The child did not answer before the hard deadline: killed."""


class WorkCancelled(Exception):
    """Cancelled while running (the user cancelled, or erased everything): killed."""


class WorkCrashed(Exception):
    """The child ended without answering (killed by the system, out of memory…)."""


def _child(connection: Connection, module: str, function: str, args: tuple[Any, ...]) -> None:
    """Runs module.function(*args) in the child and sends ("ok", value),
    ("http", (status, detail, headers)) or ("error", exception class name),
    after any ("progress", value) the function reported."""
    global _progress_connection  # noqa: PLW0603 - the child's own pipe end, set once
    _progress_connection = connection
    try:
        value = getattr(importlib.import_module(module), function)(*args)
        connection.send(("ok", value))
    except HTTPException as exc:
        # The rejection category (main._reject) travels with it: the parent counts it (the child's metrics die with it).
        reason = getattr(exc, "reject_reason", None)
        connection.send(("http", (exc.status_code, exc.detail, dict(exc.headers or {}), reason)))
    except BaseException as exc:  # noqa: BLE001 - reported to the parent by class name only, never its message
        connection.send(("error", type(exc).__name__))
    finally:
        connection.close()


def run_isolated(
    module: str,
    function: str,
    args: tuple[Any, ...],
    deadline_seconds: float,
    cancel: threading.Event | None = None,
    *,
    progress: Callable[[Any], None] | None = None,
) -> Any:
    """Calls module.function(*args) in a child process and returns its value.
    Raises the child's HTTPException, WorkTimedOut, WorkCancelled or
    WorkCrashed; the child is always gone when this returns. `progress`
    receives each value the child reports (report_progress)."""
    if INLINE_FOR_TESTS:
        global _inline_progress  # noqa: PLW0603 - tests only, one call at a time
        _inline_progress = progress
        try:
            return getattr(importlib.import_module(module), function)(*args)
        finally:
            _inline_progress = None
    receiver, sender = _CONTEXT.Pipe(duplex=False)
    process = _CONTEXT.Process(target=_child, args=(sender, module, function, args), daemon=True)
    started = time.monotonic()
    process.start()
    sender.close()  # the parent keeps the receiving end only: EOF if the child dies
    try:
        outcome, payload = _answer_of(receiver, process, started + deadline_seconds, cancel, progress)
    finally:
        if process.is_alive():
            process.kill()
        process.join(_REAP_SECONDS)
        receiver.close()
        log.info(
            "Traitement isolé %s : %.1f s, code de sortie %s", function, time.monotonic() - started, process.exitcode
        )
    if outcome == "http":
        status, detail, headers, reason = payload
        refusal = HTTPException(status_code=status, detail=detail, headers=headers or None)
        refusal.reject_reason = reason  # type: ignore[attr-defined]
        raise refusal
    if outcome == "error":
        raise RuntimeError(f"child process failed: {payload}")
    return payload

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
"""Passe finale, lot 2: the web upload answers a waiting page at once and the
analysis runs in the background. The tests of the review flow go through it
as the browser does: upload, end of the analysis on the document thread,
then the state request, which gives the review page (or raises the refusal,
exactly what /api/detect raised before)."""

import asyncio
import re
from typing import Any

import main

_STATE_URL = re.compile(r"/api/analysis/([0-9a-f]{32})")


async def detect_review(request: Any, file: Any, theme: str = "") -> Any:
    waiting = await main.detect_document(request, file=file, theme=theme)
    found = _STATE_URL.search(bytes(waiting.body).decode("utf-8"))
    assert found is not None, "no state URL in the waiting page"
    job_id = found.group(1)
    entry = main.ANALYSES.get(job_id)
    if entry is not None and "future" in entry:
        # Awaited, never blocked on: the event loop keeps serving meanwhile (EXT-07).
        await asyncio.wait_for(asyncio.wrap_future(entry["future"]), timeout=120)
    return await main.analysis_state(job_id, request)

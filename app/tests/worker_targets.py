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
"""Functions run in the document child process by test_document_child_process.py."""

import os
import time

from fastapi import HTTPException


def double(value: int) -> int:
    return value * 2


def sleep(seconds: float) -> str:
    time.sleep(seconds)
    return "réveillé"


def refuse() -> None:
    refusal = HTTPException(status_code=413, detail="trop gros", headers={"Retry-After": "5"})
    refusal.reject_reason = "trop_volumineux"  # type: ignore[attr-defined]
    raise refusal


def fail() -> None:
    raise ValueError("message qui ne doit jamais sortir du fils")


def die() -> None:
    os._exit(3)


def pid() -> int:
    return os.getpid()

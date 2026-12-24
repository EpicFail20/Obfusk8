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
Security events of the browser extension (D-045 point 36, extension D-027
point 2; passe finale, lot 4). Human decision of principle of 2026-12-20:
a journal of the events where a control of the extension was bypassed or
disabled; the DPO sets its terms (retention, access, information of the
agents): RETENTION AND ACCESS ARE SETTINGS, their defaults marked "to be set
by the DPO".

POST /api/v1/events, sent by the extension's service worker: the extension's
own token required (whatever EXTENSION_REQUIRE_BEARER says), its client
checked (D-077), the extension's Origin required, a tiny strict JSON body.

Written to a DEDICATED journal (AUDIT_DIR/security-events.log, separate from
the document audit), one JSON line per event: server time, the agent's
identity (sub), the event's type (closed list), the site's HOST only (never a
path, a query, a text, a length or a file name), the enforcement mode, the
client of the token and the request id. Rotated every night; the files older
than SECURITY_EVENTS_RETENTION_DAYS are deleted.

Disabled by default (ENABLE_SECURITY_EVENTS=false): the route does not exist.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
import uuid
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from logging.handlers import TimedRotatingFileHandler
from pathlib import Path
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from text_api import (
    REQUEST_ID_HEADER,
    TextApiConfigError,
    _env_bool,
    bearer_present,
    has_identity,
    origin_allowed,
    token_client,
)

log = logging.getLogger("anonymiseur.security_events")

PATH = "/api/v1/events"
JOURNAL_FILENAME = "security-events.log"

# The events (closed list, D-045 point 36). Sent by the extension:
#  - warned_bypass: "Continue anyway" in the warned mode (a paste or a file let through);
#  - host_access_removed / host_access_restored: a host permission withdrawn or given back
#    (an AI site: its control is off meanwhile, EXT-E-24; the server: nothing can be analysed);
#  - policy_invalid: the extension's enterprise policy is invalid (the extension refuses to work).
# Written by the server itself (never accepted from a client):
#  - image_confirmation: the agent confirmed an image without readable text (D-073), at finalization;
#  - object_kept: the agent kept a chart, a SmartArt... of a DOCX (D-084): its kind, with or without a detection.
CLIENT_EVENTS = frozenset({"warned_bypass", "host_access_removed", "host_access_restored", "policy_invalid"})
SERVER_EVENTS = frozenset({"image_confirmation", "object_kept"})
MODES = frozenset({"guided", "warned", "forced"})
# A host name only (letters, digits, dots, dashes; an IDN in its xn-- form): never a path or a query.
_HOST = re.compile(r"(?=.{1,253}$)[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?(?:\.[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?)*")
# The whole body: three short fields (a larger one is refused before it is parsed).
MAX_BODY_BYTES = 512
_FIELDS = frozenset({"type", "site", "mode"})


@dataclass(frozen=True)
class EventsSettings:
    """ENABLE_SECURITY_EVENTS (false by default) and the journal's retention."""

    enabled: bool = False
    # Days the journal's files are kept (one file per day). DEFAULT TO BE SET BY THE DPO (D-045 point 36).
    retention_days: int = 30

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> EventsSettings:
        source = os.environ if env is None else env
        enabled = _env_bool(source, "ENABLE_SECURITY_EVENTS", False)
        raw = source.get("SECURITY_EVENTS_RETENTION_DAYS", "30").strip()
        if not raw.isdigit() or not 1 <= int(raw) <= 3650:  # noqa: PLR2004 - one day to ten years
            raise TextApiConfigError("SECURITY_EVENTS_RETENTION_DAYS must be a number of days, 1 to 3650")
        if enabled and not _env_bool(source, "ENABLE_EXTENSION_OIDC", False):
            # Without token verification, oauth2-proxy ignores Authorization: a forged header would pass.
            raise TextApiConfigError("ENABLE_SECURITY_EVENTS=true requires ENABLE_EXTENSION_OIDC=true")
        return cls(enabled=enabled, retention_days=int(raw))


def make_journal(audit_dir: Path, retention_days: int) -> logging.Logger:
    """The dedicated journal: one JSON line per event, rotated every night, `retention_days` files kept
    (older ones deleted by the rotation). Mode 600 like the audit (the service's umask)."""
    logger = logging.getLogger("anonymiseur.security_events.journal")
    logger.setLevel(logging.INFO)
    logger.propagate = False
    path = os.path.abspath(audit_dir / JOURNAL_FILENAME)
    if not any(getattr(h, "baseFilename", None) == path for h in logger.handlers):
        handler = TimedRotatingFileHandler(path, when="midnight", backupCount=retention_days, encoding="utf-8")
        handler.setFormatter(logging.Formatter("%(message)s"))
        logger.addHandler(handler)
    return logger


def write_event(journal: logging.Logger, **fields: Any) -> None:
    """One line, server time first. The callers pass closed values only."""
    journal.info(json.dumps({"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **fields}, ensure_ascii=False))


@dataclass(frozen=True)
class EventsDeps:
    journal: logging.Logger
    allowed_origins: frozenset[str]
    allowed_azp: frozenset[str]
    request_user: Callable[[Request], str]
    strings: Mapping[str, str]


class _Refusal(Exception):
    def __init__(self, status: int, outcome: str, message_key: str) -> None:
        super().__init__(outcome)
        self.status, self.outcome, self.message_key = status, outcome, message_key


class _EventsApi:
    def __init__(self, deps: EventsDeps) -> None:
        self.deps = deps

    def _parse(self, raw: bytes) -> dict[str, str | None]:
        invalid = _Refusal(422, "invalid", "security_event_invalid")
        try:
            body = json.loads(raw)
        except ValueError:
            raise invalid from None
        if not isinstance(body, dict) or set(body) != _FIELDS:
            raise invalid
        kind, site, mode = body["type"], body["site"], body["mode"]
        if kind not in CLIENT_EVENTS or mode not in MODES:
            raise invalid
        if site is not None and not (isinstance(site, str) and _HOST.fullmatch(site)):
            raise invalid
        return {"type": kind, "site": site, "mode": mode}

    async def record(self, request: Request) -> JSONResponse:
        request_id = uuid.uuid4().hex
        try:
            if not has_identity(request):
                raise _Refusal(403, "forbidden", "text_api_identity_missing")
            if not bearer_present(request):
                raise _Refusal(401, "bearer_required", "text_api_bearer_required")
            client = token_client(request.headers["authorization"].removeprefix("Bearer "))
            if client not in self.deps.allowed_azp:
                raise _Refusal(403, "client_refused", "text_api_client_refused")
            if not origin_allowed(request, self.deps.allowed_origins, required=True):
                raise _Refusal(403, "origin_refused", "text_api_origin_refused")
            declared = request.headers.get("content-length", "")
            if not declared.isdigit() or int(declared) > MAX_BODY_BYTES:
                raise _Refusal(413, "too_large", "security_event_invalid")
            raw = await request.body()
            if len(raw) > MAX_BODY_BYTES:
                raise _Refusal(413, "too_large", "security_event_invalid")
            event = self._parse(raw)
        except _Refusal as refusal:
            log.info("Événement de sécurité %s refusé : %d %s", request_id, refusal.status, refusal.outcome)
            return JSONResponse(
                status_code=refusal.status,
                content={"detail": self.deps.strings[refusal.message_key], "request_id": request_id},
                headers={REQUEST_ID_HEADER: request_id},
            )
        write_event(
            self.deps.journal,
            event=event["type"],
            user=self.deps.request_user(request),
            site=event["site"],
            mode=event["mode"],
            client=client,
            request_id=request_id,
        )
        return JSONResponse(status_code=201, content={"status": "recorded"}, headers={REQUEST_ID_HEADER: request_id})


def create_router(deps: EventsDeps) -> APIRouter:
    """Only built by main.py when ENABLE_SECURITY_EVENTS=true."""
    api = _EventsApi(deps)
    router = APIRouter(include_in_schema=False)
    router.add_api_route(PATH, api.record, methods=["POST"])
    return router

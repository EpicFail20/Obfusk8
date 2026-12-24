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

The extension's "Documents" tab drives the existing document flow through
this router: same detection (`main._detect_document_sync`, the function
behind /api/detect), same review data, same finalization
(`main._finalize_document_sync`, its generation off the document thread, EXT-93), same quotas (one
per user, shared with the web interface), same audit file. What differs
is only the access:

- **access token required, everywhere** (D-068 point 2): a request
  authenticated by the session cookie is refused (401 bearer_required),
  whatever EXTENSION_REQUIRE_BEARER says, so a cookie can never drive this
  API (no cross-site request forgery, no other extension riding the session);
- the extension's Origin, like /api/v1/text/ (D-054 point 6): required on
  every request that changes a state, checked when present on the others;
- JSON in and out, strict models: a malformed request is refused (400/422)
  where the review page's form silently drops it;
- the result belongs to its owner: it is moved out of the web download's
  reach (/api/download has no owner check, audit 1.18), served to its owner
  only, and deleted at the first complete download (D-068 point 4) or on
  DELETE, else by FILE_TTL_SECONDS as before.

Nothing of a document is logged or audited: identifiers, sizes, counts.
Disabled by default (ENABLE_DOCUMENTS_API=false): the routes do not exist.
"""

from __future__ import annotations

import json
import logging
import math
import os
import re
import threading
import time
import traceback
import uuid
from collections.abc import Awaitable, Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, ValidationError, model_validator
from starlette.background import BackgroundTask
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException

from manual_terms import utf16_offsets
from text_api import (
    REQUEST_ID_HEADER,
    TextApiConfigError,
    _env_bool,
    bearer_present,
    has_identity,
    origin_allowed,
    token_client,
)

log = logging.getLogger("anonymiseur.documents_api")

PREFIX = "/api/v1/documents"

# Same shape as main._JOB_ID_PATTERN (uuid4().hex): anything else is answered
# exactly like an unknown job, before any lookup.
_JOB_ID = re.compile(r"[0-9a-f]{32}")
_CLUSTER_ID = Annotated[str, StringConstraints(pattern=r"^[0-9a-f]{12}$")]
_THEME_KEY = re.compile(r"[a-z0-9_-]{1,64}")

# JSON body of POST …/finalize. Bounded by the review limits of main.py:
# MAX_EXCLUDED_IDS (2000) cluster ids of 12 characters, quoted, comma (16
# bytes each, 32 000), MAX_MANUAL_ZONES (500) zones of at most ~120 bytes
# each (60 000), MAX_DOCX_IMAGES (100) indexes (400), envelope: < 96 KiB.
# D-092 (DOCX/CSV, never with zones): MAX_MANUAL_TERMS (50) term ids and
# MAX_EXCLUDED_IDS occurrence ids, 16 bytes each (32 800): a DOCX body stays
# under 66 KiB.
# 128 KiB leaves room for number formats. Must equal the Traefik
# `docs-bodylimit` label of docker-compose.yml (double cap, CLAUDE.md §1).
MAX_JSON_BODY_BYTES = 131072

# Image types the extension may display from a DOCX (served as blobs, shown
# in <img>): what the review page shows inline, minus anything scriptable.
_DOCX_PREVIEW_TYPES = frozenset({"image/png", "image/jpeg", "image/gif", "image/bmp"})

# Every response: never cached, never sniffed, never rendered as a page.
_HEADERS = {
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
}


class DocumentsApiError(Exception):
    """A client-facing error: status, closed outcome, translated message."""

    def __init__(self, status: int, outcome: str, message: str, headers: Mapping[str, str] | None = None) -> None:
        super().__init__(outcome)
        self.status = status
        self.outcome = outcome
        self.message = message
        self.headers = dict(headers or {})


@dataclass(frozen=True)
class DocumentsApiSettings:
    """ENABLE_DOCUMENTS_API (false by default). It needs the text API
    (ENABLE_EXTENSION_API: same /api/v1/ prefix, same allowed origins) and
    the extension's token verification (ENABLE_EXTENSION_OIDC): without it
    oauth2-proxy ignores Authorization and authenticates by cookie, so a
    cookie plus a forged header would pass the bearer check."""

    enabled: bool = False

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> DocumentsApiSettings:
        source = os.environ if env is None else env
        enabled = _env_bool(source, "ENABLE_DOCUMENTS_API", False)
        if enabled and not _env_bool(source, "ENABLE_EXTENSION_API", False):
            raise TextApiConfigError("ENABLE_DOCUMENTS_API=true requires ENABLE_EXTENSION_API=true")
        if enabled and not _env_bool(source, "ENABLE_EXTENSION_OIDC", False):
            raise TextApiConfigError("ENABLE_DOCUMENTS_API=true requires ENABLE_EXTENSION_OIDC=true")
        return cls(enabled=enabled)


@dataclass(frozen=True)
class DocumentsApiDeps:
    """What the router borrows from main.py, injected (no import cycle,
    testable on its own). The callables are main's own functions."""

    # Runs a function on the single document thread (D-019).
    run_document_work: Callable[..., Awaitable[Any]]
    # Runs a preview on a preview thread, its rendering in a child process (EXT-95).
    run_preview_work: Callable[..., Awaitable[Any]]
    # Runs a generation on a generation thread, its work in a child process (EXT-93).
    run_generation_work: Callable[..., Awaitable[Any]]
    # main._start_analysis with render=False (passe finale lot 2): admits the document (size, identity,
    # quota: refused at once) and starts its analysis in the background: (request, raw, filename, theme, job_id).
    start_analysis: Callable[[Request, bytes, str | None, str, str], None]
    # main._analysis_of: the caller's analysis still running or failed, else None: (job_id, user).
    analysis_of: Callable[[str, str], Any]
    # main._take_failed_analysis: a failed analysis, answered once as its refusal: (job_id, user).
    take_failed_analysis: Callable[[str, str], HTTPException | None]
    # main._cancel_analysis: cancels the caller's analysis (kills its child process): (job_id, user) -> found.
    cancel_analysis: Callable[[str, str], bool]
    # main._get_pending_job_for: (job_id, request, pop) -> job, 404 if not the caller's.
    pending_job: Callable[[str, Request, bool], dict[str, Any]]
    # main._preview_image_sync: (job_id, page, request) -> PNG/JPEG response.
    preview: Callable[[str, int, Request], Response]
    # main._render_page_isolated: (PDF bytes or path, page) -> PNG, in a child process; 404 past the last page.
    render_page: Callable[[bytes | str, int], bytes]
    # main._finalize_document_sync with channel="extension": (request, job_id,
    # excluded_ids, manual_zones, redacted_image_ids, image_checked, kept_objects,
    # confirmed_objects, manual_term_ids, excluded_term_occurrence_ids) -> output description.
    finalize: Callable[[Request, str, str, str, str, bool, str, str, str, str], dict[str, Any]]
    # Image parts of a DOCX, in the review page's order: raw -> parts.
    docx_image_parts: Callable[[bytes], Sequence[Any]]
    document_user: Callable[[Request], str]
    record_audit: Callable[..., None]
    schedule_cleanup: Callable[[Path, int], None]
    strings: Mapping[str, str]
    themes: Mapping[str, Any]
    allowed_origins: frozenset[str]
    # EXT-80, D-077: clients allowed to obtain the extension's token (EXTENSION_ALLOWED_AZP).
    allowed_azp: frozenset[str]
    results_dir: Path
    file_ttl_seconds: int
    review_ttl_seconds: int
    max_manual_zones: int
    max_excluded_ids: int
    max_docx_images: int
    max_docx_image_preview_bytes: int
    # main.manual_term_for (D-092): (job_id, request, term) -> the occurrences; None when
    # ENABLE_MANUAL_TERMS is false (the route then answers like an unknown job).
    search_term: Callable[[str, Request, str], dict[str, Any]] | None = None


# --- request models ------------------------------------------------------------


# A PDF page is at most 14 400 points wide (PDF 1.7, annex C); an image at most
# MAX_IMAGE_PIXELS on a side in practice. Anything beyond a million is malformed.
_MAX_COORDINATE = 1e6


class ManualZone(BaseModel):
    """A zone drawn on a page, in page units (PDF points; image pixels),
    origin top-left, x0 < x1 and y0 < y1, finite."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    page: int = Field(ge=0, le=10_000)
    rect: tuple[float, float, float, float]

    @model_validator(mode="after")
    def _ordered_and_finite(self) -> ManualZone:
        x0, y0, x1, y1 = self.rect
        if not all(math.isfinite(v) and abs(v) < _MAX_COORDINATE for v in self.rect) or not (x0 < x1 and y0 < y1):
            raise ValueError("rect must be finite, with x0 < x1 and y0 < y1")
        return self


class FinalizeRequest(BaseModel):
    """Body of POST /api/v1/documents/{job_id}/finalize. Zones are KEPT by
    default, like on the review page: the client lists those it unchecked.
    Lengths are checked against main's limits by the route (400, same
    messages as the web form)."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    excluded: list[_CLUSTER_ID] = Field(default_factory=list, max_length=100_000)
    manual_zones: list[ManualZone] = Field(default_factory=list, max_length=100_000)
    redacted_images: list[Annotated[int, Field(ge=0, le=100_000)]] = Field(default_factory=list, max_length=100_000)
    # D-073: the reviewer's confirmation for an image without readable text
    # (review field `unreadable_image`); ignored otherwise.
    image_checked: bool = False
    # D-084: DOCX objects (charts, SmartArt) kept, removed otherwise; those
    # where something was detected must also be confirmed.
    kept_objects: list[Annotated[int, Field(ge=0, le=100_000)]] = Field(default_factory=list, max_length=10_000)
    confirmed_objects: list[Annotated[int, Field(ge=0, le=100_000)]] = Field(default_factory=list, max_length=10_000)
    # D-092: the terms the reviewer added (ids from POST …/terms) and the occurrences unchecked.
    manual_terms: list[_CLUSTER_ID] = Field(default_factory=list, max_length=100_000)
    excluded_term_occurrences: list[_CLUSTER_ID] = Field(default_factory=list, max_length=100_000)


class TermRequest(BaseModel):
    """Body of POST /api/v1/documents/{job_id}/terms (D-092). The length is
    checked against MAX_TERM_CHARS by main (400, same message as the web)."""

    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)

    term: str = Field(max_length=10_000)


# --- results owned by their user ------------------------------------------------


@dataclass
class _Result:
    user: str
    path: Path
    kind: str
    filename: str
    expires_at: float


@dataclass
class _Results:
    """Final files produced through this API, by job id. In memory: after a
    restart the registry is empty (404) and the files are swept by
    main._sweep_orphaned_files after FILE_TTL_SECONDS."""

    lock: threading.Lock = field(default_factory=threading.Lock)
    by_job: dict[str, _Result] = field(default_factory=dict)

    def add(self, job_id: str, result: _Result) -> None:
        with self.lock:
            self._expire()
            self.by_job[job_id] = result

    def get(self, job_id: str, user: str) -> _Result | None:
        """The caller's result, or None: someone else's is exactly as absent."""
        with self.lock:
            self._expire()
            result = self.by_job.get(job_id)
            return result if result is not None and result.user == user and result.path.exists() else None

    def take(self, job_id: str, user: str) -> _Result | None:
        """Removes and returns the caller's result (owner checked first)."""
        with self.lock:
            result = self.by_job.get(job_id)
            if result is None or result.user != user:
                return None
            del self.by_job[job_id]
            return result

    def _expire(self) -> None:
        now = time.time()
        for job_id in [k for k, r in self.by_job.items() if r.expires_at <= now]:
            del self.by_job[job_id]


class _DocumentsApi:
    def __init__(self, deps: DocumentsApiDeps) -> None:
        self.deps = deps
        self.results = _Results()

    # --- common ------------------------------------------------------------

    def _error(self, error: DocumentsApiError, request_id: str) -> JSONResponse:
        return JSONResponse(
            status_code=error.status,
            content={"detail": error.message, "request_id": request_id},
            headers={REQUEST_ID_HEADER: request_id, **_HEADERS, **error.headers},
        )

    def _not_found(self) -> DocumentsApiError:
        return DocumentsApiError(404, "not_found", self.deps.strings["job_not_found_expired"])

    def _guard(self, request: Request, *, changes_state: bool) -> str:
        """Identity (403), access token (401), its client (403, D-077), Origin
        (403), in the text API's order (D-035, D-057, D-054); returns the
        caller's identity."""
        strings = self.deps.strings
        if not has_identity(request):
            raise DocumentsApiError(403, "forbidden", strings["text_api_identity_missing"])
        if not bearer_present(request):
            raise DocumentsApiError(401, "bearer_required", strings["text_api_bearer_required"])
        if token_client(request.headers["authorization"].removeprefix("Bearer ")) not in self.deps.allowed_azp:
            raise DocumentsApiError(403, "client_refused", strings["text_api_client_refused"])
        if not origin_allowed(request, self.deps.allowed_origins, required=changes_state):
            raise DocumentsApiError(403, "origin_refused", strings["text_api_origin_refused"])
        return self.deps.document_user(request)

    def _job_id(self, job_id: str) -> str:
        if not _JOB_ID.fullmatch(job_id):
            raise self._not_found()
        return job_id

    async def _run(self, request: Request, route: str, handler: Callable[[str], Awaitable[Response]]) -> Response:
        """Runs a route: every error becomes a JSON answer with a request id;
        main's HTTPException keeps its status, message and headers (quota
        429 with Retry-After, 413, 400…); anything else is a generic 500,
        logged by frames only (an exception message may quote content)."""
        request_id = uuid.uuid4().hex
        try:
            response = await handler(request_id)
        except DocumentsApiError as error:
            log.info("API documents %s %s : statut=%d, issue=%s", request_id, route, error.status, error.outcome)
            return self._error(error, request_id)
        except HTTPException as exc:
            log.info("API documents %s %s : statut=%d", request_id, route, exc.status_code)
            return self._error(DocumentsApiError(exc.status_code, "refused", str(exc.detail), exc.headers), request_id)
        except Exception as exc:  # noqa: BLE001 - last resort: logged, answered as a generic 500, never swallowed
            log.error(
                "API documents %s %s : erreur inattendue %s\n%s",
                request_id,
                route,
                type(exc).__name__,
                "".join(traceback.format_tb(exc.__traceback__)),
            )
            return self._error(
                DocumentsApiError(500, "error", self.deps.strings["text_api_internal_error"]), request_id
            )
        response.headers[REQUEST_ID_HEADER] = request_id
        for name, value in _HEADERS.items():
            response.headers[name] = value
        return response

    # --- review ------------------------------------------------------------

    def _review(self, job_id: str, job: Mapping[str, Any]) -> dict[str, Any]:
        """The review the extension shows: main's review data of the job
        (same clusters as the review page), plus UTF-16 offsets for text."""
        review = dict(job["review"])
        kind = job["kind"]
        if kind in ("docx", "csv"):
            texts: dict[Any, str] = (
                {block["id"]: block["text"] for block in review["blocks"]}
                if kind == "docx"
                else {f"{r}:{c}": cell for r, row in enumerate(review["rows"]) for c, cell in enumerate(row)}
            )
            zones = []
            for zone in review["zones"]:
                start16, end16 = utf16_offsets(texts[zone["block"]], zone["start"], zone["end"])
                zones.append({**zone, "start_utf16": start16, "end_utf16": end16})
            review["zones"] = zones
        if kind == "docx":
            review["images"] = [
                {
                    "index": index,
                    "content_type": image["content_type"],
                    "bytes": image["bytes"],
                    "previewable": image["content_type"] in _DOCX_PREVIEW_TYPES
                    and image["bytes"] <= self.deps.max_docx_image_preview_bytes,
                }
                for index, image in enumerate(review["images"])
            ]
            review["objects"] = [
                {
                    **item,
                    "zones": [
                        {**zone, **dict(zip(("start_utf16", "end_utf16"), offsets, strict=True))}
                        for zone in item["zones"]
                        for offsets in [utf16_offsets(item["text"], zone["start"], zone["end"])]
                    ],
                }
                for item in review["objects"]
            ]
        warning: dict[str, int] = {}
        for status in ("unlocated", "incomplete"):
            for entity_type, count in job.get("localization_issues", {}).get(status, {}).items():
                warning[entity_type] = warning.get(entity_type, 0) + count
        remaining = max(0, math.ceil(job["created_at"] + self.deps.review_ttl_seconds - time.time()))
        return {
            "job_id": job_id,
            "kind": kind,
            "theme": job["theme"] or None,
            # D-092: POST …/terms works for this job (DOCX/CSV with ENABLE_MANUAL_TERMS=true).
            "term_search": "term_blocks" in job,
            "expires_in_seconds": remaining,
            "unlocated": dict(sorted(warning.items())),
            **review,
        }

    async def upload(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            self._guard(request, changes_state=True)
            raw, filename, theme = await self._read_upload(request)
            job_id = uuid.uuid4().hex
            # Passe finale, lot 2: admitted now, analysed in the background; the extension asks for its state.
            self.deps.start_analysis(request, raw, filename, theme, job_id)
            log.info(
                "API documents %s : travail %s admis, analyse en cours (%d octet(s))", request_id, job_id, len(raw)
            )
            return JSONResponse(status_code=202, content={"job_id": job_id, "state": "analysing"})

        return await self._run(request, "upload", handle)

    async def _read_upload(self, request: Request) -> tuple[bytes, str | None, str]:
        """multipart/form-data with exactly `file` and an optional `theme`
        (a key of the loaded themes; unknown: 422, never a silent "no theme").
        Read only after the guard (like /api/detect, D-048 point 3)."""
        strings = self.deps.strings
        invalid = DocumentsApiError(400, "invalid_request", strings["documents_api_invalid_request"])
        if not request.headers.get("content-type", "").startswith("multipart/form-data"):
            raise invalid
        try:
            form = await request.form(max_files=1, max_fields=1)
        except (MultiPartException, HTTPException) as exc:
            # Starlette turns a malformed or oversized multipart body into an
            # HTTPException(400) with an English text: same answer as any
            # other malformed upload.
            raise invalid from exc
        try:
            upload = form.get("file")
            theme = form.get("theme", "")
            if not isinstance(upload, UploadFile) or not isinstance(theme, str) or set(form.keys()) - {"file", "theme"}:
                raise invalid
            if theme and (not _THEME_KEY.fullmatch(theme) or theme not in self.deps.themes):
                raise DocumentsApiError(422, "invalid_theme", strings["documents_api_invalid_theme"])
            raw = await upload.read()
            return raw, upload.filename, theme
        finally:
            await form.close()

    async def review(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            user = self._guard(request, changes_state=False)
            job_id = self._job_id(request.path_params["job_id"])
            refusal = self.deps.take_failed_analysis(job_id, user)
            if refusal is not None:
                raise refusal
            entry = self.deps.analysis_of(job_id, user)
            if entry is not None:
                body: dict[str, Any] = {"job_id": job_id, "state": "analysing"}
                # perf/pdf-longs: where the analysis stands, only when asked (`?progress=1`): an extension that
                # does not ask still receives exactly the two fields it checks.
                if request.query_params.get("progress") == "1":
                    page, pages = entry.get("progress", (0, 0))
                    body["progress"] = {"queued": bool(entry.get("queued")), "page": page, "pages": pages}
                return JSONResponse(content=body)
            job = self.deps.pending_job(job_id, request, False)
            return JSONResponse(content=self._review(job_id, job))

        return await self._run(request, "review", handle)

    async def page(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            self._guard(request, changes_state=False)
            job_id = self._job_id(request.path_params["job_id"])
            page = request.path_params["page"]
            response: Response = await self.deps.run_preview_work(self.deps.preview, job_id, page, request)
            return response

        return await self._run(request, "page", handle)

    async def image(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            self._guard(request, changes_state=False)
            job_id = self._job_id(request.path_params["job_id"])
            index = request.path_params["index"]
            job = self.deps.pending_job(job_id, request, False)
            if job["kind"] != "docx" or index >= len(job["review"]["images"]):
                raise self._not_found()
            listed = job["review"]["images"][index]
            if (
                listed["content_type"] not in _DOCX_PREVIEW_TYPES
                or listed["bytes"] > self.deps.max_docx_image_preview_bytes
            ):
                raise DocumentsApiError(404, "not_found", self.deps.strings["documents_api_image_unavailable"])
            parts = await self.deps.run_document_work(self.deps.docx_image_parts, job["raw_docx"])
            for part in parts:
                if str(part.partname) == listed["id"]:
                    return Response(content=part.blob, media_type=listed["content_type"])
            raise self._not_found()

        return await self._run(request, "image", handle)

    # --- finalization and result --------------------------------------------

    async def _read_json[B: BaseModel](self, request: Request, model: type[B]) -> B:
        """Body read up to MAX_JSON_BODY_BYTES (the application's own cap,
        like Traefik's), then validated strictly. A validation error never
        quotes the body (a term is content)."""
        strings = self.deps.strings
        if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
            raise DocumentsApiError(400, "invalid_request", strings["documents_api_invalid_request"])
        body = bytearray()
        async for chunk in request.stream():
            body.extend(chunk)
            if len(body) > MAX_JSON_BODY_BYTES:
                raise DocumentsApiError(413, "too_large", strings["documents_api_body_too_large"])
        try:
            return model.model_validate_json(bytes(body))
        except ValidationError as exc:
            raise DocumentsApiError(400, "invalid_request", strings["documents_api_invalid_request"]) from exc

    def _form_fields(self, job: Mapping[str, Any], payload: FinalizeRequest) -> tuple[str, str, str]:
        """The review page's form fields for the same choices: cluster ids,
        zones in preview pixels (page units x zoom), DOCX image part names."""
        deps, strings = self.deps, self.deps.strings
        kind = job["kind"]
        if len(payload.manual_zones) > deps.max_manual_zones:
            raise DocumentsApiError(
                400,
                "too_many",
                strings["too_many_manual_zones"].format(
                    count=len(payload.manual_zones), max_zones=deps.max_manual_zones
                ),
            )
        if len(set(payload.excluded)) > deps.max_excluded_ids:
            raise DocumentsApiError(
                400,
                "too_many",
                strings["too_many_excluded_zones"].format(
                    count=len(set(payload.excluded)), max_ids=deps.max_excluded_ids
                ),
            )
        if len(set(payload.redacted_images)) > deps.max_docx_images:
            raise DocumentsApiError(
                400,
                "too_many",
                strings["too_many_selected_images"].format(
                    count=len(set(payload.redacted_images)), max_images=deps.max_docx_images
                ),
            )
        not_supported = DocumentsApiError(400, "not_supported", strings["documents_api_not_supported"])
        if payload.manual_zones and kind not in ("pdf", "image"):
            raise not_supported
        if payload.redacted_images and kind != "docx":
            raise not_supported
        zones = []
        if payload.manual_zones:
            review = job["review"]
            zoom = review["zoom"]
            for zone in payload.manual_zones:
                if zone.page >= len(review["pages"]):
                    raise DocumentsApiError(400, "invalid_request", strings["documents_api_invalid_request"])
                zones.append({"page": zone.page, "rect": [v * zoom for v in zone.rect]})
        images = job["review"].get("images", [])
        names = []
        for index in sorted(set(payload.redacted_images)):
            if index >= len(images):
                raise DocumentsApiError(400, "invalid_request", strings["documents_api_invalid_request"])
            names.append(images[index]["id"])
        return ",".join(sorted(set(payload.excluded))), json.dumps(zones), ",".join(names)

    async def finalize(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            user = self._guard(request, changes_state=True)
            job_id = self._job_id(request.path_params["job_id"])
            payload = await self._read_json(request, FinalizeRequest)
            job = self.deps.pending_job(job_id, request, False)
            excluded, zones, images = self._form_fields(job, payload)
            out = await self.deps.run_generation_work(
                self.deps.finalize,
                request,
                job_id,
                excluded,
                zones,
                images,
                payload.image_checked,
                ",".join(map(str, sorted(set(payload.kept_objects)))),
                ",".join(map(str, sorted(set(payload.confirmed_objects)))),
                ",".join(sorted(set(payload.manual_terms))),
                ",".join(sorted(set(payload.excluded_term_occurrences))),
            )
            source: Path = out["output_path"]
            self.deps.results_dir.mkdir(mode=0o700, exist_ok=True)
            target = self.deps.results_dir / source.name
            os.replace(source, target)
            self.deps.schedule_cleanup(target, self.deps.file_ttl_seconds)
            suffix = target.suffix.lower()
            theme_slug = target.name[len(job_id) + 1 : -len(f"-anonymise{suffix}")]
            filename = f"caviarde_{theme_slug}_{job_id[:8]}{suffix}"
            expires_at = time.time() + self.deps.file_ttl_seconds
            self.results.add(job_id, _Result(user, target, out["kind"], filename, expires_at))
            return JSONResponse(
                content={
                    "job_id": job_id,
                    "kind": out["kind"],
                    "filename": filename,
                    "entities_found": dict(sorted(out["summary"].items())),
                    "total_redactions": out["total"],
                    "manually_excluded": out["excluded"],
                    "manually_added": out["manual"],
                    "removed_objects": out.get("removed_objects", []),
                    "expires_in_seconds": self.deps.file_ttl_seconds,
                }
            )

        return await self._run(request, "finalize", handle)

    async def terms(self, request: Request) -> Response:
        """D-092: the occurrences of a term the reviewer selected in a DOCX or
        CSV under review; the term travels in the body, never in the URL."""

        async def handle(request_id: str) -> Response:
            self._guard(request, changes_state=True)
            job_id = self._job_id(request.path_params["job_id"])
            if self.deps.search_term is None:
                raise self._not_found()
            payload = await self._read_json(request, TermRequest)
            found = await run_in_threadpool(self.deps.search_term, job_id, request, payload.term)
            return JSONResponse(content=found)

        return await self._run(request, "terms", handle)

    def _delete_result(self, job_id: str, user: str) -> None:
        """Background task of the download: the result goes at the first
        complete download (D-068 point 4). Owner checked again by take()."""
        result = self.results.take(job_id, user)
        if result is not None:
            result.path.unlink(missing_ok=True)
            log.info("API documents : résultat %s téléchargé puis effacé", job_id)

    async def result(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            user = self._guard(request, changes_state=False)
            job_id = self._job_id(request.path_params["job_id"])
            found = self.results.get(job_id, user)
            if found is None:
                raise DocumentsApiError(404, "not_found", self.deps.strings["file_not_found_purged"])
            return FileResponse(
                found.path,
                media_type="application/octet-stream",
                filename=found.filename,
                content_disposition_type="attachment",
                background=BackgroundTask(self._delete_result, job_id, user),
            )

        return await self._run(request, "result", handle)

    def _render_result_page(self, path: Path, kind: str, page: int) -> Response:
        """Preview of the FINAL file (visual check before download), on a
        preview thread: PDF pages rendered like the review previews, in a
        child process; an image is its own preview."""
        if kind == "image":
            if page != 0:
                raise self._not_found()
            media_type = "image/png" if path.suffix.lower() == ".png" else "image/jpeg"
            return Response(content=path.read_bytes(), media_type=media_type)
        try:
            return Response(content=self.deps.render_page(str(path), page), media_type="image/png")
        except HTTPException as exc:
            if exc.status_code == 404:  # noqa: PLR2004 - as every status of this module
                raise self._not_found() from exc
            raise

    async def result_page(self, request: Request) -> Response:
        async def handle(request_id: str) -> Response:
            user = self._guard(request, changes_state=False)
            job_id = self._job_id(request.path_params["job_id"])
            found = self.results.get(job_id, user)
            if found is None or found.kind not in ("pdf", "image"):
                raise DocumentsApiError(404, "not_found", self.deps.strings["file_not_found_purged"])
            page = request.path_params["page"]
            response: Response = await self.deps.run_preview_work(
                self._render_result_page, found.path, found.kind, page
            )
            return response

        return await self._run(request, "result_page", handle)

    async def delete(self, request: Request) -> Response:
        """Cancels a job under review or deletes a result: the extension's
        "delete" button and its erasures (D-068 points 3 and 4)."""

        async def handle(request_id: str) -> Response:
            user = self._guard(request, changes_state=True)
            job_id = self._job_id(request.path_params["job_id"])
            result = self.results.take(job_id, user)
            if result is not None:
                result.path.unlink(missing_ok=True)
                self.deps.record_audit(
                    event="deletion", job_id=job_id, format=result.kind, user=user, channel="extension"
                )
                return JSONResponse(content={"status": "deleted"})
            if self.deps.cancel_analysis(job_id, user):
                # Passe finale, lot 2: during the analysis (its child process is killed), erasures included.
                self.deps.record_audit(
                    event="cancellation", job_id=job_id, format="inconnu", user=user, theme="aucun", channel="extension"
                )
                log.info("API documents %s : analyse du travail %s annulée par son propriétaire", request_id, job_id)
                return JSONResponse(content={"status": "cancelled"})
            job = self.deps.pending_job(job_id, request, True)
            self.deps.record_audit(
                event="cancellation",
                job_id=job_id,
                format=job["kind"],
                user=job["user_sub"],
                theme=job["theme"] or "aucun",
                file_size_mb=round(job["size_mb"], 2),
                filename_hash=job["filename_hash"],
                channel="extension",
            )
            log.info("API documents %s : travail %s annulé par son propriétaire", request_id, job_id)
            return JSONResponse(content={"status": "cancelled"})

        return await self._run(request, "delete", handle)


def create_router(deps: DocumentsApiDeps) -> APIRouter:
    """Builds the router. Only called by main.py when ENABLE_DOCUMENTS_API=true.
    The reference is docs/api-extension.en.md §2.4."""
    api = _DocumentsApi(deps)
    router = APIRouter(prefix=PREFIX, include_in_schema=False)
    router.add_api_route("", api.upload, methods=["POST"])
    router.add_api_route("/{job_id}", api.review, methods=["GET"])
    router.add_api_route("/{job_id}", api.delete, methods=["DELETE"])
    router.add_api_route("/{job_id}/pages/{page:int}", api.page, methods=["GET"])
    router.add_api_route("/{job_id}/images/{index:int}", api.image, methods=["GET"])
    router.add_api_route("/{job_id}/finalize", api.finalize, methods=["POST"])
    router.add_api_route("/{job_id}/terms", api.terms, methods=["POST"])
    router.add_api_route("/{job_id}/result", api.result, methods=["GET"])
    router.add_api_route("/{job_id}/result/pages/{page:int}", api.result_page, methods=["GET"])
    return router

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
Obfusk8 - document anonymization tool (PDF, DOCX, CSV, image) - test application (Proxmox lab)
------------------------------------------------------------------------------
Common flow for all formats: detection of sensitive data via
presidio-analyzer, human review (zone exclusion), then actual
redaction (the original content is removed from the file structure, not
just visually masked):

  - PDF   : image rendering of each page + clickable zones in pixels
            (PyMuPDF redact_annot: the underlying text is removed).
  - DOCX  : inline highlighting of text per paragraph/table cell/
            header-footer (python-docx): the run's text is replaced
            in the XML, not just visually dressed up.
  - CSV   : HTML table with highlighted cells; the cell text
            is replaced the same way as for DOCX.
  - Image : text extracted via OCR (pytesseract) with per-word position, same
            pixel review screen as PDF (clickable zones + manual
            drawing), redaction via opaque rectangles drawn directly
            into the pixels (Pillow), metadata fully stripped.

KNOWN LIMITATION (DOCX): python-docx does not give access to text contained
in text boxes, shapes, SmartArt, or embedded OLE objects — sensitive
data placed in one of these elements escapes detection.
Documented to the user on the review screen, to be explicitly covered
in the future security audit dedicated to these two new formats.

This is not a production tool: no queue, no retry,
minimal error handling. Sufficient to validate functionality before a
possible hardening pass.
"""

import array
import asyncio
import csv
import functools
import hashlib
import base64
import hmac
import html
import io
import itertools
import json
import logging
import math
import os
import re
import shutil
import struct
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
import time
import unicodedata
import urllib.parse
import uuid
import warnings
import zipfile
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import Path
from typing import Annotated, NamedTuple

import pymupdf as fitz  # PyMuPDF — alias 'fitz' kept, 'import fitz' is deprecated
import pytesseract
import requests
import metrics
import name_hints
import text_api
import documents_api
import page_reading
import document_worker
import docx_objects
import audit_access
import events_api
import hidden_content
import manual_terms
import pdf_pages
from antivirus import AntivirusUnavailableError, get_scanner, is_av_enforced
from docx import Document as WordDocument
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from lxml import etree
from PIL import Image, ImageDraw, ImageOps, ImageStat, UnidentifiedImageError as PILUnidentifiedImageError
from fastapi import APIRouter, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.exceptions import HTTPException as StarletteHTTPException
from branding import install_branding
from supervision import Alert, AlertSeverity, get_alert_sink
from text_normalization import NORMALIZATION_VERSION, normalize_for_analysis

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("anonymiseur")

ANALYZER_URL = os.environ.get("PRESIDIO_ANALYZER_URL", "http://presidio-analyzer:3000")
MAX_UPLOAD_MB = int(os.environ.get("MAX_UPLOAD_MB", "50"))  # perf/pdf-longs: a 50-page scan (docker-compose.yml)
FILE_TTL_SECONDS = int(os.environ.get("FILE_TTL_SECONDS", "600"))
JOB_REVIEW_TTL_SECONDS = int(os.environ.get("JOB_REVIEW_TTL_SECONDS", "900"))
MAX_PENDING_JOBS = int(os.environ.get("MAX_PENDING_JOBS", "20"))
if MAX_PENDING_JOBS < 1:  # settable in docker-compose.yml since 2026-12-24
    raise ValueError("MAX_PENDING_JOBS must be a positive integer")
# EXT-51 / D-048: MAX_PENDING_JOBS alone is a GLOBAL cap, so one user who
# uploads without finalizing (observed: 19 jobs from two benchmark scripts in
# under three minutes) made every other user's upload fail with 503 for
# JOB_REVIEW_TTL_SECONDS. Each user now has their own quota (429), the global
# cap stays as the last resort against several accounts. 3 = decided value
# (D-048): one document under review plus two queued; 0 disables the quota.
# Enabled by default: it fixes an availability defect, it is not a feature.
MAX_PENDING_JOBS_PER_USER = int(os.environ.get("MAX_PENDING_JOBS_PER_USER", "3"))
if MAX_PENDING_JOBS_PER_USER < 0:
    raise ValueError("MAX_PENDING_JOBS_PER_USER must be 0 (disabled) or a positive integer")
# MAX_PENDING_MB (decision of 2026-12-24): the megabytes the pending documents
# hold in the app process (_memory_mb), the ones being analysed included; a new
# document is refused at the entrance beyond it (503), nothing admitted is
# dropped. PROVISIONAL value, to be measured on the target size
# (docker-compose.yml). 0 disables it.
MAX_PENDING_MB = int(os.environ.get("MAX_PENDING_MB", "200"))
if MAX_PENDING_MB < 0:
    raise ValueError("MAX_PENDING_MB must be 0 (disabled) or a positive integer")
# EXT-51 / D-048: a user can cancel their own pending documents
# (POST /api/cancel/{job_id}) to free their quota at once. Enabled by default,
# same reason; when false the route answers exactly like a missing route.
ENABLE_JOB_CANCEL = text_api._env_bool(os.environ, "ENABLE_JOB_CANCEL", True)
# Cancellation carries no body; same cap as the edge (cancel-bodylimit in
# docker-compose.yml): anything larger is not a request from the review page.
MAX_CANCEL_BODY_BYTES = 4096
# D-092: the reviewer adds a term the detection missed in a DOCX or a CSV
# (POST /api/terms/{job_id}, and the extension's /api/v1/documents/{id}/terms);
# every occurrence is masked (manual_terms.py). Disabled by default (CLAUDE.md
# §3); when false the routes answer like missing routes and the review pages
# are unchanged.
ENABLE_MANUAL_TERMS = text_api._env_bool(os.environ, "ENABLE_MANUAL_TERMS", False)
# A body {"term": "..."} of at most MAX_TERM_CHARS characters (12 bytes each
# at worst, JSON-escaped) fits well under 8 KiB; same cap as the edge
# (terms-bodylimit in docker-compose.yml).
MAX_TERMS_BODY_BYTES = 8192
# Terms per document: a reviewer adds a handful; beyond, the detection or the
# document is the problem, not the review (refused with a message, never cut).
MAX_MANUAL_TERMS = int(os.environ.get("MAX_MANUAL_TERMS", "50"))
# A name, an identifier, an address line: 200 characters is plenty.
MAX_TERM_CHARS = int(os.environ.get("MAX_TERM_CHARS", "200"))
# Occurrences of one term HIGHLIGHTED one by one on the review (each can be
# unchecked); beyond, they are masked all the same and counted, never refused:
# a patient's name may come back hundreds of times in a long file, and a
# document the analysis accepted is never blocked by its frequency (the search
# costs one scan, measured in the D-092 report). Same value as
# MAX_EXCLUDED_IDS, the most occurrences a review can send back unchecked.
MAX_TERM_OCCURRENCES_SHOWN = int(os.environ.get("MAX_TERM_OCCURRENCES_SHOWN", "2000"))


def _application_origin(app_domain: str) -> str | None:
    """Origin of the application's own pages: Traefik serves it only over
    HTTPS on APP_DOMAIN. None (no origin can match) when APP_DOMAIN is unset."""
    domain = app_domain.strip()
    return f"https://{domain}" if domain else None


# D-048 point 3: the document routes rely on the oauth2-proxy session cookie,
# which the browser attaches to any request towards the application. Its
# SameSite=Lax attribute stops a cross-SITE form post, but not one from
# another host of the same site (any *.lab.local page). Every state-changing
# document request must therefore come from the application's own origin.
APP_ORIGIN = _application_origin(os.environ.get("APP_DOMAIN", ""))
MAX_PDF_PAGES = int(os.environ.get("MAX_PDF_PAGES", "200"))
# EXT-75 (D-069 point 2): a PDF's analysis holds the single document thread
# for every user, and its localization and grouping grow faster than its
# length. Its cost is estimated before any analysis (pdf_pages.analysis_cost)
# and a PDF over the ceiling is refused at the entrance. Cost in characters:
# the text of its text pages, plus PDF_OCR_PAGE_COST_CHARS per page read by
# the OCR. Measured on the lab stack through the full chain (2026-12-19,
# docs/archives/comptes-rendus/phase-documents-report.md §9), worst case = the dense bench PDF (45
# lines a page, a name and a phone number on each, all propagated):
# 28 305 characters in 21.5 s, 42 660 in 50.1 s, 57 015 in 76.7 s, 71 370 in
# 118 s (faster than linear, EXT-75). A scanned page: 2.4 s for 30 lines
# through the chain, 5.6 s of OCR alone for a dense page of 55 lines; at the
# ceiling's rate (about 820 characters a second) the dense page weighs 4 500
# characters. Passe finale, lot 2 (D-079, proposed): since the analysis runs
# in a child process killed at its deadline, nothing can hold the document
# thread beyond it; remeasured on 2026-12-20 through the chain (background
# analysis): 57 015 characters in 73.5 s, 15 scanned pages (67 500) in 68.1 s.
# 60 000 (about 21 dense pages, at most 13 scanned pages) kept the worst
# case under MAX_DETECTION_SECONDS (90) on this VM; 45 000 before.
# perf/pdf-longs (D-093): the time went into our localization and grouping,
# not the analyzer (12 400 characters analyzed in under 0.4 s): rectangles
# rebuilt for every name, variant and page, identical detections multiplied
# (k² for a value written k times on a page), every pair of a page compared.
# Fixed with exactly the same zones (benchmarks/documents/pdf_long_bench.py):
# the dense 20-page PDF in 4.5 s instead of 72 s, 100 dense pages in about
# 20 s, an ordinary 100-page report (260 000 characters, refused before) in
# under 10 s. The cost now follows the text and the OCR pages: 400 000 (about
# 120 dense pages) with 8 000 per scanned page (50 scanned pages at most,
# about 230 s at the measured 4.5 s a page); MAX_DETECTION_SECONDS stays the
# last resort.
MAX_PDF_ANALYSIS_CHARS = int(os.environ.get("MAX_PDF_ANALYSIS_CHARS", "400000"))
PDF_OCR_PAGE_COST_CHARS = int(os.environ.get("PDF_OCR_PAGE_COST_CHARS", "8000"))
MAX_MANUAL_ZONES = int(os.environ.get("MAX_MANUAL_ZONES", "500"))
# Maximum length allowed for the `theme` form field (see
# detect_document): a legitimate theme is a short identifier
# (medical/it/accounting); defensive bound against an arbitrarily
# long value that would overflow the output filename or the audit log.
MAX_THEME_CHARS = int(os.environ.get("MAX_THEME_CHARS", "64"))
MAX_EXCLUDED_IDS = int(os.environ.get("MAX_EXCLUDED_IDS", "2000"))
# Max number of distinct DOCX images offered for manual redaction — same
# anti-abuse guardrail spirit as MAX_MANUAL_ZONES for PDF.
MAX_DOCX_IMAGES = int(os.environ.get("MAX_DOCX_IMAGES", "100"))
# Beyond this, no embedded base64 preview on the review page (only
# size/format shown) — still selectable for redaction, only
# the visual preview is skipped, to avoid excessively bloating the page.
MAX_DOCX_IMAGE_PREVIEW_BYTES = int(os.environ.get("MAX_DOCX_IMAGE_PREVIEW_BYTES", str(500 * 1024)))
LANGUAGE = os.environ.get("ANALYZER_LANGUAGE", "fr")
# Minimum confidence threshold applied when no theme is selected (each
# theme defines its own). The scores are NOT calibrated: Presidio's spaCy
# recognizer gives a fixed 0.85 to every PERSON/LOCATION, so a threshold is
# not a confidence level (CLAUDE.md, doctrine 0.2). docker-compose.yml sets
# 0.4 after a higher value let confidential information through on a real
# PDF; the themes use 0.4 too. The code default was still 0.5, with an
# older reasoning (EXT-15): any run without Compose (tests, another
# deployment) used a different threshold from production. Aligned on 0.4
# in phase 2; Compose keeps setting it explicitly.
DEFAULT_SCORE_THRESHOLD = float(os.environ.get("DEFAULT_SCORE_THRESHOLD", "0.4"))

# --- DOCX thresholds ---
# Same product reasoning as MAX_CSV_CELLS: finalization remains a human
# review. At 20000 (original value), the limit was 10x
# MAX_REVIEW_ROWS (2000) — up to 90% of a legitimate document could have
# been redacted "blindly", never shown to the user for review,
# even though the actual redaction remained correct (job["detections"]
# always covers everything, see 14.3). Brought down to an order of
# magnitude consistent with what is actually reviewable, aligned with
# MAX_CSV_CELLS.
MAX_DOCX_PARAGRAPHS = int(os.environ.get("MAX_DOCX_PARAGRAPHS", "5000"))
# Anti "zip-bomb" protection: a .docx is a ZIP archive, an archive of a
# few KB can theoretically decompress into several GB. We bound the
# total decompressed size and the compression ratio per entry before
# letting python-docx/lxml open anything at all.
MAX_DOCX_UNCOMPRESSED_MB = int(os.environ.get("MAX_DOCX_UNCOMPRESSED_MB", "200"))
MAX_DOCX_ZIP_RATIO = int(os.environ.get("MAX_DOCX_ZIP_RATIO", "100"))
# Neither the total decompressed size nor the compression ratio bounds
# the NUMBER of entries — a zip with many tiny (or even empty) files
# stays under both thresholds above while still being expensive just to
# walk the file table. Confirmed by real test: ~24 MB (just under
# MAX_UPLOAD_MB) with ~260,000 minimal entries passes both existing
# checks in ~1.2s CPU and grows the process memory by ~150 MB for this
# single request — on a single-worker service (no `--workers` in the
# Dockerfile), so one request blocks the event loop for all users, and
# the container's memory limit (1 GB, docker-compose.yml) is reachable
# with only a few requests of this type. A real .docx rarely exceeds a
# few dozen entries (content + styles/rels/media); 5000 leaves a wide
# margin.
MAX_DOCX_ZIP_ENTRIES = int(os.environ.get("MAX_DOCX_ZIP_ENTRIES", "5000"))

# --- CSV thresholds ---
MAX_CSV_ROWS = int(os.environ.get("MAX_CSV_ROWS", "20000"))
# Ceiling set by actual usage, not just by what the pipeline can
# technically handle: finalization remains a human review
# (the user must be able to review/correct detections before
# validating), a CSV with several tens or hundreds of thousands of
# cells is never actually reviewable in practice anyway.
# Also reduces the leeway of the "resource cost" angles 9.6.4
# (detection time budget) and 9.6.5 (review page size):
# at 5000 cells, both remain safety nets that normally never
# trigger, rather than the only real protection.
MAX_CSV_CELLS = int(os.environ.get("MAX_CSV_CELLS", "5000"))
# A single abnormally long cell can consume CPU/memory
# disproportionately during analysis; we explicitly set this limit
# rather than relying on the csv module's default (which varies
# depending on the platform/Python version), consistent with the
# explicit pinning policy adopted for dependencies.
MAX_CSV_FIELD_CHARS = int(os.environ.get("MAX_CSV_FIELD_CHARS", "100000"))
csv.field_size_limit(MAX_CSV_FIELD_CHARS)

# Limits the number of rows RENDERED on the review page (not the
# redaction itself, which always covers job["detections"] in full at
# finalization time, even rows beyond this limit). A CSV with nearly
# empty cells bypasses the detection time budget (nothing to
# analyze -> fast) while producing, without this limit, an HTML page
# of several dozen MB with hundreds of thousands of <td> elements —
# confirmed by real test: 300,000 nearly empty cells (419 KB file)
# -> 16.6 MB page. Costly for the server (generation) and for the
# client's browser (rendering), independent of MAX_DETECTION_SECONDS.
MAX_REVIEW_ROWS = int(os.environ.get("MAX_REVIEW_ROWS", "2000"))

# Global time budget for the detection phase (PDF/DOCX/CSV): each
# individual call to Presidio has its own timeout (30s, see _analyze_text),
# but until now nothing bounded the number of sequential batches for a
# document close to the size limits — confirmed by real test: a CSV
# at the exact MAX_CSV_CELLS limit (300,000) requires ~1500 sequential
# calls at ~0.3s each, ~490s total, on a single-worker service
# (no `--workers` in the Dockerfile) which would therefore block
# the application for everyone for over 8 minutes. 90s leaves
# a wide margin for a legitimate multi-batch document while bounding
# the worst case to about 3x the timeout of a single Presidio call.
MAX_DETECTION_SECONDS = int(os.environ.get("MAX_DETECTION_SECONDS", "90"))


def _reject(reason: str, status_code: int, detail: str) -> None:
    """Increments the rejection counter (metrics.DOCUMENTS_REJECTED) then raises
    the corresponding HTTPException — single choke point so a future added
    rejection is never left uninstrumented. `reason` must remain a
    closed category (see metrics.py): never a value derived from
    user input."""
    metrics.DOCUMENTS_REJECTED.labels(reason=reason).inc()
    refusal = HTTPException(status_code=status_code, detail=detail)
    # Read by document_worker: a refusal inside the child process is counted again by the parent (lot 2).
    refusal.reject_reason = reason  # type: ignore[attr-defined]
    raise refusal


def _send_alert(alert: Alert) -> None:
    """Single choke point for any alert (see supervision.py) —
    catches ANY exception rather than letting it propagate, including
    an invalid ALERT_SINK config (RuntimeError/ValueError) or an
    unreachable syslog host (DNS, connection refused). Without this
    safety net, a failed alert could, for instance, turn a properly
    handled antivirus rejection (503/400) into an uncaught generic 500,
    or silently and permanently kill the `_cleanup_sweep_loop` thread
    (no restart) — an alert must never cause the flow it is supposed
    to monitor to fail or hang."""
    try:
        get_alert_sink().send(alert)
    except Exception:
        log.warning(
            "Échec d'envoi d'une alerte (source=%s, sévérité=%s) — poursuite sans bloquer le flux principal",
            alert.source,
            alert.severity.value,
            exc_info=True,
        )


def _check_detection_deadline(start_time: float, message_key: str = "detection_timeout") -> None:
    """Raises an HTTPException if the ongoing detection exceeds
    MAX_DETECTION_SECONDS — to be called before each batch/page to never
    let a document close to the size limits block the single worker
    for several minutes (see MAX_DETECTION_SECONDS). A PDF passes
    "pdf_detection_timeout" (D-072): its message proposes to split it."""
    if time.time() - start_time > MAX_DETECTION_SECONDS:
        _reject(
            "trop_volumineux",
            400,
            STRINGS[message_key].format(max_seconds=MAX_DETECTION_SECONDS),
        )


# Replacement marker for text redaction (DOCX/CSV): a fixed value
# rather than blocks proportional to the original length, so as not to
# leak the approximate length of the masked data.
REDACTION_MARKER = "[MASQUÉ]"

# Every file created by the service (original and redacted document in
# transit in /data/tmp, audit log, OCR temp files) must be
# readable only by the service's user. Without this umask, the
# container's default (022) produced files with 644 permissions: on the host,
# the bind mount /var/lib/anonymiseur/workdir then exposed every document
# (before AND after redaction) to any local user for the entire
# TTL duration, and the audit log permanently. Placed before the first mkdir
# and before the RotatingFileHandler creation below, to cover everything.
os.umask(0o077)

WORKDIR = Path("/data/tmp")
WORKDIR.mkdir(parents=True, exist_ok=True)

# Jobs awaiting human review (between detection and validation).
# In-memory only: acceptable for a single process (lab), but does not
# survive a container restart — a job under review at the
# time of a redeployment must be restarted by the user.
PENDING_JOBS: dict[str, dict] = {}
_PENDING_JOBS_LOCK = threading.Lock()
# Places taken by detections still running, per user (EXT-51). The quota
# check happens before processing and the job is stored only at the end:
# today the single document thread (D-019) makes the two steps atomic, but
# the reservation keeps the quota exact if detections ever run in parallel.
# Guarded by _PENDING_JOBS_LOCK.
_PENDING_RESERVATIONS: dict[str, int] = {}
_PENDING_RESERVED_MB: dict[str, float] = {}  # their megabytes (MAX_PENDING_MB), same lock
# Period of the expired-job sweep (_cleanup_sweep_loop). An expired job stays
# in PENDING_JOBS until the next pass, so a user waits up to this long more.
SWEEP_INTERVAL_SECONDS = 60

# Audit log: location separate from temp files, NOT subject to
# the FILE_TTL_SECONDS purge. Never contains the real file name or
# document content — only metadata (who, when, what, such as
# redaction volume), sufficient for a compliance check without
# recreating a data leak risk.
AUDIT_DIR = Path("/data/audit")
AUDIT_DIR.mkdir(parents=True, exist_ok=True)

audit_log = logging.getLogger("anonymiseur.audit")
audit_log.setLevel(logging.INFO)
audit_log.propagate = False  # do not duplicate into normal application logs
_audit_handler = RotatingFileHandler(
    AUDIT_DIR / "audit.log", maxBytes=10 * 1024 * 1024, backupCount=10, encoding="utf-8"
)
_audit_handler.setFormatter(logging.Formatter("%(message)s"))
audit_log.addHandler(_audit_handler)


def _record_audit_event(**fields):
    """Appends a JSON line to the audit log (append-only, with rotation)."""
    event = {"timestamp": time.strftime("%Y-%m-%dT%H:%M:%S%z"), **fields}
    audit_log.info(json.dumps(event, ensure_ascii=False))


THEMES_DIR = Path(__file__).parent / "themes"
COMMON_RECOGNIZERS_FILENAME = "common.json"


def _load_themes() -> dict:
    """Loads all selectable theme files (app/themes/*.json),
    except for common.json which is not a theme but a base set of
    recognizers applied to all themes (see _load_common_recognizers)."""
    themes = {}
    for path in sorted(THEMES_DIR.glob("*.json")):
        if path.name == COMMON_RECOGNIZERS_FILENAME:
            continue
        try:
            with open(path, encoding="utf-8") as f:
                themes[path.stem] = json.load(f)
        except (json.JSONDecodeError, OSError) as exc:
            log.error("Thème illisible, ignoré: %s (%s)", path.name, exc)
    return themes


def _load_common_recognizers(path: Path, themes: dict) -> list[dict]:
    """Common recognizers (e.g. postal addresses) applied regardless of
    the chosen theme, including when no theme is selected — for
    false negatives that are not specific to a particular business domain.

    Phase 2 (EXT-08, EXT-23): also the payment card, the email with any
    domain and the NIR, which `include_theme_recognizers` takes BY REFERENCE
    from the medical theme (same mechanism as app/themes/extension/). An
    unknown included name raises text_api.TextApiConfigError: startup fails
    rather than run without the recognizer (silent false negative)."""
    if not path.exists():
        return []
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        log.error("Reconnaisseurs communs illisibles, ignorés: %s", exc)
        return []
    included = text_api.included_theme_recognizers(data.get("include_theme_recognizers", {}), themes, path.name)
    return included + data.get("ad_hoc_recognizers", [])


THEMES = _load_themes()
COMMON_RECOGNIZERS = _load_common_recognizers(THEMES_DIR / COMMON_RECOGNIZERS_FILENAME, THEMES)
# EXT-42 (D-028, D-091): the secret recognizers apply to EVERY flow, documents
# included: a credential left in a document opens a system of the
# establishment. One copy, app/themes/extension/secrets.json, loaded the way
# the text API loads it (an unreadable file fails startup); the text API,
# which sends the same recognizers, finds them already in the request
# (_analyze_text deduplicates by name), so its request keeps the same set.
SECRET_RECOGNIZERS = text_api.load_extension_recognizers(THEMES_DIR / "extension", THEMES)
log.info("Thèmes chargés: %s", list(THEMES.keys()))
for _theme_key, _theme_data in THEMES.items():
    log.info(
        "  thème '%s': score_threshold=%s (défaut appliqué si absent: %.2f), %d reconnaisseur(s) personnalisé(s)",
        _theme_key,
        _theme_data.get("score_threshold", "non défini"),
        DEFAULT_SCORE_THRESHOLD,
        len(_theme_data.get("ad_hoc_recognizers", [])),
    )
log.info(
    "Reconnaisseurs communs chargés: %d, secrets (tous les flux): %d", len(COMMON_RECOGNIZERS), len(SECRET_RECOGNIZERS)
)


# ---------------------------------------------------------------------------
# UI translations (app/i18n/*.json)
# ---------------------------------------------------------------------------
I18N_DIR = Path(__file__).parent / "i18n"
UI_LANG = os.environ.get("UI_LANG", "fr")


def _load_json_file(path: Path) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (json.JSONDecodeError, OSError) as exc:
        log.error("Fichier de traduction illisible, ignoré: %s (%s)", path.name, exc)
        return None


def _load_strings() -> dict[str, str]:
    """
    Loads the UI strings for UI_LANG (env var, default "fr"), with the
    French file (app/i18n/fr.json) as the mandatory fallback base: a key
    missing in the target language falls back silently to French (never a
    raw key or empty text shown to the user), with a warning logged once
    per missing key — this function only runs once, at import time (see
    STRINGS below), never per request.

    If UI_LANG points to a language with no JSON file at all, falls back
    entirely to French, with a clear warning at startup — same fail-safe
    logic as the rest of the project: a minor configuration issue must
    never crash the application.
    """
    fr_strings = _load_json_file(I18N_DIR / "fr.json") or {}

    if UI_LANG == "fr":
        return fr_strings

    lang_path = I18N_DIR / f"{UI_LANG}.json"
    if not lang_path.exists():
        log.warning(
            "UI_LANG=%s : fichier de traduction introuvable (%s), repli intégral sur le français.",
            UI_LANG,
            lang_path.name,
        )
        return fr_strings

    lang_strings = _load_json_file(lang_path)
    if lang_strings is None:
        log.warning("UI_LANG=%s : repli intégral sur le français suite à l'erreur ci-dessus.", UI_LANG)
        return fr_strings

    for key in sorted(fr_strings.keys() - lang_strings.keys()):
        log.warning(
            "UI_LANG=%s : clé de traduction manquante '%s', repli sur le français pour cette clé.", UI_LANG, key
        )

    return {**fr_strings, **lang_strings}


def _load_theme_labels() -> dict[str, str]:
    """Loads app/i18n/themes.json (theme key -> {lang: label}) for the
    theme dropdown on the upload form — kept separate from app/themes/*.json
    itself (see docs/traduire-interface.md) so that adding a new language
    never requires touching the theme/recognizer files."""
    data = _load_json_file(I18N_DIR / "themes.json") or {}
    labels = {}
    for theme_key, per_lang in data.items():
        if UI_LANG not in per_lang:
            log.warning("UI_LANG=%s : libellé de thème manquant pour '%s', repli sur le français.", UI_LANG, theme_key)
        labels[theme_key] = per_lang.get(UI_LANG) or per_lang.get("fr") or theme_key
    return labels


# Loaded here at module level (like THEMES/COMMON_RECOGNIZERS above), not
# inside lifespan() like get_scanner()/get_alert_sink(): STRINGS must
# already be ready before `app = FastAPI(title=STRINGS["api_title"], ...)`
# below is even constructed, which runs before lifespan ever starts. Still
# loaded exactly once, never re-read per request — same guarantee as
# get_scanner(), just triggered at a different point.
STRINGS = _load_strings()
THEME_LABELS = _load_theme_labels()
log.info("Langue de l'interface : UI_LANG=%s (%d chaîne(s) chargée(s))", UI_LANG, len(STRINGS))


def _peek_zip_entry_count(raw: bytes) -> int | None:
    """
    Reads the entry count declared in a ZIP's end-of-central-directory
    record (EOCD), without ever calling
    `zipfile.ZipFile()` — it is precisely opening via `zipfile`, which
    parses the whole central directory at once, that is expensive on an
    archive with a very large number of entries (confirmed by real test: ~1.1s
    CPU and ~150 MB of memory for ~260,000 minimal entries fitting in
    ~24 MB, on a single-worker service where this time blocks the
    event loop for everyone). Returns None if the EOCD cannot be found
    (lets `zipfile.ZipFile` raise the usual "corrupted" error).

    Handles the Zip64 case (16-bit field saturated at 0xFFFF, real count in the
    "Zip64 EOCD record" located via the "Zip64 EOCD locator" that precedes
    the standard EOCD) — a zip with an extreme entry count necessarily
    needs this, so ignoring it would let through exactly the case meant to be blocked.
    """
    window = raw[-(22 + 65535) :]
    idx = window.rfind(b"PK\x05\x06")
    if idx == -1 or len(window) - idx < 22:
        return None
    eocd = window[idx : idx + 22]
    total_entries = struct.unpack("<H", eocd[10:12])[0]
    if total_entries != 0xFFFF:
        return total_entries

    eocd_abs_offset = len(raw) - len(window) + idx
    locator_offset = eocd_abs_offset - 20
    if locator_offset < 0:
        return None
    locator = raw[locator_offset : locator_offset + 20]
    if locator[:4] != b"PK\x06\x07":
        return None
    zip64_eocd_offset = struct.unpack("<Q", locator[8:16])[0]
    if zip64_eocd_offset + 56 > len(raw):
        return None
    zip64_eocd = raw[zip64_eocd_offset : zip64_eocd_offset + 56]
    if zip64_eocd[:4] != b"PK\x06\x06":
        return None
    return struct.unpack("<Q", zip64_eocd[32:40])[0]


def _validate_docx_zip(raw: bytes) -> str:
    """
    Verifies that a ZIP archive is indeed a .docx that can be safely processed:
      - actually contains word/document.xml (not a renamed .xlsx/.pptx)
      - contains no VBA macro (word/vbaProject.bin -> disguised .docm)
      - is not a "zip bomb" (decompressed size disproportionate
        to the archive size, per entry and overall, OR a disproportionate
        number of entries — an individually reasonable ratio/volume
        does not prevent tens of thousands of tiny files,
        expensive on their own just to walk the file table)
    Any unmet condition raises an explicit 400 HTTPException.
    """
    entry_count = _peek_zip_entry_count(raw)
    if entry_count is not None and entry_count > MAX_DOCX_ZIP_ENTRIES:
        _reject(
            "structure_invalide",
            400,
            STRINGS["docx_zip_bomb_entries"].format(count=entry_count, max_entries=MAX_DOCX_ZIP_ENTRIES),
        )

    try:
        zf = zipfile.ZipFile(io.BytesIO(raw))
        names = zf.namelist()
    except zipfile.BadZipFile as exc:
        metrics.DOCUMENTS_REJECTED.labels(reason="format_invalide").inc()
        raise HTTPException(status_code=400, detail=STRINGS["docx_invalid_corrupt"]) from exc

    if "word/document.xml" not in names:
        _reject("format_invalide", 400, STRINGS["docx_not_a_word_doc"])
    if "word/vbaProject.bin" in names:
        _reject("format_invalide", 400, STRINGS["docx_macro_rejected"])
    if len(names) > MAX_DOCX_ZIP_ENTRIES:
        # Safety net if the EOCD could not be read upstream (e.g.
        # malformed ZIP comment): costs the full read we're
        # trying to avoid above, but still protects against the
        # degradation that follows (python-docx, lxml, etc.) on the rest of
        # the pipeline.
        _reject(
            "structure_invalide",
            400,
            STRINGS["docx_zip_bomb_entries"].format(count=len(names), max_entries=MAX_DOCX_ZIP_ENTRIES),
        )

    total_uncompressed = sum(info.file_size for info in zf.infolist())
    if total_uncompressed > MAX_DOCX_UNCOMPRESSED_MB * 1024 * 1024:
        _reject(
            "trop_volumineux",
            400,
            STRINGS["docx_zip_bomb_uncompressed"].format(max_mb=MAX_DOCX_UNCOMPRESSED_MB),
        )
    for info in zf.infolist():
        if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_DOCX_ZIP_RATIO:
            _reject("structure_invalide", 400, STRINGS["docx_zip_bomb_generic"])

    return "docx"


def _strip_unicode_control_and_format_chars(value: str) -> str:
    """
    Removes every Unicode character of category "Other" (Cc/Cf/Co/Cs/Cn) from an
    untrusted-origin string (HTTP header) before it joins a
    job or the audit log.

    Precise point of concern (empirically verified, see section 3.5 of
    the audit): `json.dumps(..., ensure_ascii=False)` already neutralizes any
    attempt to forge a fake JSON line (C0/C1 control characters,
    quotes and backslashes are escaped) — but NOT Unicode bidirectional
    formatting characters (category Cf, e.g. U+202E "Right-to-
    Left Override"), valid in UTF-8 and therefore rewritten as-is in the
    file AND in the JSON response of `/api/audit`. Such a character in
    `X-Auth-Request-User` would allow this field to be displayed in a
    misleading order to anyone reading the log (terminal or audit UI) — not
    a format integrity flaw, but a visual spoofing risk on a
    log whose value relies precisely on its human readability.
    """
    return "".join(ch for ch in value if unicodedata.category(ch)[0] != "C")


def _looks_like_text(raw: bytes, sample_size: int = 8192) -> bool:
    """Weak but sufficient heuristic to rule out an arbitrary binary
    presented as a .csv: a CSV has no proper binary signature, so
    unlike PDF/DOCX we can only validate the absence of null bytes
    and a successful text decode. Documented residual risk: does not guarantee
    that the content is actually tabular — to be covered in the future
    dedicated audit (see also _parse_csv_rows for volume guardrails)."""
    sample = raw[:sample_size]
    if b"\x00" in sample:
        return False
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            sample.decode(encoding)
            return True
        except UnicodeDecodeError:
            continue
    return False


def _run_antivirus_scan(raw: bytes, filename: str, filename_hash: str) -> None:
    """
    Scans the raw file via the configured engine (see antivirus.py) before
    any PDF/DOCX/CSV parsing. AV_ENGINE=none (default) makes this a silent
    no-op (verdict always clean). Behavior on an unfavorable verdict
    depends on AV_ENFORCE: blocking (HTTPException) or a simple
    warning log in observation mode — never a silent failure,
    so that the choice to let a threatening file through stays
    visible in the logs.

    `filename` (raw name) is only passed to the scan engine itself
    (useful for some engines that rely on the extension); only
    `filename_hash` appears in the logs, as everywhere else in the
    project (including the audit log) — a file name may contain
    real patient data.
    """
    try:
        result = get_scanner().scan(raw, filename_hint=filename)
    except AntivirusUnavailableError as exc:
        metrics.AV_SCAN_RESULT.labels(verdict="indisponible").inc()
        _send_alert(
            Alert(
                severity=AlertSeverity.WARNING,
                source="antivirus",
                message="Scanner antivirus indisponible",
                details={"filename_hash": filename_hash},
            )
        )
        if is_av_enforced():
            metrics.DOCUMENTS_REJECTED.labels(reason="antivirus_indisponible").inc()
            raise HTTPException(
                status_code=503,
                detail=STRINGS["av_service_unavailable"],
            ) from exc
        log.warning(
            "AV_ENFORCE=false : scan antivirus indisponible pour fichier %s, fichier traité quand même (%s)",
            filename_hash,
            exc,
        )
        return

    if not result.is_clean:
        # threat_name comes from the ICAP server (X-Virus-ID/X-Infection-Found
        # header, see antivirus.py) — not directly from the uploaded file's content in
        # a compliant ICAP flow, but sanitized as a precaution before joining the
        # syslog log and the HTTP response: same visual spoofing risk via a
        # Unicode formatting character (RTL override...) as the one found and
        # fixed on the audit log (3.5), for any text source external to the
        # project meant to be read by a human.
        threat = _strip_unicode_control_and_format_chars(result.threat_name or STRINGS["av_unknown_threat"])
        metrics.AV_SCAN_RESULT.labels(verdict="menace").inc()
        _send_alert(
            Alert(
                severity=AlertSeverity.CRITICAL,
                source="antivirus",
                message="Menace détectée par l'antivirus",
                details={"filename_hash": filename_hash, "threat": threat},
            )
        )
        if is_av_enforced():
            metrics.DOCUMENTS_REJECTED.labels(reason="menace_antivirus").inc()
            raise HTTPException(
                status_code=400,
                detail=STRINGS["av_threat_detected"].format(threat=threat),
            )
        log.warning(
            "AV_ENFORCE=false : menace détectée (%s) pour fichier %s, fichier traité quand même",
            threat,
            filename_hash,
        )
        return

    metrics.AV_SCAN_RESULT.labels(verdict="propre").inc()


PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
JPEG_SIGNATURE = b"\xff\xd8\xff"


def _detect_file_kind(raw: bytes) -> str:
    """
    Determines the actual file type from its binary content, never
    from the Content-Type or file name declared by the client (forgeable).
    JPG and JPEG are the same format (signature \\xFF\\xD8\\xFF) — handled
    identically, without distinction.
    """
    if raw.startswith(b"%PDF-"):
        return "pdf"
    if raw.startswith(b"PK\x03\x04"):
        return _validate_docx_zip(raw)
    if raw.startswith(PNG_SIGNATURE) or raw.startswith(JPEG_SIGNATURE):
        return "image"
    if _looks_like_text(raw):
        return "csv"
    _reject("format_invalide", 400, STRINGS["unknown_file_format"])


def _decode_csv_bytes(raw: bytes) -> tuple[str, str]:
    """Decodes CSV bytes by trying the encodings most common in
    practice (UTF-8 with Excel BOM, standard UTF-8, then Windows-1252
    frequent on French Excel exports with accented characters)."""
    for encoding in ("utf-8-sig", "utf-8", "cp1252"):
        try:
            return raw.decode(encoding), encoding
        except UnicodeDecodeError:
            continue
    _reject("format_invalide", 400, STRINGS["csv_encoding_unrecognized"])


def _detect_csv_delimiter(sample_text: str) -> str:
    """Detects the delimiter (comma or semicolon). The semicolon is
    very common in France (French Excel uses the comma as a decimal
    separator, so it exports CSVs with ';')."""
    first_lines = "\n".join(sample_text.splitlines()[:5])
    try:
        return csv.Sniffer().sniff(first_lines, delimiters=";,\t").delimiter
    except csv.Error:
        return ";" if first_lines.count(";") >= first_lines.count(",") else ","


def _parse_csv_rows(text: str, delimiter: str) -> list[list[str]]:
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    rows: list[list[str]] = []
    for row in reader:
        rows.append(row)
        if len(rows) > MAX_CSV_ROWS:
            _reject(
                "trop_volumineux",
                400,
                STRINGS["csv_too_many_rows"].format(count=len(rows), max_rows=MAX_CSV_ROWS),
            )
    return rows


_CSV_FORMULA_TRIGGERS = ("=", "+", "-", "@", "\t", "\r")


def _neutralize_csv_formula(value: str) -> str:
    """
    Protection against CSV formula injection: if a cell of the output
    file starts with a character that Excel/LibreOffice interprets as
    the start of a formula, it is prefixed with an apostrophe to neutralize it
    on opening. Applies to ALL cells of the produced file (not
    only redacted ones) — protects the person who opens the
    anonymized file, a risk independent of anonymization itself but
    relevant to cover now rather than leaving it to the future audit.
    """
    if value and value[0] in _CSV_FORMULA_TRIGGERS:
        return "'" + value
    return value


EXTENSION_RESULTS_DIRNAME = "extension"


def _sweep_orphaned_files():
    """
    Deletes any output file older than FILE_TTL_SECONDS.

    Safety net for "orphaned" files: if the container
    restarts (e.g. redeployment) between a file's creation and
    the expiry of its individual purge delay (_schedule_cleanup), the
    in-memory thread that was supposed to delete it dies with the old process and
    the file stays on disk indefinitely. This sweep, launched at
    startup and then repeated periodically, catches these cases.
    """
    now = time.time()
    # The extension's results (documents_api.py) live in a sub-directory, out
    # of the web download's glob (D-068): swept by the same rule.
    for path in [*WORKDIR.glob("*-anonymise.*"), *(WORKDIR / EXTENSION_RESULTS_DIRNAME).glob("*-anonymise.*")]:
        try:
            age = now - path.stat().st_mtime
            if age > FILE_TTL_SECONDS:
                path.unlink(missing_ok=True)
                log.info("Fichier orphelin purgé (balayage): %s (âge %.0fs)", path.name, age)
        except FileNotFoundError:
            continue
        except OSError as exc:  # pragma: no cover - purge best-effort
            log.warning("Balayage: suppression échouée pour %s: %s", path.name, exc)


def _sweep_stale_jobs():
    """Deletes review jobs never finalized beyond JOB_REVIEW_TTL_SECONDS."""
    now = time.time()
    with _PENDING_JOBS_LOCK:
        stale = [job_id for job_id, job in PENDING_JOBS.items() if now - job["created_at"] > JOB_REVIEW_TTL_SECONDS]
        for job_id in stale:
            del PENDING_JOBS[job_id]
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))
    if stale:
        log.info("Jobs en révision expirés purgés: %d", len(stale))
    _sweep_stale_analyses()


# Actually mounted volumes (see docker-compose.yml) whose free disk
# space is monitored. WORKDIR and AUDIT_DIR may be two distinct
# mount points in production (separate bind mounts) even though they share
# the same disk in the lab.
_MONITORED_VOLUMES = {"workdir": WORKDIR, "audit": AUDIT_DIR}

# Disk space alert thresholds: triggered on the more restrictive of the
# two criteria (percentage OR absolute value), to stay relevant both
# on a small volume (where 10% can represent several GB of margin) and on
# a very large volume (where 10% can still be huge while the absolute
# remaining space is already critical).
_DISK_WARNING_PCT = 10.0
_DISK_WARNING_MB = 500
_DISK_CRITICAL_PCT = 5.0
_DISK_CRITICAL_MB = 100


# The periodic checks (disk, Presidio) run every 60 s: alerting on every
# pass while a condition lasts floods the SIEM with the same alert every
# minute (confirmed end-to-end). Alert on each state CHANGE instead —
# including the return to normal (INFO), which did not exist — plus a
# reminder every _ALERT_REPEAT_SECONDS while the problem lasts: syslog over
# UDP can lose a datagram, a single alert must not be the only trace of an
# ongoing incident. Only touched by the sweep thread, hence no lock.
_ALERT_REPEAT_SECONDS = 3600
_ALERT_STATE: dict[str, tuple[AlertSeverity, float]] = {}


def _alert_on_state_change(key: str, alert: Alert | None, recovery: Alert) -> None:
    """`alert` is the current problem (None = normal state); `recovery` is
    sent once when a problem previously alerted on is over."""
    previous = _ALERT_STATE.get(key)
    if alert is None:
        if previous is not None:
            del _ALERT_STATE[key]
            _send_alert(recovery)
        return
    now = time.monotonic()
    if previous is None or previous[0] != alert.severity or now - previous[1] >= _ALERT_REPEAT_SECONDS:
        _ALERT_STATE[key] = (alert.severity, now)
        _send_alert(alert)


def _check_disk_space(volume: str, path: Path) -> None:
    try:
        total, _used, free = shutil.disk_usage(path)
    except OSError as exc:  # pragma: no cover - lecture best-effort
        log.warning("Espace disque illisible pour le volume '%s': %s", volume, exc)
        return

    metrics.DISK_FREE_BYTES.labels(volume=volume).set(free)
    free_mb = free / (1024 * 1024)
    free_pct = (free / total * 100) if total else 100.0
    details = {"volume": volume, "free_mb": round(free_mb, 1), "free_pct": round(free_pct, 1)}

    alert = None
    if free_pct < _DISK_CRITICAL_PCT or free_mb < _DISK_CRITICAL_MB:
        alert = Alert(
            severity=AlertSeverity.CRITICAL,
            source="disk-space",
            message=f"Espace disque critique sur le volume '{volume}'",
            details=details,
        )
    elif free_pct < _DISK_WARNING_PCT or free_mb < _DISK_WARNING_MB:
        alert = Alert(
            severity=AlertSeverity.WARNING,
            source="disk-space",
            message=f"Espace disque faible sur le volume '{volume}'",
            details=details,
        )
    _alert_on_state_change(
        f"disk-space:{volume}",
        alert,
        Alert(
            severity=AlertSeverity.INFO,
            source="disk-space",
            message=f"Espace disque revenu à la normale sur le volume '{volume}'",
            details=details,
        ),
    )


def _check_presidio_health(service: str, base_url: str) -> None:
    """Lightweight health check: a simple HTTP request is enough, no
    need to reproduce a real analysis call here."""
    try:
        resp = requests.get(f"{base_url}/health", timeout=5)
        up = resp.ok
    except requests.RequestException:
        up = False
    metrics.PRESIDIO_UP.labels(service=service).set(1 if up else 0)
    _alert_on_state_change(
        f"presidio:{service}",
        None
        if up
        else Alert(
            severity=AlertSeverity.WARNING,
            source="presidio",
            message=f"Service presidio-{service} injoignable",
            details={"service": service},
        ),
        Alert(
            severity=AlertSeverity.INFO,
            source="presidio",
            message=f"Service presidio-{service} de nouveau joignable",
            details={"service": service},
        ),
    )


def _cleanup_sweep_loop(interval_seconds: int = SWEEP_INTERVAL_SECONDS):
    while True:
        time.sleep(interval_seconds)
        # This thread is the only thing that purges orphaned files and
        # expired review jobs (1.11/1.14) — an uncaught exception
        # here (e.g. a bug in a check added later) would silently kill the
        # thread FOREVER (no restart), disabling
        # this cleanup until the next container restart without
        # anyone noticing. `_send_alert` already catches alert
        # failures themselves; this net covers everything else as a precaution.
        try:
            _sweep_orphaned_files()
            _sweep_stale_jobs()
            for volume, path in _MONITORED_VOLUMES.items():
                _check_disk_space(volume, path)
            _check_presidio_health("analyzer", ANALYZER_URL)
        except Exception:
            log.error("Erreur inattendue dans la boucle de nettoyage périodique, tour ignoré", exc_info=True)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # --- Startup ---
    # Validates the antivirus config right now (unknown AV_ENGINE, missing
    # ICAP_HOST, non-numeric ICAP_PORT/ICAP_TIMEOUT_SECONDS...): fast
    # and explicit failure at startup rather than a generic 500 on the
    # first /api/detect request once in production.
    get_scanner()

    # Same for the alerting config (ALERT_SINK) — but unlike the
    # antivirus, a misconfigured supervision setup must never prevent the
    # main service (anonymization, critical function) from starting:
    # simple warning at startup, not a fatal failure. `_send_alert`
    # will retry the construction anyway on the next alert
    # (lru_cache does not memoize failures, see supervision.py).
    try:
        get_alert_sink()
    except Exception:
        log.error("Configuration ALERT_SINK invalide, alertes non fonctionnelles pour l'instant", exc_info=True)

    # Immediately catches up on files left by a previous process
    # (crash, redeployment) even before the first periodic loop pass.
    _sweep_orphaned_files()
    threading.Thread(target=_cleanup_sweep_loop, daemon=True).start()
    log.info("Balayage des fichiers orphelins démarré (contrôle toutes les %ds)", SWEEP_INTERVAL_SECONDS)
    if APP_ORIGIN is None:
        log.warning(
            "APP_DOMAIN absent : toute requête d'envoi, de finalisation ou d'annulation sera refusée (403, D-048)"
        )

    yield  # the application runs here

    # --- Shutdown ---
    log.info("Arrêt de l'application")


# FastAPI >= 0.163 carries OpenTelemetry instrumentation (opentelemetry-api,
# brought by the CVE-2026-155328 fix, D-086). The application never exports
# anything (offline, no telemetry: CLAUDE.md §9): no SDK nor exporter is
# installed, the image sets OTEL_SDK_DISABLED=true, and FastAPI's own spans,
# metrics, logs and environment auto-configuration are turned off here too.
_NO_TELEMETRY = {"tracing": False, "metrics": False, "logs": False, "operation_spans": False, "auto_configure": False}
app = FastAPI(title=STRINGS["api_title"], lifespan=lifespan, telemetry=_NO_TELEMETRY)
install_branding(app)

ERROR_TITLES = {
    400: STRINGS["error_400_title"],
    403: STRINGS["error_403_title"],
    404: STRINGS["error_404_title"],
    413: STRINGS["error_413_title"],
    422: STRINGS["error_422_title"],
    429: STRINGS["error_429_title"],
    502: STRINGS["error_502_title"],
}


@app.exception_handler(HTTPException)
async def http_exception_handler(request: Request, exc: HTTPException):
    """
    Displays a readable error page for a browser (form submitted
    normally), while keeping a plain JSON response for a
    scripted/API call (curl, tooling) that doesn't explicitly ask for HTML.
    """
    wants_html = "text/html" in request.headers.get("accept", "")
    # The exception's headers (Retry-After of the per-user quota, EXT-51)
    # were dropped here, on both kinds of page.
    if not wants_html:
        return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail}, headers=exc.headers)

    title = ERROR_TITLES.get(exc.status_code, STRINGS["error_generic_title"])
    return HTMLResponse(
        status_code=exc.status_code,
        headers=exc.headers,
        content=f"""
        <!doctype html>
        <html lang="{UI_LANG}">
        <head><meta charset="utf-8"><title>{title} - Obfusk8</title></head>
        <body style="font-family: sans-serif; max-width: 560px; margin: 80px auto; text-align:center;">
          <div style="font-size:3em; margin-bottom:8px;">⚠️</div>
          <h1 style="margin-bottom:8px;">{html.escape(title)}</h1>
          <p style="color:#555; font-size:1.1em;">{html.escape(str(exc.detail))}</p>
          <p style="margin-top:32px;">
            <a href="/" style="
                display:inline-block; padding:10px 24px; background:#0d6efd;
                color:white; text-decoration:none; border-radius:4px;">
              &larr; {STRINGS["back_to_home_link"]}
            </a>
          </p>
        </body>
        </html>
        """,
    )


# ---------------------------------------------------------------------------
# HTTP request size ceiling, applied BEFORE any form parsing
# ---------------------------------------------------------------------------
# The MAX_UPLOAD_MB check in detect_document runs after `await
# file.read()`, i.e. after Starlette has already received and stored
# the entire multipart body (in memory up to 1 MB, then in a
# temp file under /tmp — a tmpfs, so memory counted in the
# container's limit), and everything has then been re-read into memory. No ceiling
# existed upstream (neither here nor on the Traefik side): reproduced on a
# disposable container identical to the service (1 GB limit, blocking
# seccomp profile), a SINGLE 700 MB chunked upload kills the container via OOM
# (exit 137) within seconds — taking down with it every review job pending
# for other users. Traefik rate limiting (5 req/min) does not protect
# against this: a single request is enough.
#
# Two guardrails, in order:
#  - Declared Content-Length above the ceiling -> immediate 413, without reading a
#    single byte of the body.
#  - Chunked body (no Content-Length) or lying Content-Length -> each
#    received fragment is counted; as soon as the total exceeds the ceiling, the
#    read is interrupted by a 413 HTTPException (subclass, so that
#    FastAPI lets it propagate as-is up to http_exception_handler instead
#    of converting it to a generic 400). Nothing has been accumulated beyond the
#    ceiling at that point.
# The ceiling leaves a 2 MB margin above MAX_UPLOAD_MB for the multipart
# wrapping and other form fields (manual_zones, otherwise
# limited to 1 MB by Starlette). The exact, user-readable
# check ("File too large (x MB, max 25 MB)") remains the one in
# detect_document; this one is a resource barrier, not a UX check.
MAX_REQUEST_BODY_BYTES = (MAX_UPLOAD_MB + 2) * 1024 * 1024


# ---------------------------------------------------------------------------
# Section 3.7: shared gateway secret (Traefik -> app)
# ---------------------------------------------------------------------------
# `app` trusted `X-Auth-Request-Email` (audit log AND job ownership
# check, section 1.38) without ever verifying that the request had
# actually gone through Traefik -> oauth2-proxy. An external client
# cannot forge this header (Traefik strips it and replaces it before the
# forwardAuth), BUT a container on the same Docker network as `app`
# (`app-internal` OR `backend`: presidio, or a compromised/malicious neighbor)
# can reach `app:8000` DIRECTLY, bypassing Traefik entirely, and
# forge the header outright. Empirically verified: bypass
# confirmed end-to-end (an audit entry `admin@usurpe.fr` was written
# via a neighboring container without ever going through oauth2-proxy).
#
# Countermeasure (same principle as the secrets already in place): a shared secret,
# known only to Traefik and `app`. Traefik injects it, overwriting any
# client-supplied value, on every request routed to `app`; `app` verifies it HERE,
# BEFORE any processing, in constant time (hmac.compare_digest, never ==).
# Missing or incorrect -> immediate 401, before even reading X-Auth-Request-User.
#
# The secret is mounted as a Docker secret (`/run/secrets/gateway_secret`, same
# convention as oauth2_*), never in cleartext in docker-compose.yml. Traefik
# injects it via a gitignored dynamic configuration file
# (`traefik/dynamic/gateway-secret.yml`), rendered by generate-secrets.sh from
# the SAME value.
#
# Disabled (no-op) if no secret is configured — local dev/test, where
# no /run/secrets is mounted. An explicit warning is logged
# at startup in that case; never a silent bypass in production.
GATEWAY_SECRET_HEADER = b"x-internal-gateway-secret"


def _read_gateway_secret() -> str:
    # Direct override via env var (tests); otherwise reads the Docker
    # secret mounted by Docker at startup. Absent -> empty string -> disabled.
    direct = os.environ.get("GATEWAY_SECRET")
    if direct is not None:
        return direct.strip()
    path = os.environ.get("GATEWAY_SECRET_FILE", "/run/secrets/gateway_secret")
    try:
        return Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        return ""


GATEWAY_SECRET = _read_gateway_secret()

if not GATEWAY_SECRET:
    log.warning(
        "Secret passerelle (section 3.7) NON configuré : la vérification de "
        "X-Internal-Gateway-Secret est DÉSACTIVÉE. Attendu uniquement en "
        "dev/test. En production, générer et monter le Docker secret "
        "`gateway_secret` (generate-secrets.sh) — sinon un conteneur voisin "
        "du même réseau Docker peut joindre `app` directement, hors Traefik, "
        "et forger X-Auth-Request-User."
    )


# Pseudonym of the uploaded file name, the only form in which it appears in
# the logs, the audit log and the alerts sent to the SIEM (a file name may
# contain real patient data). A bare SHA-256 is NOT enough: a file name has
# low entropy, anyone reading the SIEM can confirm a guessed name by hashing
# it — confirmed end-to-end ("Dupont_Jean_..._bilan.pdf" gave the exact
# hash received by syslog). Keyed HMAC instead, with a key DERIVED from the
# gateway secret under a dedicated label: domain separation, the key reveals
# nothing about the gateway secret and serves no other purpose, and no extra
# secret to deploy. Rotating the gateway secret changes the pseudonyms
# (audit entries before/after a rotation no longer correlate) — accepted.
# Without a gateway secret (dev/test only, see the warning above): random
# per-process key, pseudonyms stable only until the next restart.
_FILENAME_HASH_KEY = (
    hmac.new(GATEWAY_SECRET.encode("utf-8"), b"obfusk8/filename-hash/v1", hashlib.sha256).digest()
    if GATEWAY_SECRET
    else os.urandom(32)
)


def _filename_hash(filename: str) -> str:
    return hmac.new(_FILENAME_HASH_KEY, filename.encode("utf-8"), hashlib.sha256).hexdigest()[:12]


class _GatewaySecretMiddleware:
    """Checks the shared secret injected by Traefik (section 3.7) BEFORE any
    request processing — so before any endpoint at all reads
    `X-Auth-Request-User`. `/health` is exempted: an optional Docker
    HEALTHCHECK queries the container over loopback, not via Traefik, and must
    not start failing because of this check. Constant-time
    comparison. No-op if no secret is configured (see GATEWAY_SECRET)."""

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.asgi_app(scope, receive, send)
            return

        secret = GATEWAY_SECRET  # read on every request (overridable in tests)
        if secret and scope.get("path") != "/health":
            provided = b""
            for name, value in scope.get("headers", []):
                if name == GATEWAY_SECRET_HEADER:
                    provided = value
                    break
            if not hmac.compare_digest(provided, secret.encode("utf-8")):
                response = await http_exception_handler(
                    Request(scope),
                    HTTPException(status_code=401, detail=STRINGS["unauthorized_request"]),
                )
                await response(scope, receive, send)
                return

        await self.asgi_app(scope, receive, send)


class RequestBodyTooLarge(HTTPException):
    def __init__(self):
        super().__init__(
            status_code=413,
            detail=STRINGS["request_body_too_large"].format(max_mb=MAX_UPLOAD_MB),
        )


class _RequestBodyLimitMiddleware:
    """Pure ASGI middleware (not BaseHTTPMiddleware: that would consume the
    body differently and break streaming)."""

    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.asgi_app(scope, receive, send)
            return

        limit = MAX_REQUEST_BODY_BYTES  # read on every request (overridable in tests)
        if ENABLE_JOB_CANCEL and scope.get("path", "").startswith("/api/cancel/"):
            limit = MAX_CANCEL_BODY_BYTES  # bodiless route (EXT-51), same cap as cancel-bodylimit
        if ENABLE_MANUAL_TERMS and scope.get("path", "").startswith("/api/terms/"):
            limit = MAX_TERMS_BODY_BYTES  # D-092, same cap as terms-bodylimit

        declared = None
        for name, value in scope.get("headers", []):
            if name == b"content-length":
                try:
                    declared = int(value)
                except ValueError:
                    declared = None
                break
        if declared is not None and declared > limit:
            response = await http_exception_handler(Request(scope), RequestBodyTooLarge())
            await response(scope, receive, send)
            return

        received = 0
        exceeded = False
        response_started = False

        async def limited_receive():
            nonlocal received, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    exceeded = True
                    raise RequestBodyTooLarge()
            return message

        # EXT-22: the exception raised above does not always reach the client
        # as a 413. The branding middleware (BaseHTTPMiddleware) wraps
        # `receive` in an anyio task group, so FastAPI gets an ExceptionGroup,
        # not an HTTPException, and answers 400 "There was an error parsing
        # the body". Reading still stopped at the cap (the resource barrier
        # held); only the status was wrong. Once the cap is exceeded, whatever
        # the inner layers send is replaced by the 413 this middleware owes.
        async def guarded_send(message):
            nonlocal response_started
            if not exceeded:
                if message["type"] == "http.response.start":
                    response_started = True
                await send(message)
                return
            if message["type"] == "http.response.start" and not response_started:
                await self._send_too_large(scope, send)
                response_started = True

        try:
            await self.asgi_app(scope, limited_receive, guarded_send)
        except Exception:
            if not exceeded or response_started:
                raise
            await self._send_too_large(scope, send)

    @staticmethod
    async def _send_too_large(scope, send) -> None:
        async def no_body():
            return {"type": "http.disconnect"}

        response = await http_exception_handler(Request(scope), RequestBodyTooLarge())
        await response(scope, no_body, send)


# ---------------------------------------------------------------------------
# HTTP security headers, on ALL responses (pages, previews, errors)
# ---------------------------------------------------------------------------
# No header of this kind was set, neither here nor by Traefik. The most
# important one for this project is `Cache-Control: no-store`: without it,
# page previews (/api/preview_image — rendering of the ORIGINAL document, before
# redaction) and downloaded files were written to the disk cache
# of the user's browser, where they survive session closure
# and the server-side TTL. The other headers are the expected baseline
# for a web application handling health data: anti-MIME-sniffing,
# anti-clickjacking (frame-ancestors + X-Frame-Options for old
# browsers), CSP restricting the loading of scripts/images/connections to
# the origin itself (the review pages use inline scripts and styles
# and data: images for DOCX previews, hence 'unsafe-inline' and
# data: — the CSP mainly blocks any exfiltration to another domain and
# any external script), no job_id leak via the Referer outside the origin,
# HSTS (ignored by browsers as long as the connection isn't HTTPS, so
# no effect when testing directly on port 8000), cross-origin isolation of
# resources (a third-party site cannot embed a preview). A header already
# explicitly set by a response is never overwritten.
_SECURITY_HEADERS: tuple[tuple[bytes, bytes], ...] = (
    (b"cache-control", b"no-store"),
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (
        b"content-security-policy",
        b"default-src 'self'; script-src 'self' 'unsafe-inline'; "
        b"style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        b"connect-src 'self'; form-action 'self'; frame-ancestors 'none'; "
        b"base-uri 'none'; object-src 'none'",
    ),
    (b"referrer-policy", b"same-origin"),
    (b"strict-transport-security", b"max-age=31536000; includeSubDomains"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=()"),
)

# /api/download also serves the redacted PDF/image WITHIN the "Preview
# (visual check)" page generated by /api/finalize (<iframe>/<img> on the same
# origin). frame-ancestors 'none' + X-Frame-Options: DENY, set by default
# above on EVERY response, then prevented the browser from displaying
# this response within ITS OWN page ("Firefox can't open this page"),
# even though the HTTP request itself succeeded (200). Only the extensions
# served inline (see _INLINE_EXTENSIONS below) need this
# relaxation, targeted to 'self' — a third-party site remains blocked as before;
# attachment downloads (.docx/.csv, never framed) keep 'none'.
_INLINE_PREVIEW_HEADERS = {
    "x-frame-options": "SAMEORIGIN",
    "content-security-policy": (
        "default-src 'self'; script-src 'self' 'unsafe-inline'; "
        "style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
        "connect-src 'self'; form-action 'self'; frame-ancestors 'self'; "
        "base-uri 'none'; object-src 'none'"
    ),
}


class _SecurityHeadersMiddleware:
    def __init__(self, asgi_app):
        self.asgi_app = asgi_app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.asgi_app(scope, receive, send)
            return

        async def send_with_headers(message):
            if message["type"] == "http.response.start":
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                for name, value in _SECURITY_HEADERS:
                    if name not in present:
                        headers.append((name, value))
                message = {**message, "headers": headers}
            await send(message)

        await self.asgi_app(scope, receive, send_with_headers)


# Order: the last one added is the outermost. The headers must also wrap
# the 413 response emitted directly by the size ceiling AND the 401
# response from the gateway (section 3.7). The gateway secret check
# runs BEFORE the body ceiling (no point buffering the body of an
# unauthorized caller) but UNDER the security headers (which therefore
# also wrap its 401).
app.add_middleware(_RequestBodyLimitMiddleware)
app.add_middleware(_GatewaySecretMiddleware)
app.add_middleware(_SecurityHeadersMiddleware)


def _schedule_cleanup(path: Path, delay: int = FILE_TTL_SECONDS):
    """Deletes the file after `delay` seconds (automatic purge)."""

    def _cleanup():
        time.sleep(delay)
        try:
            path.unlink(missing_ok=True)
            log.info("Fichier temporaire purgé: %s", path.name)
        except Exception as exc:  # pragma: no cover - purge best-effort
            log.warning("Purge échouée pour %s: %s", path.name, exc)

    threading.Thread(target=_cleanup, daemon=True).start()


def _normalize_allcaps(text: str) -> str:
    """
    Converts all-uppercase words (e.g. "SMITH") to title case
    ("Smith") to help the NER model recognize them as proper
    nouns — spaCy relies heavily on casing for this detection.

    Important: .capitalize() never changes a word's length, so the
    positions (start/end) returned by the analyzer remain valid for
    slicing the ORIGINAL (non-normalized) text used for redaction.
    """
    return re.sub(r"\b[A-ZÀ-Ý]{2,}\b", lambda m: m.group(0).capitalize(), text)


# Unicode dash variants encountered in real PDFs (depending on the
# generation tool/font used) that do not match the standard ASCII
# hyphen expected by the date-recognition regexes. A
# 1-for-1 replacement preserves the text length, so the positions
# (start/end) returned by the analyzer remain valid on the original text.
_DASH_VARIANTS = "\u2010\u2011\u2012\u2013\u2014\u2015\u2212"


def _normalize_dashes(text: str) -> str:
    """Replaces typographic dashes (en dash, em dash, mathematical
    minus sign...) with a standard ASCII hyphen, so that
    dates in DD-MM-YYYY format (or similar) are recognized regardless of
    the separator character actually used in the source PDF."""
    return text.translate({ord(c): "-" for c in _DASH_VARIANTS})


def _analyze_text(text: str, theme: dict | None = None, timeout: float = 30) -> list[dict]:
    """Calls presidio-analyzer on a chunk of text, returns the entities found.

    If a theme is provided, its custom recognizers (ad_hoc_recognizers),
    its exclusion list (allow_list) and its sensitivity threshold
    (score_threshold) are sent with the request — without ever touching
    the static config of the presidio-analyzer container.

    `timeout`: 30 s for the document flow (unchanged); the text API
    (text_api.py) passes its own, shorter budget (MAX_TEXT_ANALYSIS_SECONDS).
    """
    if not text.strip():
        return []

    payload = {"text": text, "language": LANGUAGE}

    # Common and secret recognizers always apply, whether a theme is selected
    # or not. A theme recognizer with the same name as one of them is the same
    # recognizer (common.json includes the medical NIR by reference; the text
    # API adds the secret recognizers to its theme): sent once, otherwise
    # Presidio would return each of its matches twice.
    ad_hoc = [*COMMON_RECOGNIZERS, *SECRET_RECOGNIZERS]
    if theme and theme.get("ad_hoc_recognizers"):
        sent = {r.get("name") for r in ad_hoc}
        ad_hoc.extend(r for r in theme["ad_hoc_recognizers"] if r.get("name") not in sent)
    if ad_hoc:
        payload["ad_hoc_recognizers"] = ad_hoc

    if theme:
        if theme.get("allow_list"):
            payload["allow_list"] = theme["allow_list"]
        if theme.get("allow_list_match"):
            payload["allow_list_match"] = theme["allow_list_match"]

    score_threshold = (
        theme.get("score_threshold") if theme and theme.get("score_threshold") is not None else DEFAULT_SCORE_THRESHOLD
    )
    payload["score_threshold"] = score_threshold

    try:
        resp = requests.post(f"{ANALYZER_URL}/analyze", json=payload, timeout=timeout)
        resp.raise_for_status()
        entities = resp.json()
    except requests.RequestException as exc:
        log.error("Appel presidio-analyzer échoué: %s", exc)
        raise HTTPException(status_code=502, detail=STRINGS["analyzer_unavailable"]) from exc

    # Re-checked client-side (not just sent in the request): depending on the
    # presidio-analyzer version, the score_threshold parameter is not
    # always honored server-side for all recognizers. Cheap safety
    # net; a missing score is treated as maximal (1.0) so as to
    # never reject an entity out of excess caution if the field is missing.
    entities_before = entities
    entities = [e for e in entities_before if e.get("score", 1.0) >= score_threshold]

    # Diagnostics: never logs the detected text (see audit
    # policy), only type + score, to distinguish a genuine NER
    # threshold issue (varied scores, close to the threshold) from a
    # custom recognizer with a fixed score (often 1.0, which no threshold can filter).
    if entities_before:
        log.info(
            "Analyse: seuil=%.2f, %d entité(s) avant filtrage %s, %d après.",
            score_threshold,
            len(entities_before),
            [(e.get("entity_type"), round(e.get("score", 1.0), 2)) for e in entities_before],
            len(entities),
        )

    # After-the-fact filtering rather than a positive list of types sent to
    # Presidio: we only remove what we know to be noise (e.g.
    # ORGANIZATION on multi-line spans merging unrelated
    # fragments in dense medical forms), without risking silently
    # excluding a legitimate type we hadn't thought to list
    # (email, phone...).
    excluded_types = set(theme.get("excluded_entity_types", [])) if theme else set()
    if excluded_types:
        entities = [e for e in entities if e.get("entity_type") not in excluded_types]

    return entities


# Version of the detection steps of this code OTHER than text_normalization
# (which has its own NORMALIZATION_VERSION): the upper-case and dash
# normalizations below, the score re-check and the type filtering of
# _analyze_text, the block chunking of _detect_text_blocks, and on the text
# routes the propagation (D-012) and the overlap merge (D-004) of text_api.
# It enters the detection_config fingerprint (phase 2 bis step G): bump it
# with any change to what these steps return for the same input.
DETECTION_PIPELINE_VERSION = 2  # 2: name hints of the text API (EXT-46, D-064)

# Score of a PERSON span added by name_hints.cue_names: the spaCy
# recognizer's fixed score (uncalibrated, CLAUDE.md §0.2); added after the
# threshold check, it is never filtered by a theme's score_threshold.
NAME_HINT_SCORE = 0.85

# Versions of presidio-analyzer, spaCy and the French model the analyzer
# image is built with. A copy of presidio/analyzer-build/versions.json (the
# analyzer build fails if its installed versions differ from that file;
# app/run-tests.sh fails if the two copies differ): the analyzer's REST API
# exposes no version (D-013), so this declared value is what the app knows.
ANALYZER_VERSIONS_FILE = Path(__file__).resolve().parent / "analyzer_versions.json"


def detection_versions() -> dict:
    """Everything outside the configuration that shapes detection results,
    for the detection_config fingerprint of /api/v1/version."""
    with open(ANALYZER_VERSIONS_FILE, encoding="utf-8") as f:
        analyzer = json.load(f)
    return {
        "normalization": NORMALIZATION_VERSION,
        "pipeline": DETECTION_PIPELINE_VERSION,
        "name_hints": name_hints.VERSION,
        "analyzer": analyzer,
    }


def _analyze_normalized(
    text: str, theme: dict | None = None, *, name_hints_on: bool = True, **analyze_kwargs
) -> list[dict]:
    """The single entry point of every flow (PDF, image, DOCX/CSV blocks and,
    through _detect_text_blocks, the text API) towards the analyzer.

    The analyzer receives the text normalized by text_normalization (format
    characters removed, special spaces, NFC... — D-014, see that module for
    the measurements), then by the existing length-preserving normalizations
    (upper-case words, typographic dashes). The entities returned have their
    positions mapped back onto `text`, the text actually received: callers
    slice and redact `text` exactly as before, and an invisible character
    inside a value is covered by it. A text with nothing to normalize takes
    the identity path: the analyzer receives exactly what it received before
    phase 2.

    `name_hints_on` (every flow: the text API since EXT-46, D-064; the
    documents since D-091, measured on the document benches): the analyzer receives
    name_hints.recase() of that text (same length, likely names
    capitalized), and each listed given name right after a context cue is
    added as a PERSON span (name_hints.cue_names), unless the theme excludes
    PERSON or allows that exact value; the hospital role words typed in lower
    case are trimmed from the NER's PERSON spans (name_hints.trim_roles, D-065).
    Off, the analyzer input is exactly the pre-EXT-46 one (kept for the tests)."""
    normalized = normalize_for_analysis(text)
    analyzed = _normalize_dashes(_normalize_allcaps(normalized.text))
    entities = _analyze_text(name_hints.recase(analyzed) if name_hints_on else analyzed, theme=theme, **analyze_kwargs)
    if name_hints_on:
        entities = name_hints.trim_roles(analyzed, entities)
    if name_hints_on and "PERSON" not in set(theme.get("excluded_entity_types", []) if theme else []):
        allowed = set(theme.get("allow_list", []) if theme else [])
        # A name the NER already found as such is not added twice: the PDF flow turns each entity into
        # rectangles of its own (the text API merged the duplicates later, D-091).
        found = {(e["start"], e["end"]) for e in entities if e.get("entity_type") == "PERSON"}
        entities = entities + [
            {"entity_type": "PERSON", "start": start, "end": end, "score": NAME_HINT_SCORE}
            for start, end in name_hints.cue_names(analyzed)
            if analyzed[start:end] not in allowed and (start, end) not in found
        ]
    remapped = []
    for entity in entities:
        start, end = normalized.to_original(entity["start"], entity["end"])
        remapped.append({**entity, "start": start, "end": end})
    return remapped


PREVIEW_ZOOM = 2.0  # magnification factor for page-to-image rendering

# Defense in depth against CVE-2026-3308 (MuPDF, pdf_load_image_imp):
# an image's stride is computed as a 32-bit integer on the MuPDF side, which
# can overflow with deliberately absurd declared dimensions and
# trigger an out-of-bounds write during decoding. The
# PyMuPDF version used here is already patched, but we still check the
# declared dimensions (read from the image object's metadata, without
# decoding) before any call to get_pixmap(), as defense in depth.
#
# Same threshold reused for PNG/JPEG images uploaded directly (see
# _open_and_validate_image): same decompression-bomb principle,
# same defense (declared dimensions read before any full decoding).
MAX_IMAGE_PIXELS = int(os.environ.get("MAX_IMAGE_PIXELS", "40_000_000"))

# Explicitly aligns Pillow's built-in decompression-bomb protection
# with our own threshold, rather than silently relying on its
# default value (89,478,485, different from MAX_IMAGE_PIXELS above).
# The assertion checks that this protection stays active (never
# disabled by setting Image.MAX_IMAGE_PIXELS to None elsewhere in the code)
# — an explicitly requested point of vigilance: a silent disabling
# of this limit would break the defense in depth below without any
# error signaling it before an actual decompression bomb is
# processed.
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
assert Image.MAX_IMAGE_PIXELS is not None, "PIL.Image.MAX_IMAGE_PIXELS ne doit jamais être désactivé (None)"


def _check_page_images_sane(page: "fitz.Page") -> None:
    """
    Rejects the page if an embedded image declares zero/negative
    dimensions or dimensions exceeding MAX_IMAGE_PIXELS. To be called before any
    page.get_pixmap(): get_images(full=True) only reads the
    /Width and /Height entries of the image object in the PDF, without decoding pixels.
    """
    for img in page.get_images(full=True):
        width, height = img[2], img[3]
        if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
            raise HTTPException(
                status_code=400,
                detail=STRINGS["page_invalid_image_dimensions"],
            )


# Entity types propagated across the whole document once confirmed at
# least once — a patient name that escapes NER in a dense context
# (e.g. a page listing many lab technicians) is nonetheless
# identifying data that recurs verbatim elsewhere in the document.
PROPAGATED_ENTITY_TYPES = {"PERSON", "LOCATION"}


def _name_variants(name: str) -> list[str]:
    """
    Generates plausible variants of an already-confirmed name, to
    find it elsewhere in the document even if its case or first-name/
    last-name order differs from one place to another (observed in
    practice: one page has "Jean DURAND", another "DURAND JEAN").
    Limited to swapping two words — beyond that, the actual order is too
    ambiguous to be guessed safely.
    """
    words = name.split()
    orders = [words]
    if len(words) == 2:
        orders.append([words[1], words[0]])

    variants = set()
    for order in orders:
        variants.add(" ".join(order))
        variants.add(" ".join(w.title() for w in order))
        variants.add(" ".join(w.upper() for w in order))
    return sorted(variants)  # EXT-92: the same order in every process, whatever the string hash


# EXT-35: a detected entity is turned into rectangles by searching its text on
# the page. Measured in phase 2 (benchmarks/documents/pdf_localization_bench.py,
# DejaVu Sans Mono): a glyph with no Unicode mapping is extracted as U+0000,
# and a NUL in the searched string truncates the search — "Chloé<NUL>Boyer"
# only got a rectangle over "Chloé", and "Boyer" stayed readable after
# redaction (6 names out of 229 detections). A search returning nothing leaves
# no zone at all. Both used to go unnoticed.
#
# Decision D-026 (option R1): the rectangles missing after the search are
# built from the boxes of the characters of the value (_pdf_fallback_rects).
# What still cannot be covered (a character without a box) is counted per
# entity type (never the value), shown to the reviewer and recorded in the
# audit log; values recovered by the fallback are counted too (audit, log).
# EXT-37: search_for returns None, not an empty list, when the searched string
# STARTS with U+0000 — it used to crash pass 2 (valid PDF rejected as corrupt).
#
# A character counts as covered when at least half of its box lies inside a
# found rectangle. Measured: apply_redactions removes a character as soon as
# 5 to 20 % of its width is covered, so this rule can only report MORE than
# what redaction actually leaves (doctrine: a false alarm costs a glance, a
# missed leak costs the data).
PDF_COVERED_CHAR_FRACTION = 0.5

# perf/pdf-longs: the flags page.search_for uses when it builds its own text
# page (its default, PyMuPDF 1.28.2): a text page built once with them gives
# the same results (test_pdf_search_reused_textpage_same_rects).
PDF_SEARCH_FLAGS = (
    fitz.TEXT_DEHYPHENATE | fitz.TEXT_PRESERVE_WHITESPACE | fitz.TEXT_PRESERVE_LIGATURES | fitz.TEXT_MEDIABOX_CLIP
)


class _PageSearch:
    """perf/pdf-longs: one text page per page, reused by every search on it
    (search_for used to rebuild it each time: 6,000 times for a dense 20-page
    PDF), built with search_for's own flags, hence the same results. The page
    object is kept with its text page, which only holds a weak reference to
    it (each `for page in doc` makes new page objects)."""

    def __init__(self) -> None:
        self._pages: dict[int, tuple[fitz.Page, fitz.TextPage]] = {}

    def __call__(self, page_index: int, page: fitz.Page, needle: str) -> list | None:
        if page_index not in self._pages:
            self._pages[page_index] = (page, page.get_textpage(flags=PDF_SEARCH_FLAGS))
        kept_page, textpage = self._pages[page_index]
        return kept_page.search_for(needle, textpage=textpage)


class _PlacedRects:
    """perf/pdf-longs: the rectangles of the detections already placed, per
    page, brought up to date from `detections` when pass 2 needs them (it
    used to rebuild them from every detection for each name, variant and
    page: 18 million rectangles for a dense 20-page PDF). Same rectangles,
    in the same order."""

    def __init__(self, detections: list[dict]) -> None:
        self._detections = detections
        self._by_page: dict[int, list] = {}
        self._upto = 0

    def on(self, page_index: int) -> list:
        for detection in self._detections[self._upto :]:
            self._by_page.setdefault(detection["page"], []).append(fitz.Rect(detection["page_rect"]))
        self._upto = len(self._detections)
        return self._by_page.get(page_index, [])


def _pdf_char_boxes(page: "fitz.Page", page_text: str) -> list:
    """Box of each character of `page_text` (= page.get_text()), None for
    white space or a character not found. Rebuilt from page.get_text("rawdict")
    in get_text's order (blocks, lines, spans, a line break after each line);
    measured identical on 359 of 360 benchmark pages, the exception being an
    extra line break after a NUL — hence the tolerance on white space."""
    chars = []
    for block in page.get_text("rawdict")["blocks"]:
        if block.get("type") != 0:
            continue
        for line in block["lines"]:
            for span in line["spans"]:
                chars.extend((ch["c"], fitz.Rect(ch["bbox"])) for ch in span["chars"])
            chars.append(("\n", None))
    boxes: list = [None] * len(page_text)
    j = 0
    for i, c in enumerate(page_text):
        while j < len(chars) and chars[j][0] != c and chars[j][0].isspace():
            j += 1
        if j < len(chars) and chars[j][0] == c:
            boxes[i] = chars[j][1]
            j += 1
    return boxes


def _pdf_value_fully_covered(text: str, boxes: list, rects: list) -> bool:
    """True when every non-blank character of the value (`text`, with its
    `boxes`) is covered by the rectangles found (PDF_COVERED_CHAR_FRACTION).
    A character whose box could not be found counts as NOT covered. A box
    of zero area (zero-width character such as U+200B) shows nothing and is
    skipped: counting it produced 11 false alarms out of 231 values on the
    DejaVu Sans scenario of the EXT-35 bench, none actually exposed."""
    for c, box in zip(text, boxes, strict=True):
        if c.isspace():
            continue
        if box is None:
            return False
        if not _pdf_char_covered(box, rects):
            return False
    return True


def _pdf_char_covered(box: "fitz.Rect", rects: list) -> bool:
    """A zero-area box (zero-width character) shows nothing: covered."""
    area = box.get_area()
    return area == 0 or any((box & rect).get_area() >= PDF_COVERED_CHAR_FRACTION * area for rect in rects)


def _rects_near(boxes: list, rects: list) -> list:
    """The rectangles of `rects` that can cover part of a character box of
    `boxes` (perf/pdf-longs): a rectangle lying entirely outside the boxes'
    bounding rectangle (touching it at most) shares no area with any of them,
    so _pdf_char_covered gives the same answer without it. A long page holds
    thousands of placed rectangles (measured: about 4,000 on a dense page of
    the EXT-75 bench) and every character used to be compared with all of
    them. Any rectangle that is not well formed is kept: only a certain
    miss is left out."""
    placed = [box for box in boxes if box is not None]
    if not placed:
        return []
    x0 = min(box.x0 for box in placed)
    y0 = min(box.y0 for box in placed)
    x1 = max(box.x1 for box in placed)
    y1 = max(box.y1 for box in placed)
    return [
        rect
        for rect in rects
        if not (
            rect.x0 <= rect.x1
            and rect.y0 <= rect.y1
            and (rect.x1 <= x0 or rect.x0 >= x1 or rect.y1 <= y0 or rect.y0 >= y1)
        )
    ]


def _pdf_fallback_rects(text: str, boxes: list, rects: list) -> list:
    """D-026 (R1): rectangles over the characters of the value that `rects`
    leave uncovered, one per run of consecutive uncovered characters on the
    same line (a covered character, a line break or a change of line ends a
    run). Characters without a box cannot be placed: the caller reports them."""
    out: list = []
    current = None
    for c, box in zip(text, boxes, strict=True):
        if c == "\n" or (not c.isspace() and (box is None or _pdf_char_covered(box, rects))):
            if current is not None:
                out.append(current)
                current = None
            continue
        if c.isspace():
            continue
        same_line = current is not None and current.y0 <= (box.y0 + box.y1) / 2 <= current.y1
        if same_line:
            current |= box
        else:
            if current is not None:
                out.append(current)
            current = fitz.Rect(box)
    if current is not None:
        out.append(current)
    return out


def _pdf_complete_rects(text: str, boxes: list, rects: list | None) -> tuple[list, str]:
    """Rectangles covering the value: those found by search_for (None is an
    empty result, EXT-37), completed by _pdf_fallback_rects. Status: "ok"
    (search alone was enough), "recovered" (the fallback added rectangles and
    the value is now covered), "incomplete" (part still uncovered) or
    "unlocated" (no rectangle at all)."""
    rects = list(rects or [])
    near = _rects_near(boxes, rects)
    if rects and _pdf_value_fully_covered(text, boxes, near):
        return rects, "ok"
    extra = _pdf_fallback_rects(text, boxes, near)
    rects += extra
    if not rects:
        return rects, "unlocated"
    if not _pdf_value_fully_covered(text, boxes, near + extra):
        return rects, "incomplete"
    return rects, "recovered" if extra else "ok"


def _read_image_page(page: fitz.Page, page_index: int) -> tuple[str, list[tuple[int, int, dict]], float]:
    """Reads a PDF page as an image (EXT-74, D-069): renders it at
    pdf_pages.PDF_OCR_DPI (in grayscale, as the OCR reads it), runs the
    existing OCR and rebuilds its text. Returns the text, the word spans and
    the rendering zoom (word boxes are in pixels of that rendering). Fails
    closed: an OCR failure refuses the whole document, naming the page —
    never a page left without its treatment."""
    _check_page_images_sane(page)
    zoom = pdf_pages.ocr_zoom(page, MAX_IMAGE_PIXELS)
    image = pdf_pages.render_page(page, zoom, gray=True)
    try:
        reading = page_reading.read_page(image, lambda im: _run_ocr(im, max_upscale=1.0), _osd_rotation)
    except HTTPException as exc:
        log.warning("Échec de l'OCR de la page %d d'un PDF (EXT-74)", page_index + 1)
        raise HTTPException(
            status_code=exc.status_code,
            detail=STRINGS["pdf_page_ocr_failed"].format(page=page_index + 1, reason=exc.detail),
        ) from exc
    # D-071: a page read too poorly is refused, never analyzed on noise (a
    # photo of a letter went out with its values in clear and no warning).
    # A blank page (no word, uniform rendering) is no unreadable page.
    if not reading.sufficient and not (not reading.words and page_reading.is_blank(image)):
        log.warning(
            "Lecture insuffisante de la page %d d'un PDF (D-071) : %d mot(s), confiance moyenne %.1f, "
            "part de mots reconnus %.2f, étapes %s",
            page_index + 1,
            len(reading.words),
            reading.mean_confidence,
            reading.recognized_share,
            list(reading.steps),
        )
        raise HTTPException(status_code=400, detail=STRINGS["pdf_page_unreadable"].format(page=page_index + 1))
    if reading.steps:
        log.info("Lecture de la page %d d'un PDF (D-071) : étapes %s", page_index + 1, list(reading.steps))
    text, spans = _build_ocr_text(reading.words)
    return text, spans, zoom


def _osd_rotation(image: Image.Image, scale: float = 0.5) -> int:
    """Tesseract's orientation detection (D-071): the clockwise quarter turn
    that puts the page upright (0, 90, 180 or 270), on the image resized by
    `scale` (a PDF page: its 300 dpi rendering halved, enough for the
    detection, half the time; an image: its OCR scale halved, D-072). 0 when
    Tesseract cannot tell (too few characters): the reading stays as it is
    and the quality gate decides. A timeout is a failure of the OCR, as in
    _run_ocr: the page is refused, never left without its treatment."""
    size = (max(1, round(image.width * scale)), max(1, round(image.height * scale)))
    small = image if size == image.size else image.resize(size)
    try:
        result = pytesseract.image_to_osd(
            small,
            # 50 characters by default: a short letter photographed from
            # afar has fewer at half resolution (measured: no answer).
            config="--psm 0 -c min_characters_to_try=10",
            output_type=pytesseract.Output.DICT,
            timeout=MAX_OCR_SECONDS,
        )
    except pytesseract.TesseractError as exc:
        log.info("Orientation de la page non déterminée : %s", exc.message[:200])
        return 0
    except RuntimeError as exc:
        log.warning("Timeout OCR (orientation) après %ss : %s", MAX_OCR_SECONDS, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["ocr_timeout"].format(max_seconds=MAX_OCR_SECONDS),
        ) from exc
    rotate = int(result.get("rotate", 0))
    return rotate if rotate in (90, 180, 270) else 0


# Shortest isolated city name worth propagating (Metz, Caen, Nice), the rule
# of a text page in _detect_pdf (see its comment).
MIN_PROPAGATED_LOCATION_CHARS = 4


def _image_page_pass1(
    page: fitz.Page,
    page_index: int,
    theme: dict | None,
    *,
    page_texts: list[str],
    ocr_spans: dict,
    handled_spans: dict,
    already_covered: set,
    detections: list[dict],
    candidates: dict[str, str],
) -> None:
    """Pass 1 of _detect_pdf on an image page (EXT-74): OCR, analysis of its
    text, word boxes, added to _detect_pdf's state: the page's text, its
    (word spans, zoom), the text intervals located, the detections and the
    propagation candidates (same rule as a text page)."""
    ocr_text, spans, zoom = _read_image_page(page, page_index)
    page_texts.append(ocr_text)
    ocr_spans[page_index] = (spans, zoom)
    handled = handled_spans.setdefault(page_index, [])
    for entity in _analyze_normalized(ocr_text, theme=theme) if ocr_text.strip() else []:
        stripped = ocr_text[entity["start"] : entity["end"]].strip()
        entity_type = entity.get("entity_type", "UNKNOWN")
        is_propagatable = entity_type in PROPAGATED_ENTITY_TYPES and (
            " " in stripped or (entity_type == "LOCATION" and len(stripped) >= MIN_PROPAGATED_LOCATION_CHARS)
        )
        handled.append((entity["start"], entity["end"]))
        for detection in _image_page_detections(
            [entity], spans, page_index, zoom, stripped if is_propagatable else None
        ):
            already_covered.add((page_index, tuple(detection["page_rect"])))
            detections.append(detection)
        if is_propagatable:
            candidates[stripped] = entity_type


# Lot 3: an image read with fewer words recognized (OCR_WORD_CONFIDENCE or more)
# holds no readable text (confirmed by the agent, D-073); with more, a reading
# under page_reading's thresholds is text read too poorly: refused. Measured on
# 2026-12-21: a picture without text, a signature: 0; a label blurred by a
# Gaussian of 5 px: 10 (refused); of 7 px: 1 (confirmation).
INSERTED_IMAGE_MIN_TEXT_WORDS = 3


def _inserted_images_pass1(
    page: fitz.Page,
    page_index: int,
    theme: dict | None,
    *,
    inserted: dict,
    already_covered: set,
    detections: list[dict],
    candidates: dict[str, str],
) -> None:
    """Passe finale, lot 3 (D-045 point 28): the images a TEXT page displays
    (a stamp, a patient label, a pasted screenshot), read by the OCR in the
    region where the page shows them (crop and rotation included), through
    page_reading as a scanned page. `inserted` collects, per page: "read"
    (a value found: the page is rebuilt as an image at finalization, its zones
    burnt into the pixels), "small" (placements too small to be read,
    signalled to the reviewer), and "without_text" (images without readable
    text, the agent confirms, D-073). Text read too poorly refuses the
    document, naming the page, as for a scanned page (D-071)."""
    regions, small = pdf_pages.image_regions(page)
    if small:
        inserted["small"].add(page_index)
    if not regions:
        return
    _check_page_images_sane(page)
    zoom = pdf_pages.ocr_zoom(page, MAX_IMAGE_PIXELS)
    canvas, crops = pdf_pages.render_regions(page, zoom, regions)
    try:
        reading = page_reading.read_page(canvas, lambda im: _run_ocr(im, max_upscale=1.0), _osd_rotation)
    except HTTPException as exc:
        log.warning("Échec de l'OCR des images de la page %d d'un PDF (lot 3)", page_index + 1)
        raise HTTPException(
            status_code=exc.status_code,
            detail=STRINGS["pdf_page_ocr_failed"].format(page=page_index + 1, reason=exc.detail),
        ) from exc
    recognized = sum(1 for word in reading.words if float(word["conf"]) >= page_reading.OCR_WORD_CONFIDENCE)
    if not reading.sufficient and recognized < INSERTED_IMAGE_MIN_TEXT_WORDS:
        # No readable text: a photo, a signature, a logo (measured: 0 word recognized), a text blurred beyond
        # reading, or blank. Blank: nothing to say; otherwise the agent confirms that it holds nothing
        # personal (D-073), as for an uploaded image without readable text.
        if not all(page_reading.is_blank(crop) for crop in crops):
            inserted["without_text"].add(page_index)
        return
    if not reading.sufficient:
        log.warning(
            "Lecture insuffisante des images de la page %d d'un PDF (lot 3) : %d mot(s), confiance moyenne %.1f, "
            "part de mots reconnus %.2f",
            page_index + 1,
            len(reading.words),
            reading.mean_confidence,
            reading.recognized_share,
        )
        raise HTTPException(
            status_code=400, detail=STRINGS["pdf_inserted_image_unreadable"].format(page=page_index + 1)
        )
    ocr_text, spans = _build_ocr_text(reading.words)
    found = 0
    for entity in _analyze_normalized(ocr_text, theme=theme) if ocr_text.strip() else []:
        stripped = ocr_text[entity["start"] : entity["end"]].strip()
        entity_type = entity.get("entity_type", "UNKNOWN")
        is_propagatable = entity_type in PROPAGATED_ENTITY_TYPES and (
            " " in stripped or (entity_type == "LOCATION" and len(stripped) >= MIN_PROPAGATED_LOCATION_CHARS)
        )
        for detection in _image_page_detections(
            [entity], spans, page_index, zoom, stripped if is_propagatable else None
        ):
            already_covered.add((page_index, tuple(detection["page_rect"])))
            detections.append(detection)
            found += 1
        if is_propagatable:
            candidates[stripped] = entity_type
    log.info("Images de la page %d d'un PDF lues (lot 3) : %d zone(s)", page_index + 1, found)
    if found:
        inserted["read"].add(page_index)


def _image_page_detections(
    entities: list[dict],
    spans: list[tuple[int, int, dict]],
    page_index: int,
    zoom: float,
    group_key: str | None,
) -> list[dict]:
    """Detections of an image page (EXT-74): the word boxes of the OCR, as for
    an uploaded image (_map_entities_to_word_boxes), brought back from pixels
    of the rendering to PDF points, plus their preview rectangle."""
    detections = _map_entities_to_word_boxes(entities, spans)
    for detection in detections:
        rect = fitz.Rect(*(value / zoom for value in detection["page_rect"]))
        display_rect = rect * fitz.Matrix(PREVIEW_ZOOM, PREVIEW_ZOOM)
        detection.update(
            page=page_index,
            group_key=group_key,
            page_rect=[rect.x0, rect.y0, rect.x1, rect.y1],
            display_rect=[display_rect.x0, display_rect.y0, display_rect.x1, display_rect.y1],
        )
    return detections


def _pdf_analysis_text(page: "fitz.Page", page_text: str) -> str:
    """The copy of `page_text` (= page.get_text()) the analyzer reads: the
    line breaks INSIDE a text block become spaces, those between blocks stay
    (EXT-41, D-091: a phone number cut by a line break escaped its
    recognizer). Same length, same positions: the zones are located on the
    original text, character by character. If the blocks do not rebuild the
    page text exactly, the page text is analyzed as it is (never a shifted
    position)."""
    blocks = [b[4] for b in page.get_text("blocks", sort=False) if b[6] == 0]
    if "".join(blocks) != page_text:
        return page_text
    return "".join(block[:-1].replace("\n", " ") + block[-1:] for block in blocks)


def _detect_pdf(
    doc: fitz.Document,
    theme: dict | None = None,
    image_pages: frozenset[int] = frozenset(),
    pages_with_images: frozenset[int] = frozenset(),
    inserted: dict | None = None,
) -> tuple[list[dict], dict[str, dict[str, int]]]:
    """
    Detects sensitive entities without redacting them. For each
    visual occurrence found, returns both its actual position in the PDF (for
    the final redaction) and its position scaled to the preview image (for
    clickable display on the browser side) — both computed with the same
    zoom matrix to stay perfectly aligned.

    Two passes: (1) standard detection page by page via Presidio, (2)
    propagation of names confirmed in pass 1 to the rest of the document, where
    NER may have missed an identical occurrence (dense context,
    form, different page) — see PROPAGATED_ENTITY_TYPES.

    Also returns the localization report (EXT-35, D-026), counts per entity
    type: {"unlocated": {...}, "incomplete": {...}, "recovered": {...}} —
    detected values with no rectangle at all, values still partly uncovered
    after the fallback, and values the fallback completed. In pass 2, only
    the occurrences actually present in the page text are counted: a
    propagated name absent from a page is the normal case.

    The pages of `image_pages` (EXT-74, pdf_pages.scan_page) are read by the
    OCR instead (_read_image_page): their text is the OCR's, their
    rectangles the OCR's word boxes, and propagation reaches them through
    that text. Their text layer, if any, is never searched.
    """
    matrix = fitz.Matrix(PREVIEW_ZOOM, PREVIEW_ZOOM)
    detections: list[dict] = []
    issues: dict[str, dict[str, int]] = {"unlocated": {}, "incomplete": {}, "recovered": {}}
    char_boxes: dict[int, list] = {}  # per page, computed only when needed
    # Text intervals already located, per page: a pass-2 occurrence that
    # overlaps one (the pass-1 value itself, or the same occurrence matched by
    # another case variant of the name) is not counted again.
    handled_spans: dict[int, list[tuple[int, int]]] = {}

    def boxes_of(page_index: int, page: "fitz.Page") -> list:
        if page_index not in char_boxes:
            char_boxes[page_index] = _pdf_char_boxes(page, page_texts[page_index])
        return char_boxes[page_index]

    def count(status: str, entity_type: str) -> None:
        if status != "ok":
            issues[status][entity_type] = issues[status].get(entity_type, 0) + 1

    search = _PageSearch()

    page_texts: list[str] = []
    ocr_spans: dict[int, tuple[list[tuple[int, int, dict]], float]] = {}  # image pages: word spans, zoom
    propagate_candidates: dict[str, str] = {}
    already_covered: set[tuple[int, tuple[float, float, float, float]]] = set()
    placed = _PlacedRects(detections)
    # perf/pdf-longs: search_for(value) finds EVERY occurrence of the value on the page, so a value written
    # k times on a page gave k identical detections for each of its k occurrences (k² rectangles: 411,872
    # detections for the 10,541 zones of a dense 100-page PDF, 1.1 GB of memory, and as many redaction
    # annotations at finalization). One detection per page, rectangle, type and group key; the others are
    # counted in its "weight" (absent: 1), so that the zone summary (_zone_summary) counts as before. The
    # zones, their groups and the localization report are unchanged: an exact copy of a detection always
    # fell into its group (IoU 1).
    pass1_detections: dict[tuple, dict] = {}
    detection_start = time.time()

    # --- Pass 1: standard detection, page by page ---
    for page_index, page in enumerate(doc):
        _check_detection_deadline(detection_start, "pdf_detection_timeout")
        # perf/pdf-longs: "page 34 of 80" for the agent (pass 1 holds the OCR and the analyzer calls).
        document_worker.report_progress((page_index + 1, len(doc)))
        if page_index in image_pages:
            _image_page_pass1(
                page,
                page_index,
                theme,
                page_texts=page_texts,
                ocr_spans=ocr_spans,
                handled_spans=handled_spans,
                already_covered=already_covered,
                detections=detections,
                candidates=propagate_candidates,
            )
            continue
        page_text = page.get_text()
        page_texts.append(page_text)
        analyzed_text = _pdf_analysis_text(page, page_text)
        entities = _analyze_normalized(analyzed_text, theme=theme)

        for entity in entities:
            entity_text = page_text[entity["start"] : entity["end"]]
            # The value as one line (EXT-41): what is shown, grouped and propagated.
            stripped = analyzed_text[entity["start"] : entity["end"]].strip()
            if len(stripped) < 3:
                continue

            entity_type = entity.get("entity_type", "UNKNOWN")
            rects, status = _pdf_complete_rects(
                entity_text,
                boxes_of(page_index, page)[entity["start"] : entity["end"]],
                search(page_index, page, entity_text),
            )
            count(status, entity_type)
            handled_spans.setdefault(page_index, []).append((entity["start"], entity["end"]))
            # An isolated last name is too ambiguous to propagate without
            # risk, but an isolated city name (e.g. "Ajaccio") is a good
            # candidate even alone — hence the different rule per type.
            # Minimum 4-character threshold for an isolated LOCATION word: a
            # short abbreviation (e.g. "Enr", 3 letters) turned out to be able
            # to propagate as a prefix onto other words via PyMuPDF's
            # case-insensitive search (search_for) — 4+ characters
            # lets real short city names through (Metz, Caen, Nice,
            # Lyon...) while blocking this kind of false positive.
            is_propagatable = entity_type in PROPAGATED_ENTITY_TYPES and (
                " " in stripped or (entity_type == "LOCATION" and len(stripped) >= 4)
            )
            group_key = stripped if is_propagatable else None
            for rect in rects:
                display_rect = rect * matrix
                key = (page_index, (rect.x0, rect.y0, rect.x1, rect.y1))
                already_covered.add(key)
                same = pass1_detections.get((key, entity_type, group_key))
                if same is not None:
                    same["weight"] = same.get("weight", 1) + 1
                    continue
                detection = {
                    "id": uuid.uuid4().hex[:12],
                    "page": page_index,
                    "entity_type": entity_type,
                    "group_key": group_key,
                    "page_rect": [rect.x0, rect.y0, rect.x1, rect.y1],
                    "display_rect": [
                        display_rect.x0,
                        display_rect.y0,
                        display_rect.x1,
                        display_rect.y1,
                    ],
                }
                pass1_detections[(key, entity_type, group_key)] = detection
                detections.append(detection)

            # A proper name or city confirmed once becomes a
            # candidate for propagation across the rest of the document, with the
            # original entity type kept for audit/summary purposes.
            if is_propagatable:
                propagate_candidates[stripped] = entity_type

        # Passe finale, lot 3: the images this text page displays are read too.
        if page_index in pages_with_images and inserted is not None:
            _inserted_images_pass1(
                page,
                page_index,
                theme,
                inserted=inserted,
                already_covered=already_covered,
                detections=detections,
                candidates=propagate_candidates,
            )

    # --- Pass 2: propagation of confirmed names/cities to the other pages ---
    for name, propagated_entity_type in propagate_candidates.items():
        for variant in _name_variants(name):
            for page_index, page in enumerate(doc):
                if page_index in ocr_spans:
                    detections.extend(
                        _propagate_on_image_page(
                            variant,
                            name,
                            entity_type=propagated_entity_type,
                            page_index=page_index,
                            page_text=page_texts[page_index],
                            ocr=ocr_spans[page_index],
                            spans=handled_spans.setdefault(page_index, []),
                            already_covered=already_covered,
                        )
                    )
                    continue
                rects = _propagated_rects_on_text_page(
                    variant,
                    found=search(page_index, page, variant),
                    page_text=page_texts[page_index],
                    placed=lambda page_index=page_index: placed.on(page_index),
                    spans=handled_spans.setdefault(page_index, []),
                    boxes=lambda page_index=page_index, page=page: boxes_of(page_index, page),
                    count=lambda status, entity_type=propagated_entity_type: count(status, entity_type),
                )
                for rect in rects:
                    key = (page_index, (rect.x0, rect.y0, rect.x1, rect.y1))
                    if key in already_covered:
                        continue
                    already_covered.add(key)
                    display_rect = rect * matrix
                    detections.append(
                        {
                            "id": uuid.uuid4().hex[:12],
                            "page": page_index,
                            "entity_type": propagated_entity_type,
                            "group_key": name,
                            "page_rect": [rect.x0, rect.y0, rect.x1, rect.y1],
                            "display_rect": [
                                display_rect.x0,
                                display_rect.y0,
                                display_rect.x1,
                                display_rect.y1,
                            ],
                        }
                    )

    return detections, issues


def _propagated_rects_on_text_page(
    variant: str, *, found: list | None, page_text: str, placed, spans: list, boxes, count
) -> list:
    """Pass 2 of _detect_pdf on a text page (moved out of it unchanged when
    image pages were added, EXT-74): the rectangles of a confirmed name's
    variant on the page (`found`, what search_for returned), completed by the
    D-026 fallback. `placed()` gives the rectangles already placed on the page
    and `boxes()` its character boxes (both computed on first need),
    `count(status)` records a localization status."""
    rects = list(found or [])  # EXT-37: None is an empty result
    # The same NUL truncation hits the propagated name: every
    # occurrence present in the page text gets the D-026 fallback,
    # checked against the rectangles already placed on the page
    # (pass 1 included) so that nothing is counted twice.
    for match in re.finditer(re.escape(variant), page_text, re.IGNORECASE):
        if any(match.start() < end and start < match.end() for start, end in spans):
            continue
        spans.append((match.start(), match.end()))
        occurrence_boxes = boxes()[match.start() : match.end()]
        already = placed() + rects
        completed, status = _pdf_complete_rects(match.group(), occurrence_boxes, already)
        rects += completed[len(already) :]
        count(status)
    return rects


def _propagate_on_image_page(
    variant: str,
    name: str,
    *,
    entity_type: str,
    page_index: int,
    page_text: str,
    ocr: tuple[list[tuple[int, int, dict]], float],
    spans: list[tuple[int, int]],
    already_covered: set,
) -> list[dict]:
    """Pass 2 of _detect_pdf on an image page (EXT-74): the occurrences of a
    confirmed name in the page's OCR text, not already located, as word boxes."""
    word_spans, zoom = ocr
    found: list[dict] = []
    for match in re.finditer(re.escape(variant), page_text, re.IGNORECASE):
        if any(match.start() < end and start < match.end() for start, end in spans):
            continue
        spans.append((match.start(), match.end()))
        entity = {"start": match.start(), "end": match.end(), "entity_type": entity_type}
        for detection in _image_page_detections([entity], word_spans, page_index, zoom, name):
            key = (page_index, tuple(detection["page_rect"]))
            if key in already_covered:
                continue
            already_covered.add(key)
            found.append(detection)
    return found


def _rect_iou(a: list[float], b: list[float]) -> float:
    """Computes the IoU (intersection over union) between two rectangles [x0, y0, x1, y1]."""
    ax0, ay0, ax1, ay1 = a
    bx0, by0, bx1, by1 = b
    ix0, iy0 = max(ax0, bx0), max(ay0, by0)
    ix1, iy1 = min(ax1, bx1), min(ay1, by1)
    inter = max(0, ix1 - ix0) * max(0, iy1 - iy0)
    area_a = max(0, ax1 - ax0) * max(0, ay1 - ay0)
    area_b = max(0, bx1 - bx0) * max(0, by1 - by0)
    union = area_a + area_b - inter
    return inter / union if union > 0 else 0.0


# perf/pdf-longs: height of the horizontal bands that index a page's
# rectangles for _cluster_detections, in PDF points (about one line of 9 to
# 12 pt text: a rectangle falls in one or two bands).
CLUSTER_BAND_POINTS = 16.0
# A rectangle taller than this many bands (a page is about 53 bands high) is
# compared with every other one instead of being filed in each band: a
# forged coordinate cannot make the index loop over millions of bands.
CLUSTER_MAX_BANDS = 256


def _overlap_candidates(page_dets: list[dict]):
    """For _cluster_detections (perf/pdf-longs): a function giving, for the
    detection at index i, the indexes j > i, in increasing order, of the
    detections whose rectangle shares a band of height CLUSTER_BAND_POINTS
    with its own. Two rectangles with no band in common do not overlap
    vertically: their IoU is 0, under any positive threshold, so the
    grouping is the same as comparing every pair (4.4 million comparisons
    for a dense 20-page PDF, about 14 s). A rectangle whose height is not a
    finite number between 0 and CLUSTER_MAX_BANDS bands is compared with
    every other one, as before."""
    bands: dict[int, list[int]] = {}
    everywhere: list[int] = []
    for index, detection in enumerate(page_dets):
        _, y0, _, y1 = detection["page_rect"]
        if not (math.isfinite(y0) and math.isfinite(y1)) or not 0 <= y1 - y0 <= CLUSTER_MAX_BANDS * CLUSTER_BAND_POINTS:
            everywhere.append(index)
            continue
        for band in range(math.floor(y0 / CLUSTER_BAND_POINTS), math.floor(y1 / CLUSTER_BAND_POINTS) + 1):
            bands.setdefault(band, []).append(index)

    def candidates(i: int) -> list[int]:
        if i in everywhere_set:
            return list(range(i + 1, len(page_dets)))
        _, y0, _, y1 = page_dets[i]["page_rect"]
        found = set(everywhere)
        for band in range(math.floor(y0 / CLUSTER_BAND_POINTS), math.floor(y1 / CLUSTER_BAND_POINTS) + 1):
            found.update(bands.get(band, ()))
        return sorted(j for j in found if j > i)

    everywhere_set = set(everywhere)
    return candidates


def _cluster_detections(detections: list[dict], iou_threshold: float = 0.3) -> list[dict]:
    """
    Groups detections whose rectangles overlap significantly
    (typically: several different recognizers detecting the same
    piece of text, e.g. generic NER + a custom pattern on the
    same name). Without this grouping, two invisibly overlapping zones
    can exist at the same spot: clicking one to exclude it
    leaves the other active, and the zone appears to "not un-redact".

    Each cluster exposes a single clickable id on the browser side, but keeps
    the list of all underlying detection ids for exclusion purposes.
    """
    by_page: dict[int, list[dict]] = {}
    for d in detections:
        by_page.setdefault(d["page"], []).append(d)

    clusters = []
    for page, page_dets in by_page.items():
        used = [False] * len(page_dets)
        overlapping = _overlap_candidates(page_dets) if iou_threshold > 0 else None
        for i, d in enumerate(page_dets):
            if used[i]:
                continue
            group = [d]
            used[i] = True
            later = range(i + 1, len(page_dets)) if overlapping is None else overlapping(i)
            for j in later:
                if used[j]:
                    continue
                if _rect_iou(d["page_rect"], page_dets[j]["page_rect"]) >= iou_threshold:
                    group.append(page_dets[j])
                    used[j] = True

            x0 = min(g["display_rect"][0] for g in group)
            y0 = min(g["display_rect"][1] for g in group)
            x1 = max(g["display_rect"][2] for g in group)
            y1 = max(g["display_rect"][3] for g in group)
            group_key = next((g.get("group_key") for g in group if g.get("group_key")), None)
            clusters.append(
                {
                    "id": uuid.uuid4().hex[:12],
                    "page": page,
                    "display_rect": [x0, y0, x1, y1],
                    "entity_types": sorted({g["entity_type"] for g in group}),
                    "member_ids": [g["id"] for g in group],
                    "group_key": group_key,
                }
            )

    return clusters


# ---------------------------------------------------------------------------
# Image (PNG/JPEG) - input validation, OCR + PII detection
# ---------------------------------------------------------------------------

OCR_LANGUAGE = "fra"

# Absolute path rather than a plain $PATH lookup (pytesseract's
# default behavior, `tesseract_cmd = "tesseract"`): defense in
# depth against a PATH hijack, even though the read-only root
# filesystem (see docker-compose.yml, `read_only: true`) already makes
# this vector impractical — no PATH directory is writable
# at runtime. The Debian `tesseract-ocr` package (see Dockerfile) always
# installs the binary at this location.
pytesseract.pytesseract.tesseract_cmd = "/usr/bin/tesseract"

# First code path of this application to launch a subprocess
# (see seccomp/README.md): without an explicit time bound, a
# blocking `subprocess.Popen` can run indefinitely on a
# pathological/adversarial image, entirely bypassing the
# `_check_detection_deadline` safety net (which only runs AFTER
# OCR returns) — same design flaw as the one already fixed for
# Presidio calls (explicit `timeout=30` in `_analyze_text`), now
# applied symmetrically here.
MAX_OCR_SECONDS = int(os.environ.get("MAX_OCR_SECONDS", "60"))

# Tesseract page segmentation mode. The engine default (3, automatic
# layout analysis) splits column-aligned monospace screenshots (Suricata/
# Snort logs) into separate column blocks and silently DROPS the rightmost
# region: on a real log screenshot, 24 of 26 IP occurrences never reached
# Presidio at all (confirmed on the raw Tesseract output, before any text
# reconstruction). 6 (single uniform block) keeps each visual line whole. Restricted to modes that actually return text: a mode such as 0
# (orientation detection only) would yield no words, i.e. a silent "no
# detection" verdict — fail closed at startup instead.
_OCR_ALLOWED_PSM = {3, 4, 6, 11}
OCR_PSM = int(os.environ.get("OCR_PSM", "6"))
if OCR_PSM not in _OCR_ALLOWED_PSM:
    raise RuntimeError(f"OCR_PSM={OCR_PSM} invalide, valeurs acceptées : {sorted(_OCR_ALLOWED_PSM)}")

# Upscaling factor applied before OCR: screen captures typically use
# ~11px fonts, below the glyph height Tesseract's LSTM model is trained
# on. Capped so that the upscaled image never exceeds MAX_IMAGE_PIXELS
# (see _prepare_image_for_ocr): the worst case sent to tesseract stays
# the one that already existed before this upscaling (in grayscale,
# i.e. 1 byte/pixel instead of 3).
OCR_MAX_UPSCALE = 2.0


def _open_and_validate_image(raw: bytes) -> "Image.Image":
    """
    Phase 1 - input validation for an uploaded PNG/JPEG image: same
    security requirement as for images embedded in a PDF (see
    _check_page_images_sane / CVE-2026-3308) — declared dimensions are
    read BEFORE any full pixel decoding. `Image.open()` only
    reads the format header (IHDR block for PNG, SOF marker for JPEG)
    to determine `img.size`; compressed pixel data is only
    decoded on the first actual access (`.load()`, `.getdata()`...), never
    by `Image.open()` alone.
    """
    try:
        with warnings.catch_warnings():
            # Pillow's built-in DecompressionBombWarning only covers the
            # 1x-2x threshold zone (silent by default, not an error) —
            # we enforce our own strict rejection right after for this
            # intermediate case, instead of letting it through with a mere
            # warning.
            warnings.simplefilter("ignore", Image.DecompressionBombWarning)
            img = Image.open(io.BytesIO(raw))
            width, height = img.size
            image_format = img.format
    except Image.DecompressionBombError as exc:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["image_dimension_limit_bomb"],
        ) from exc
    except (PILUnidentifiedImageError, OSError, ValueError, SyntaxError) as exc:
        raise HTTPException(status_code=400, detail=STRINGS["image_unreadable"]) from exc

    if width <= 0 or height <= 0 or width * height > MAX_IMAGE_PIXELS:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["image_dimension_limit_pixels"].format(max_pixels=MAX_IMAGE_PIXELS),
        )
    if image_format not in ("PNG", "JPEG"):
        # Should never happen: _detect_file_kind has already validated the
        # binary signature — safety net in case another format
        # sharing a close signature is ever misrouted to "image".
        raise HTTPException(status_code=400, detail=STRINGS["image_format_unrecognized"])

    return img


def _prepare_image_for_ocr(img: "Image.Image", max_upscale: float = OCR_MAX_UPSCALE) -> tuple["Image.Image", float]:
    """
    Grayscale + upscale (LANCZOS) + inversion of dark backgrounds, before
    OCR only — the image that is later redacted and returned is never
    touched. Returns the prepared image and the scale factor actually
    applied, so that _run_ocr can bring the word boxes back to the
    original image's coordinates.

    Transparent images are flattened onto white first: a plain
    convert("L") would map a transparent background (usually stored as
    black RGB) to black and make dark text invisible — a silent false
    negative.

    Inversion: Tesseract recognizes dark text on a light background
    better; dark-theme terminal captures (light text on dark) are
    therefore inverted when the mean luminance is below mid-gray.
    """
    if img.mode in ("RGBA", "LA") or (img.mode == "P" and "transparency" in img.info):
        rgba = img.convert("RGBA")
        flat = Image.new("RGB", rgba.size, (255, 255, 255))
        flat.paste(rgba, mask=rgba.getchannel("A"))
        gray = flat.convert("L")
    else:
        gray = img.convert("L")

    width, height = gray.size
    scale = min(max_upscale, math.sqrt(MAX_IMAGE_PIXELS / (width * height)))
    scale = max(scale, 1.0)  # never downscale: would only degrade OCR
    if scale > 1.0:
        gray = gray.resize((int(width * scale), int(height * scale)), Image.LANCZOS)

    if ImageStat.Stat(gray).mean[0] < 128:
        gray = ImageOps.invert(gray)
    return gray, scale


def _run_ocr(img: "Image.Image", max_upscale: float = OCR_MAX_UPSCALE) -> list[dict]:
    """
    Runs pytesseract.image_to_data (not image_to_string): returns the text
    AND the position (bounding box in pixels) of each recognized word, with
    lang="fra" — essential for French text to be correctly recognized
    (accents), see Dockerfile for the language data package.
    Fails closed: any OCR engine error is a clean error (never
    a raw traceback), never an implicit "no detection" verdict.
    `timeout=MAX_OCR_SECONDS` (see above) bounds the `tesseract`
    subprocess: beyond that, pytesseract terminates it cleanly (SIGTERM then
    SIGKILL, see its `kill()` function) and raises a RuntimeError, never a
    zombie process or a request blocked indefinitely.

    OCR runs on _prepare_image_for_ocr's output (grayscale, upscaled,
    dark backgrounds inverted) with `--psm OCR_PSM`; the returned boxes are
    brought back to the ORIGINAL image's coordinates, rounded outward
    (floor on the top-left corner, ceil on the bottom-right one) so that a
    redaction box can never end up smaller than the word it must cover.
    A PDF page read as an image (EXT-74) is already rendered at 300 dpi:
    it passes `max_upscale=1.0` (no upscaling, glyphs are tall enough).
    """
    prepared, scale = _prepare_image_for_ocr(img, max_upscale)
    try:
        data = pytesseract.image_to_data(
            prepared,
            lang=OCR_LANGUAGE,
            config=f"--psm {OCR_PSM}",
            output_type=pytesseract.Output.DICT,
            timeout=MAX_OCR_SECONDS,
        )
    except pytesseract.TesseractNotFoundError as exc:
        log.error("Binaire tesseract introuvable : %s", exc)
        raise HTTPException(status_code=503, detail=STRINGS["ocr_engine_unavailable"]) from exc
    except pytesseract.TesseractError as exc:
        log.warning("Échec de l'OCR : %s", exc)
        raise HTTPException(status_code=400, detail=STRINGS["ocr_analysis_failed"]) from exc
    except RuntimeError as exc:
        # pytesseract raises a bare RuntimeError (not TesseractError, caught
        # separately above even though it inherits from it) with the fixed
        # message "Tesseract process timeout" on timeout — see
        # pytesseract.timeout_manager.
        log.warning("Timeout OCR après %ss : %s", MAX_OCR_SECONDS, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["ocr_timeout"].format(max_seconds=MAX_OCR_SECONDS),
        ) from exc

    words: list[dict] = []
    for i in range(len(data.get("text", []))):
        text = data["text"][i]
        if not text or not text.strip():
            # Tesseract also returns bounding-box entries for
            # structural levels (block/paragraph/line) with no actual text —
            # we only keep words that were actually recognized.
            continue
        left = math.floor(data["left"][i] / scale)
        top = math.floor(data["top"][i] / scale)
        right = math.ceil((data["left"][i] + data["width"][i]) / scale)
        bottom = math.ceil((data["top"][i] + data["height"][i]) / scale)
        words.append(
            {
                "text": text,
                "left": left,
                "top": top,
                "width": right - left,
                "height": bottom - top,
                "block_num": data["block_num"][i],
                "par_num": data["par_num"][i],
                "line_num": data["line_num"][i],
                # Tesseract's confidence (0-100): the quality gate of a PDF page
                # read as an image (page_reading, D-071).
                "conf": float(data["conf"][i]),
            }
        )
    return words


def _build_ocr_text(words: list[dict]) -> tuple[str, list[tuple[int, int, dict]]]:
    """
    Rebuilds the full text from the OCR words (space separator within
    a single line, line break between two different lines/paragraphs/
    blocks), keeping for each word its character span (start,
    end) in this rebuilt text — lets us later find the
    bounding box(es) corresponding to an entity detected by character offset
    (see _map_entities_to_word_boxes), same principle as the
    page/rectangle mapping already done for the PDF.
    """
    parts: list[str] = []
    spans: list[tuple[int, int, dict]] = []
    pos = 0
    prev_key = None
    for word in words:
        key = (word["block_num"], word["par_num"], word["line_num"])
        if prev_key is not None:
            sep = "\n" if key != prev_key else " "
            parts.append(sep)
            pos += len(sep)
        start = pos
        parts.append(word["text"])
        pos += len(word["text"])
        spans.append((start, pos, word))
        prev_key = key
    return "".join(parts), spans


def _map_entities_to_word_boxes(entities: list[dict], spans: list[tuple[int, int, dict]]) -> list[dict]:
    """
    Converts each detected entity (character offset in the rebuilt OCR
    text) into one or more detections in pixel coordinates — an
    entity can span several OCR words (e.g. "Jean Durand"), each
    producing its own bounding box, later grouped by
    _cluster_detections just like for the PDF.
    """
    detections: list[dict] = []
    for entity in entities:
        e_start, e_end = entity["start"], entity["end"]
        entity_type = entity.get("entity_type", "UNKNOWN")
        for w_start, w_end, word in spans:
            if w_end <= e_start or w_start >= e_end:
                continue
            rect = [
                float(word["left"]),
                float(word["top"]),
                float(word["left"] + word["width"]),
                float(word["top"] + word["height"]),
            ]
            detections.append(
                {
                    "id": uuid.uuid4().hex[:12],
                    "page": 0,
                    "entity_type": entity_type,
                    "group_key": None,
                    "page_rect": rect,
                    "display_rect": rect,
                }
            )
    return detections


# EXT-78 (D-072): the screen captures this upscaling was made for (~11 px
# fonts) are small images; a photo of a document is not. Measured on a
# 12 Mpx photo of a letter: upscaled, 4.1 s and 5 of its 6 values read;
# not upscaled, 2.0 s and 6 of 6. A 1920 x 1080 capture keeps its upscaling.
IMAGE_UPSCALE_MAX_PIXELS = 4_000_000


def _image_ocr_upscale(size: tuple[int, int]) -> float:
    return OCR_MAX_UPSCALE if size[0] * size[1] <= IMAGE_UPSCALE_MAX_PIXELS else 1.0


def _detect_image(img: "Image.Image", theme: dict | None = None) -> list[dict]:
    """The detections of _read_and_detect_image, without the reading's verdict."""
    return _read_and_detect_image(img, theme)[0]


def _read_and_detect_image(img: Image.Image, theme: dict | None = None) -> tuple[list[dict], bool]:
    """
    Detects sensitive entities in an image without redacting them. The
    image is read like a PDF page read as an image (EXT-78, D-072,
    page_reading): orientation, deskew, a second thresholded reading. The
    text goes through the project's EXISTING analysis function
    (_analyze_normalized) before each entity is remapped to its word boxes.
    `img` is upright (its EXIF orientation applied by _handle_detect_image).

    Returns the detections and whether the image has NO READABLE TEXT
    (reading insufficient, or no word at all, blank included): D-073, such
    an image is not refused (a photo of a person or an object has nothing to
    read, and the OCR cannot tell it from an unreadable one) but the result
    is generated only once the reviewer has ticked the confirmation box.
    """
    detection_start = time.time()
    gray, _ = _prepare_image_for_ocr(img, 1.0)
    upscale = _image_ocr_upscale(img.size)
    # The orientation detection reads the image at the OCR's scale halved, as
    # for a PDF page (300 dpi halved): a 3 Mpx photo halved was too small for
    # it (no answer, the upside-down letter refused).
    reading = page_reading.read_page(
        gray, lambda im: _run_ocr(im, max_upscale=upscale), lambda im: _osd_rotation(im, min(1.0, 0.5 * upscale))
    )
    unreadable = not reading.sufficient
    if unreadable:
        log.warning(
            "Aucun texte lisible dans une image (D-073), confirmation de l'agent exigée : %d mot(s), "
            "confiance moyenne %.1f, part de mots reconnus %.2f, étapes %s",
            len(reading.words),
            reading.mean_confidence,
            reading.recognized_share,
            list(reading.steps),
        )
    if not reading.words:
        return [], unreadable
    if reading.steps:
        log.info("Lecture d'une image (D-072) : étapes %s", list(reading.steps))
    _check_detection_deadline(detection_start)

    text, spans = _build_ocr_text(reading.words)
    # Same normalizations as for the PDF; the offsets returned refer to
    # `text`, so they remain valid for remapping onto its word spans.
    entities = _analyze_normalized(text, theme=theme)
    return _map_entities_to_word_boxes(entities, spans), unreadable


NOTE_RELTYPES = {
    "footnote": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/footnotes",
    "endnote": "http://schemas.openxmlformats.org/officeDocument/2006/relationships/endnotes",
}

COMMENT_RELTYPES = {
    "http://schemas.openxmlformats.org/officeDocument/2006/relationships/comments",
    "http://schemas.microsoft.com/office/2011/relationships/commentsExtended",
    "http://schemas.microsoft.com/office/2011/relationships/commentsIds",
    "http://schemas.microsoft.com/office/2018/08/relationships/commentsExtensible",
}

THUMBNAIL_RELTYPE = "http://schemas.openxmlformats.org/package/2006/relationships/metadata/thumbnail"

IMAGE_RELTYPE = "http://schemas.openxmlformats.org/officeDocument/2006/relationships/image"


def _flatten_revisions_in(root) -> int:
    """
    "Accepts" all tracked-changes revisions in a given XML root
    element: insertions (w:ins) are unwrapped (the
    inserted text becomes a normal run), deletions (w:del) and
    source moves (w:moveFrom) are removed entirely.

    Necessary because python-docx exposes no high-level API for this —
    and especially because the text of a tracked deletion otherwise
    remains present indefinitely in the XML, invisible to `paragraph.runs` and
    therefore to the rest of the detection pipeline (leak confirmed by testing
    during the security audit: a name and a date deleted in tracked-changes
    mode survived intact all the way through to the final "anonymized" file).
    """
    count = 0
    # A row deleted in tracked changes: its mark only is in w:del, the row itself must go (D-082).
    for row in list(root.iter(qn("w:tr"))):
        if row.find(f"{qn('w:trPr')}/{qn('w:del')}") is not None and row.getparent() is not None:
            row.getparent().remove(row)
            count += 1
    for del_elem in list(root.iter(qn("w:del"))):
        parent = del_elem.getparent()
        if parent is not None:
            parent.remove(del_elem)
            count += 1
    for ins_elem in list(root.iter(qn("w:ins"))):
        parent = ins_elem.getparent()
        if parent is None:
            continue
        index = list(parent).index(ins_elem)
        for child in list(ins_elem):
            parent.insert(index, child)
            index += 1
        parent.remove(ins_elem)
        count += 1
    for move_from in list(root.iter(qn("w:moveFrom"))):
        parent = move_from.getparent()
        if parent is not None:
            parent.remove(move_from)
            count += 1
    for move_to in list(root.iter(qn("w:moveTo"))):
        parent = move_to.getparent()
        if parent is None:
            continue
        index = list(parent).index(move_to)
        for child in list(move_to):
            parent.insert(index, child)
            index += 1
        parent.remove(move_to)
        count += 1
    return count


def _unwrap_hyperlinks_in(root, part) -> tuple[int, int]:
    """
    Unwraps all <w:hyperlink> elements in a given XML root element: the
    displayed text becomes a normal run again (so it's analyzed by the
    detection pipeline like any other text, since `paragraph.runs` doesn't
    descend into a <w:hyperlink> — leak confirmed by testing), and the relation
    to the target (URL/mailto, potentially carrying identifying
    data) is removed — not just detached from the body of the
    text: the target otherwise remained present and extractable in the
    file's relations even after the visible link was removed.
    """
    unwrapped = 0
    dropped_rels = 0
    for hyperlink_elem in list(root.iter(qn("w:hyperlink"))):
        rid = hyperlink_elem.get(qn("r:id"))
        parent = hyperlink_elem.getparent()
        if parent is None:
            continue
        index = list(parent).index(hyperlink_elem)
        for child in list(hyperlink_elem):
            parent.insert(index, child)
            index += 1
        parent.remove(hyperlink_elem)
        unwrapped += 1
        if rid:
            try:
                part.drop_rel(rid)
                dropped_rels += 1
            except KeyError:
                pass  # relation already absent/shared, nothing to do
    return unwrapped, dropped_rels


def _wipe_comments(document: WordDocument) -> int:
    """
    Removes all comments from a document: the markers in the
    body (w:commentRangeStart/End, the run containing w:commentReference) and
    the comment part(s) themselves. No removal API
    exists in python-docx (only add_comment) — full removal
    rather than redacting the content: even a partially masked comment
    would reveal that an internal discussion was about a specific
    person, a partial leak of the shape of the exchange even
    without the name.
    """
    count = 0
    root = document.element
    for tag in ("commentRangeStart", "commentRangeEnd"):
        for elem in list(root.iter(qn(f"w:{tag}"))):
            parent = elem.getparent()
            if parent is not None:
                parent.remove(elem)
    for ref in list(root.iter(qn("w:commentReference"))):
        run = ref.getparent()
        parent = run.getparent() if run is not None else None
        if parent is not None and run is not None:
            parent.remove(run)
            count += 1

    part = document.part
    for rid in [rid for rid, rel in list(part.rels.items()) if rel.reltype in COMMENT_RELTYPES]:
        part.drop_rel(rid)
    return count


def _wipe_docx_thumbnail(document: WordDocument) -> int:
    """
    Removes the document thumbnail (docProps/thumbnail.jpeg), never
    analyzed by the pipeline (text only): a .docx actually
    saved by Word (unlike a fixture generated by
    python-docx) can embed an actual rendering of the first page in
    pixels, if the "Save thumbnail" option was ever enabled at some
    point — potentially identifying text visible in image form, never
    otherwise read or redacted. The relation to this part is stored
    at the package root level (_rels/.rels, reltype "metadata/thumbnail"),
    not in word/_rels/document.xml.rels like the usual body
    relations — hence access via document.part.package.rels rather than
    document.part.rels. Full removal (same logic as _wipe_comments):
    this is not analyzable text, the only safe protection is to not
    carry this part over into the output file. Verified that the
    part does indeed disappear from the output zip and that the document
    remains openable.
    """
    package = document.part.package
    to_drop = [rid for rid, rel in list(package.rels.items()) if rel.reltype == THUMBNAIL_RELTYPE]
    for rid in to_drop:
        del package.rels[rid]
    return len(to_drop)


def _wipe_core_properties(document: WordDocument) -> int:
    """
    Clears metadata fields likely to carry an identity
    (author, last modified by, comment/subject/keywords/category of the
    document). Unlike the body text, these are structured fields
    whose nature is known by convention — no need to run them
    through NER, we already know that "author" is always a name.
    """
    props = document.core_properties
    count = 0
    for field in ("author", "last_modified_by", "comments", "subject", "keywords", "category"):
        if getattr(props, field, None):
            setattr(props, field, "")
            count += 1
    return count


def _get_note_part(document: WordDocument, note_kind: str):
    """
    Returns (part, root) for the footnotes/endnotes part, or
    (None, None) if absent. `root` is an lxml tree freshly parsed
    from part.blob — this part is not a standard XmlPart (no
    .element attribute, no live view), so any modification must
    be explicitly written back into part._blob before saving, see
    _save_note_parts.
    """
    reltype = NOTE_RELTYPES[note_kind]
    for rel in document.part.rels.values():
        if rel.reltype == reltype:
            part = rel.target_part
            return part, parse_xml(part.blob)
    return None, None


def _collect_docx_image_parts(document: WordDocument) -> list:
    """
    Returns the list of distinct image parts displayed from the
    body, headers/footers, and footnotes/endnotes —
    the same parts already traversed for text, see _iter_docx_paragraphs.
    A relation that no element of its part uses draws nothing: its picture
    is left out (EXT-94, _undisplayed_docx_images).
    Covers both "inline" (wp:inline) and floating
    (wp:anchor) images: the search happens at the OPC relations
    level (image reltype), not via document.inline_shapes which only exposes the
    first case.

    Deduplicated by partname (`/word/media/imageN.ext`): the same image
    referenced twice (the same relation reused in two places, or two
    distinct relations pointing to an identical object after
    deduplication already done by Word) appears only once on the review side.
    Accepted consequence: checking such an image does redact all
    occurrences at once (safe behavior — over-redacting is never
    the problem, unlike the reverse).
    """
    return _docx_image_parts(document)[0]


def _docx_image_parts(document: WordDocument) -> tuple[list, set]:
    """The displayed image parts, and the part names of the pictures drawn nowhere."""
    parts_to_scan = [document.part]
    seen_part_ids = {id(document.part)}
    for section in document.sections:
        for header_or_footer in (section.header, section.footer):
            if header_or_footer is not None and id(header_or_footer.part) not in seen_part_ids:
                seen_part_ids.add(id(header_or_footer.part))
                parts_to_scan.append(header_or_footer.part)
    for _, part in hidden_content.header_footer_parts(document):  # first-page and even-page ones (EXT-82)
        if id(part) not in seen_part_ids:
            seen_part_ids.add(id(part))
            parts_to_scan.append(part)
    for note_kind in NOTE_RELTYPES:
        note_part, _root = _get_note_part(document, note_kind)
        if note_part is not None:
            parts_to_scan.append(note_part)

    images_by_partname = {}
    note_parts = {kind: _get_note_part(document, kind) for kind in NOTE_RELTYPES}
    for part in docx_objects.image_parts(document, {k: v for k, v in note_parts.items() if v[0] is not None}):
        images_by_partname[part.partname] = part
    undisplayed = {}
    for part in parts_to_scan:
        unused = hidden_content.undisplayed_image_ids(part)
        for rid, rel in part.rels.items():
            if rel.reltype == IMAGE_RELTYPE and not rel.is_external:
                target = undisplayed if rid in unused else images_by_partname
                target[rel.target_part.partname] = rel.target_part
    return list(images_by_partname.values()), {name for name in undisplayed if name not in images_by_partname}


def _undisplayed_docx_images(document: WordDocument) -> int:
    """EXT-94: pictures related to the document but drawn nowhere. Not offered
    for review, since D-082 removes them from the final file; the reviewer is
    told how many (docx_hidden_images_note)."""
    return len(_docx_image_parts(document)[1])


_DOCX_IMAGE_PLACEHOLDER_FORMATS = {"image/png": "png", "image/jpeg": "jpg", "image/jpg": "jpg"}


def _black_placeholder_image_bytes(content_type: str) -> bytes:
    """
    Solid black 64x64 image, generated on the fly with PyMuPDF (already a
    project dependency — no need for Pillow). Word resizes the
    display according to the dimensions declared in the document's XML
    (<a:ext cx=".." cy="..">), so the replacement file's pixel
    size does not need to match the original.

    Re-encoded in the same format as the original for png/jpeg (the vast
    majority of pasted screenshots/photos). For any other format
    (gif/bmp/tiff/wmf/emf...), a PNG is used anyway, WITHOUT changing
    the part's declared type — accepted, documented mismatch: rare
    in practice for this use case, and the security guarantee (original
    bytes unrecoverable) holds in all cases; only Word's rendering
    fidelity can suffer for these exotic formats.
    """
    pix = fitz.Pixmap(fitz.csRGB, fitz.IRect(0, 0, 64, 64))
    pix.set_rect(pix.irect, (0, 0, 0))
    fmt = _DOCX_IMAGE_PLACEHOLDER_FORMATS.get((content_type or "").lower(), "png")
    return pix.tobytes(fmt)


def _apply_docx_image_redactions(document: WordDocument, redacted_partnames: set) -> int:
    """
    Replaces the binary content of each selected image with a solid
    black square — same guarantee as manual PDF redaction
    (_apply_manual_redactions): the original byte must not survive anywhere
    in the output file. Unlike PDF (incremental save by
    default, requiring garbage=4/clean=True to purge
    pre-redaction objects), DOCX/OPC writing rewrites each part
    exactly once from its current blob (OpcPackage.save via
    iter_parts, derived from the live relationship graph) — no
    additional purge needed here.

    WHOLE-IMAGE granularity, not a precise pixel area like for PDF:
    DOCX exposes no fixed layout in coordinates without a full
    rendering engine, so drawing a precise rectangle isn't possible here.
    """
    if not redacted_partnames:
        return 0
    count = 0
    for part in _collect_docx_image_parts(document):
        if str(part.partname) in redacted_partnames:
            part._blob = _black_placeholder_image_bytes(part.content_type)
            count += 1
    return count


def _docx_object_name(item: dict) -> str:
    """ "Chart, page 2 (estimated)", "SmartArt, header"."""
    if item["page"] is not None:
        place = STRINGS["docx_object_page"].format(page=item["page"])
    else:
        place = STRINGS.get(f"docx_block_label_{item['location']}", item["location"])
    return f"{STRINGS['docx_object_kind_' + item['kind']]}, {place}"


def _build_docx_objects_review_section(objects: list[dict]) -> str:
    """EXT-83 (D-084): each chart or SmartArt with its text, to be removed
    unless unchecked; keeping one where something was detected asks for the
    confirmation (checked again by _checked_kept_objects)."""
    if not objects:
        return ""
    names = "; ".join(_docx_object_name(item) for item in objects)
    cards = []
    for item in objects:
        pieces, position = [], 0
        for zone in sorted(item["zones"], key=lambda z: z["start"]):
            pieces.append(html.escape(item["text"][position : zone["start"]]))
            types = html.escape(", ".join(zone["entity_types"]))
            pieces.append(f'<mark title="{types}">{html.escape(item["text"][zone["start"] : zone["end"]])}</mark>')
            position = zone["end"]
        pieces.append(html.escape(item["text"][position:]))
        text = "".join(pieces) if item["text"] else html.escape(STRINGS["docx_object_no_text"])
        confirm = (
            f'<p class="docx-object-confirm" hidden style="color:#842029;"><label><input type="checkbox" required '
            f'data-object="{item["index"]}"> {html.escape(STRINGS["docx_object_confirm_label"])}</label></p>'
            if item["zones"]
            else (
                # D-092: asked only once a term the reviewer added appears in this object.
                f'<p class="docx-object-confirm" data-term-only="1" hidden style="color:#842029;"><label>'
                f'<input type="checkbox" required data-object="{item["index"]}"> '
                f"{html.escape(STRINGS['docx_object_term_confirm_label'])}</label></p>"
                if ENABLE_MANUAL_TERMS
                else ""
            )
        )
        cards.append(
            f'<div class="docx-object" style="border-top:1px solid #ddd; padding:8px 0;">'
            f'<label><input type="checkbox" class="docx-object-remove" data-object="{item["index"]}" checked '
            f'onchange="toggleObject(this)"> {html.escape(STRINGS["docx_object_remove_label"])} '
            f"<strong>{html.escape(_docx_object_name(item))}</strong></label>{confirm}"
            f'<div style="white-space:pre-wrap; max-height:14em; overflow:auto; color:#444;">{text}</div></div>'
        )
    return f"""
    <div id="docx-objects" style="border:1px solid #ddd; border-radius:4px; padding:12px; margin-bottom:16px;">
      <p role="alert" style="margin-top:0; color:#664d03; background:#fff3cd; padding:8px 12px;">
        {html.escape(STRINGS["docx_objects_warning"].format(objects=names))}</p>
      {"".join(cards)}
    </div>
    """


def _checked_kept_objects(
    job: dict, kept_ids: str, confirmed_ids: str, term_objects: frozenset[int] = frozenset()
) -> set[int]:
    """The objects to keep, refused (400) when unknown, or when something was
    detected in one of them, or a term the reviewer added appears in it
    (D-092), and the reviewer did not confirm it: never the browser's word alone."""
    objects = {str(item["index"]): item for item in job.get("review", {}).get("objects", [])}
    kept = {i for i in kept_ids.split(",") if i}
    confirmed = {i for i in confirmed_ids.split(",") if i}
    if not kept <= objects.keys():
        raise HTTPException(status_code=400, detail=STRINGS["docx_object_unknown"])
    if any((objects[i]["zones"] or int(i) in term_objects) and i not in confirmed for i in kept):
        raise HTTPException(status_code=400, detail=STRINGS["docx_object_confirmation_required"])
    return {int(i) for i in kept}


def _build_docx_images_review_section(document: WordDocument, hidden_images: int = 0) -> str:
    """
    Builds the "document images" section of the DOCX review screen:
    one checkbox per distinct image, UNCHECKED by default — a
    manual, opt-in mechanism, same logic as manual PDF zones (nothing is
    redacted without explicit user action, since these images are
    not analyzed by NER, see the warning displayed just before).
    """
    parts = _collect_docx_image_parts(document)[:MAX_DOCX_IMAGES]
    note = STRINGS["docx_hidden_images_note"].format(count=hidden_images)
    hidden_note = f'<p style="color:#a15c00; font-size:0.85em;">{note}</p>' if hidden_images else ""
    if not parts:
        return hidden_note

    cards = []
    for part in parts:
        image_id = html.escape(str(part.partname))
        blob = part.blob
        size_kb = len(blob) / 1024
        content_type = part.content_type or "application/octet-stream"
        if len(blob) <= MAX_DOCX_IMAGE_PREVIEW_BYTES:
            b64 = base64.b64encode(blob).decode("ascii")
            preview = (
                f'<img src="data:{html.escape(content_type)};base64,{b64}" '
                f'style="max-width:180px; max-height:180px; display:block; border:1px solid #ccc;">'
            )
        else:
            preview = (
                '<div style="width:180px; height:100px; display:flex; align-items:center; '
                "justify-content:center; border:1px dashed #999; color:#666; font-size:0.8em; "
                f'text-align:center;">{STRINGS["docx_image_preview_unavailable"].format(size_kb=f"{size_kb:.0f}")}</div>'
            )
        size_suffix = STRINGS["docx_image_size_suffix"].format(
            content_type=html.escape(content_type), size_kb=f"{size_kb:.0f}"
        )
        cards.append(f"""
        <label style="display:inline-block; margin:8px 12px 8px 0; text-align:center; cursor:pointer; vertical-align:top;">
          {preview}
          <div style="margin-top:4px; font-size:0.85em;">
            <input type="checkbox" class="docx-image-checkbox" data-image-id="{image_id}">
            {STRINGS["docx_image_redact_label"]} <span style="color:#888;">{size_suffix}</span>
          </div>
        </label>
        """)

    return f"""
    <div style="margin: 0 0 16px 0; padding:12px; background:#f8f8f8; border-radius:4px;">
      <p style="margin-top:0;">{STRINGS["docx_images_found_intro"].format(count=len(parts))}</p>
      {"".join(cards)}
      {hidden_note}
    </div>
    """


def _save_note_parts(note_parts: dict) -> None:
    """Rewrites the blob of footnote/endnote parts after
    their paragraphs are modified — necessary before document.save(),
    see _get_note_part."""
    for part, root in note_parts.values():
        part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def _iter_docx_paragraphs(document: WordDocument):
    """
    Walks all paragraphs of a document in a deterministic order
    that is STABLE across two successive openings of the same file
    (essential for matching the same block indices between
    detection and finalization).

    Covers: body, table cells (recursive), headers and footers
    of each section, footnotes and endnotes. On EVERY
    part traversed (body, headers/footers, notes), tracked
    changes are flattened and hyperlinks are unwrapped BEFORE
    paragraph extraction — see _flatten_revisions_in /
    _unwrap_hyperlinks_in for why (leaks confirmed by
    the security audit, otherwise invisible to `paragraph.runs`).

    Returns (blocks, note_parts):
      - blocks: list of [(label, paragraph, table_ref), ...].
      - note_parts: dict {"footnote"|"endnote": (part, root)} for the
        parts whose content was included — MUST BE PASSED BACK TO
        _save_note_parts after editing the runs, before document.save().

    Not included: the charts and SmartArt (docx_objects.py, EXT-83), nor images embedded in the
    body (`<w:drawing>`) — python-docx doesn't expose it / it isn't
    text analyzable by NER. Comments, metadata, and the
    document thumbnail are not redacted but entirely removed
    upstream during finalization (_wipe_comments / _wipe_core_properties /
    _wipe_docx_thumbnail), so they're never presented for review either.
    """
    blocks = []

    _flatten_revisions_in(document.element)
    _unwrap_hyperlinks_in(document.element, document.part)
    hidden_styles = hidden_content.hidden_style_ids(document)
    hidden_content.flatten_docx_root(document.element, hidden_styles)
    header_footer_parts = hidden_content.header_footer_parts(document)
    for _, part in header_footer_parts:
        _flatten_revisions_in(part.element)
        _unwrap_hyperlinks_in(part.element, part)
        hidden_content.flatten_docx_root(part.element, hidden_styles)

    # `label` is a language-neutral internal identifier, not display text:
    # it is translated only at render time via STRINGS["docx_block_label_*"]
    # (see _handle_detect_docx) — "body" is the one exception, never
    # displayed (see the `label != "body"` check there).
    for p in document.paragraphs:
        blocks.append(("body", p, None))

    for table in document.tables:
        table_id = id(table)
        for row_idx, row in enumerate(table.rows):
            for col_idx, cell in enumerate(row.cells):
                for p in cell.paragraphs:
                    blocks.append(("table", p, (table_id, row_idx, col_idx)))
                for nested_table in cell.tables:
                    for nested_row in nested_table.rows:
                        for nested_cell in nested_row.cells:
                            for p in nested_cell.paragraphs:
                                blocks.append(("table", p, None))

    for section in document.sections:
        if section.header is not None:
            _flatten_revisions_in(section.header.part.element)
            _unwrap_hyperlinks_in(section.header.part.element, section.header.part)
            for p in section.header.paragraphs:
                blocks.append(("header", p, None))
        if section.footer is not None:
            _flatten_revisions_in(section.footer.part.element)
            _unwrap_hyperlinks_in(section.footer.part.element, section.footer.part)
            for p in section.footer.paragraphs:
                blocks.append(("footer", p, None))

    note_parts = {}
    note_labels = {"footnote": "footnote", "endnote": "endnote"}
    for note_kind, label in note_labels.items():
        part, root = _get_note_part(document, note_kind)
        if root is None:
            continue
        _flatten_revisions_in(root)
        _unwrap_hyperlinks_in(root, part)
        hidden_content.flatten_docx_root(root, hidden_styles)
        note_parts[note_kind] = (part, root)
        for note_elem in root.findall(qn(f"w:{note_kind}")):
            if note_elem.get(qn("w:id")) in ("-1", "0"):
                continue
            for p_elem in note_elem.findall(qn("w:p")):
                blocks.append((label, Paragraph(p_elem, document.part), None))

    # EXT-82 (D-082): the paragraphs python-docx does not list were displayed by Word but neither analyzed
    # nor shown to the reviewer: text boxes, first-page and even-page headers, tables of a header or a note.
    seen = {block[1]._p for block in blocks}
    blocks += [("body", p, None) for p in hidden_content.unread_paragraphs(document.element, seen, document.part)]
    for label, part in header_footer_parts:
        blocks += [(label, p, None) for p in hidden_content.unread_paragraphs(part.element, seen, part)]
    for note_kind, (_, root) in note_parts.items():
        blocks += [
            (note_labels[note_kind], p, None) for p in hidden_content.unread_paragraphs(root, seen, document.part)
        ]

    return blocks, note_parts


def _cluster_text_detections(detections: list[dict]) -> list[dict]:
    """
    Groups detections whose character ranges overlap, within
    the same block — 1D equivalent of the IoU-based grouping used for
    the PDF (_cluster_detections), for the same reason: prevent one
    clickable zone from hiding another one invisibly at the same spot.
    """
    by_block: dict = {}
    for d in detections:
        by_block.setdefault(d["block_id"], []).append(d)

    clusters = []
    for block_id, block_dets in by_block.items():
        block_dets = sorted(block_dets, key=lambda d: d["start"])
        used = [False] * len(block_dets)
        for i, d in enumerate(block_dets):
            if used[i]:
                continue
            group = [d]
            used[i] = True
            group_end = d["end"]
            for j in range(i + 1, len(block_dets)):
                if used[j]:
                    continue
                if block_dets[j]["start"] < group_end:
                    group.append(block_dets[j])
                    used[j] = True
                    group_end = max(group_end, block_dets[j]["end"])
            group_key = next((g.get("group_key") for g in group if g.get("group_key")), None)
            clusters.append(
                {
                    "id": uuid.uuid4().hex[:12],
                    "block_id": block_id,
                    "start": min(g["start"] for g in group),
                    "end": max(g["end"] for g in group),
                    "entity_types": sorted({g["entity_type"] for g in group}),
                    "member_ids": [g["id"] for g in group],
                    "group_key": group_key,
                }
            )
    return clusters


# An isolated fragment (a table cell, a column header, a
# "Name: Smith" line without the rest of the sentence) deprives the NER model of the
# context that helps it decide between "proper noun" and "ordinary
# capitalized word" — this is what causes both false negatives (a name
# actually present but not detected, for lack of context) and false
# positives (an ordinary word at the start of a cell, capitalized by
# _normalize_allcaps, mistaken for a name). We therefore group several
# contiguous blocks into a single Presidio call instead of analyzing them one
# by one, to recreate a "full page" effect comparable to what
# works well for PDF.
TEXT_CHUNK_MAX_CHARS = 8000
TEXT_CHUNK_MAX_BLOCKS = 200


# Column header keywords (first row of a DOCX or CSV table)
# directly associated with an entity type: a match here
# triggers redaction of the ENTIRE column via a structural rule, without
# relying on NER. Necessary because an isolated cell ("Jean Durand"
# alone, without a surrounding sentence) offers no grammatical context to the
# NER model to recognize it as a name — the table structure (the column
# header) is a much more reliable signal here than generic NER.
# Customizable/extendable per document without touching the code: add a
# "column_entity_keywords" key (dict keyword -> entity type) in common.json
# or in a specific theme (the theme takes priority over the common values).
DEFAULT_COLUMN_ENTITY_KEYWORDS = {
    # EXT-42 (D-091): a credential in a table is a label cell and a value cell;
    # the assignment recognizer wants both on one line. First, so that
    # "mot de passe du patient" is a SECRET column, not a PERSON one.
    "mot de passe": "SECRET",
    "mdp": "SECRET",
    "password": "SECRET",
    "passwd": "SECRET",
    "clé d'api": "SECRET",
    "cle d'api": "SECRET",
    "clé api": "SECRET",
    "api key": "SECRET",
    "api_key": "SECRET",
    "jeton": "SECRET",
    "token": "SECRET",
    "secret": "SECRET",
    "chaîne de connexion": "SECRET",
    "connection string": "SECRET",
    "nom": "PERSON",
    "prénom": "PERSON",
    "prenom": "PERSON",
    "nom et prénom": "PERSON",
    "nom du patient": "PERSON",
    "nom patient": "PERSON",
    "patient": "PERSON",
    "nom de famille": "PERSON",
    "adresse": "LOCATION",
    "lieu de formation": "LOCATION",
    "lieu de naissance": "LOCATION",
    "lieu de résidence": "LOCATION",
    "lieu": "LOCATION",
    "ville": "LOCATION",
    "commune": "LOCATION",
    "email": "EMAIL_ADDRESS",
    "e-mail": "EMAIL_ADDRESS",
    "mail": "EMAIL_ADDRESS",
    "courriel": "EMAIL_ADDRESS",
    "téléphone": "PHONE_NUMBER",
    "telephone": "PHONE_NUMBER",
    "tél": "PHONE_NUMBER",
    "date de naissance": "DATE_TIME",
    "date": "DATE_TIME",
    "né le": "DATE_TIME",
    "née le": "DATE_TIME",
}


def _load_column_keywords() -> dict[str, str]:
    """Loads the default column keywords, augmented/overridden by an
    optional "column_entity_keywords" key in common.json (same
    conventions as _load_common_recognizers)."""
    keywords = dict(DEFAULT_COLUMN_ENTITY_KEYWORDS)
    path = THEMES_DIR / COMMON_RECOGNIZERS_FILENAME
    if path.exists():
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            keywords.update({k.lower(): v for k, v in data.get("column_entity_keywords", {}).items()})
        except (json.JSONDecodeError, OSError) as exc:
            log.error("Mots-clés de colonne illisibles dans common.json, valeurs par défaut utilisées: %s", exc)
    return keywords


COLUMN_ENTITY_KEYWORDS = _load_column_keywords()


def _resolve_column_keywords(theme: dict | None) -> dict[str, str]:
    """Effective column keywords for a given theme: the common
    values, optionally augmented/overridden by the theme's own."""
    keywords = dict(COLUMN_ENTITY_KEYWORDS)
    if theme and theme.get("column_entity_keywords"):
        keywords.update({k.lower(): v for k, v in theme["column_entity_keywords"].items()})
    return keywords


MAX_LABEL_CHARS = 40  # a real field label ("Name", "Date of birth") is short;
# a long description paragraph is never one, even if it
# happens to contain a keyword substring (e.g. "nom" in
# "dénomination" or "installation").


def _match_column_keyword(text: str, column_keywords: dict[str, str]) -> str | None:
    """
    Checks whether `text` matches a known column keyword, requiring:
      1. A WHOLE-WORD match (\\b boundaries), never a plain
         substring — "nom" must NOT match inside
         "dénomination", "installation" or "anonyme".
      2. A candidate text short enough (MAX_LABEL_CHARS) to be
         plausibly a field label, not a description paragraph
         that happens to contain the word.
    Fixes a real bug observed in production: without these two guardrails, a
    table whose first cell in a row is a long description
    (instead of a label) could wrongly redact the whole row
    (dates, checkboxes...) as soon as it contained the letter sequence
    of a keyword anywhere in the text.
    """
    stripped = text.strip()
    if not stripped or len(stripped) > MAX_LABEL_CHARS:
        return None
    lowered = stripped.lower()
    for keyword, entity_type in column_keywords.items():
        if re.search(r"\b" + re.escape(keyword) + r"\b", lowered):
            return entity_type
    return None


def _docx_table_structural_entities(
    blocks: list, block_texts: list[str], column_keywords: dict[str, str]
) -> list[dict]:
    """
    Per-table structural detection, independent of NER, with two
    recognized patterns (a table falls under only one of the two):

      1. COLUMN HEADER: row 0 has at least 2 columns whose
         heading matches a known keyword (e.g. "Name | First name | City"
         on row 0, followed by several data rows) -> the whole
         column is redacted on the following rows.
      2. LABEL: VALUE PER ROW: each row carries its own
         label in the first non-empty cell (e.g. one row "Name" -> a
         value, another row "First name" -> another value) — a very
         common pattern in forms/certificates, one piece of information per
         row rather than a table of several records. The
         following cells of THAT row are then redacted.

    Pattern 1 is tried first; pattern 2 only applies to
    tables that were not recognized as "column header", so that
    a real header row is never interpreted as a label
    (which would then redact the other headers on the same row).
    See _match_column_keyword for the anti-false-positive guardrails.
    """
    if not column_keywords:
        return []

    cells: dict[tuple, list[int]] = {}
    for block_id, (label, _, table_ref) in enumerate(blocks):
        if label == "table" and table_ref is not None:
            cells.setdefault(table_ref, []).append(block_id)

    def cell_text(block_ids: list[int]) -> str:
        return " ".join(block_texts[b] for b in block_ids).strip()

    def match_keyword(text: str) -> str | None:
        return _match_column_keyword(text, column_keywords)

    def add_detection(detections: list[dict], block_id: int, entity_type: str) -> None:
        text = block_texts[block_id]
        stripped = text.strip()
        if len(stripped) < 2:
            return
        start = text.find(stripped)
        is_propagatable = entity_type in PROPAGATED_ENTITY_TYPES and (
            " " in stripped or (entity_type == "LOCATION" and len(stripped) >= 4)
        )
        detections.append(
            {
                "id": uuid.uuid4().hex[:12],
                "block_id": block_id,
                "start": start,
                "end": start + len(stripped),
                "entity_type": entity_type,
                "group_key": stripped if is_propagatable else None,
                "source": "structural",
            }
        )

    rows_by_table: dict[int, dict[int, dict[int, list[int]]]] = {}
    for (table_id, row_idx, col_idx), block_ids in cells.items():
        rows_by_table.setdefault(table_id, {}).setdefault(row_idx, {})[col_idx] = block_ids

    detections: list[dict] = []

    for table_id, rows in rows_by_table.items():
        # --- Pattern 1: column header on row 0 ---
        header_matches: dict[int, str] = {}
        for col_idx, block_ids in rows.get(0, {}).items():
            entity_type = match_keyword(cell_text(block_ids))
            if entity_type:
                header_matches[col_idx] = entity_type

        # A header with no data row below it isn't a
        # real "header + records" table — it's very probably
        # a single label:value row (pattern 2) where 2 columns match
        # a keyword by coincidence (e.g. "Name" and "Date" on the same row).
        # Without this guardrail, pattern 1 would wrongly claim the table and
        # would produce no useful detection (nothing to do on the following
        # rows since there aren't any).
        if len(header_matches) >= 2 and len(rows) >= 2:
            for row_idx, cols in rows.items():
                if row_idx == 0:
                    continue
                for col_idx, block_ids in cols.items():
                    entity_type = header_matches.get(col_idx)
                    if entity_type:
                        for block_id in block_ids:
                            add_detection(detections, block_id, entity_type)
            continue  # table already handled by pattern 1

        # EXT-40 (D-091): a single recognized header heads a column or is the
        # first label of a label: value table: both readings apply (pattern 2 below).
        if len(header_matches) == 1 and len(rows) >= 2:
            ((header_col, header_type),) = header_matches.items()
            for row_idx, cols in rows.items():
                for block_id in cols.get(header_col, []) if row_idx else []:
                    add_detection(detections, block_id, header_type)

        # --- Pattern 2: label: value, ONE OR SEVERAL pairs per row ---
        # A row can contain several fields side by side (e.g. "Name: X
        # Date: Y" in a single table row) — we scan the row in
        # column order and switch labels as soon as a new
        # cell matches a keyword, rather than assuming a single
        # label for the whole row (real bug observed: "Date" and its
        # value were wrongly absorbed into the "Name" detection).
        for row_idx, cols in rows.items():
            sorted_cols = sorted(cols.items())
            current_entity_type: str | None = None
            for col_idx, block_ids in sorted_cols:
                text = cell_text(block_ids)
                if len(text) >= 2:
                    matched = match_keyword(text)
                    if matched:
                        current_entity_type = matched
                        continue  # this cell IS the label, not a value
                if current_entity_type:
                    for block_id in block_ids:
                        add_detection(detections, block_id, current_entity_type)

    return detections


def _csv_structural_entities(rows: list[list[str]], column_keywords: dict[str, str]) -> list[dict]:
    """CSV equivalent of _docx_table_structural_entities, same two patterns
    (multiple column headers on row 0, or label:value per row
    with a single recognized column in the first position)."""
    if not rows or not column_keywords:
        return []

    def match_keyword(text: str) -> str | None:
        return _match_column_keyword(text, column_keywords)

    def add_detection(detections: list[dict], row_idx: int, col_idx: int, cell: str, entity_type: str) -> None:
        stripped = cell.strip()
        if len(stripped) < 2:
            return
        start = cell.find(stripped)
        is_propagatable = entity_type in PROPAGATED_ENTITY_TYPES and (
            " " in stripped or (entity_type == "LOCATION" and len(stripped) >= 4)
        )
        detections.append(
            {
                "id": uuid.uuid4().hex[:12],
                "block_id": f"{row_idx}:{col_idx}",
                "start": start,
                "end": start + len(stripped),
                "entity_type": entity_type,
                "group_key": stripped if is_propagatable else None,
                "source": "structural",
            }
        )

    detections: list[dict] = []

    header_matches: dict[int, str] = {}
    for col_idx, cell in enumerate(rows[0]):
        entity_type = match_keyword(cell)
        if entity_type:
            header_matches[col_idx] = entity_type

    if len(header_matches) >= 2 and len(rows) >= 2:
        for row_idx in range(1, len(rows)):
            for col_idx, cell in enumerate(rows[row_idx]):
                entity_type = header_matches.get(col_idx)
                if entity_type:
                    add_detection(detections, row_idx, col_idx, cell, entity_type)
        return detections

    # EXT-40 (D-091): a single recognized header ("nom;note") may head a
    # column, or be the first label of a "label;value" file: both readings
    # apply, so that neither loses a value (the labels of a key/value file are
    # then offered too, an over-masking seen at review).
    if len(header_matches) == 1 and len(rows) >= 2:
        ((col_idx, entity_type),) = header_matches.items()
        for row_idx in range(1, len(rows)):
            if col_idx < len(rows[row_idx]):
                add_detection(detections, row_idx, col_idx, rows[row_idx][col_idx], entity_type)

    for row_idx, row in enumerate(rows):
        current_entity_type: str | None = None
        for col_idx, cell in enumerate(row):
            if len(cell.strip()) >= 2:
                matched = match_keyword(cell)
                if matched:
                    current_entity_type = matched
                    continue
            if current_entity_type:
                add_detection(detections, row_idx, col_idx, cell, current_entity_type)

    return detections


def _detect_text_blocks(
    block_texts: list,
    theme: dict | None = None,
    extra_detections: list[dict] | None = None,
    timeout: float | None = None,
    name_hints_on: bool = True,
) -> list[dict]:
    """
    Generic detection over a list of indexed text blocks (DOCX
    paragraphs or CSV cells) — same two-pass logic as _detect_pdf
    (standard batch detection, then propagation of confirmed names/cities
    to the rest of the document), but in 1D (character offsets) rather than
    PDF rectangles. See TEXT_CHUNK_MAX_CHARS above for why we
    group into batches.

    `timeout` is only passed on by the text API (text_api.py); the document
    flow leaves it to None, so its call to _analyze_text stays exactly
    `_analyze_text(text, theme=theme)` as before.
    """
    analyze_kwargs = {} if timeout is None else {"timeout": timeout}
    detections: list[dict] = list(extra_detections or [])
    already_covered: set[tuple] = {(d["block_id"], d["start"], d["end"]) for d in detections}
    propagate_candidates: dict[str, str] = {d["group_key"]: d["entity_type"] for d in detections if d.get("group_key")}

    def _process_chunk(items: list[tuple]) -> None:
        if not items:
            return
        text_by_block = dict(items)
        combined_parts = []
        offsets = []  # (block_id, start_in_combined, block_len)
        pos = 0
        for block_id, text in items:
            offsets.append((block_id, pos, len(text)))
            combined_parts.append(text)
            pos += len(text) + 1  # +1 for the "\n" separator inserted below

        combined_text = "\n".join(combined_parts)
        entities = _analyze_normalized(combined_text, theme=theme, name_hints_on=name_hints_on, **analyze_kwargs)

        for entity in entities:
            for block_id, start_in_combined, length in offsets:
                if not (start_in_combined <= entity["start"] < start_in_combined + length):
                    continue
                local_start = entity["start"] - start_in_combined
                local_end = min(entity["end"] - start_in_combined, length)
                block_text = text_by_block[block_id]
                stripped = block_text[local_start:local_end].strip()
                if len(stripped) < 3:
                    break
                entity_type = entity.get("entity_type", "UNKNOWN")
                is_propagatable = entity_type in PROPAGATED_ENTITY_TYPES and (
                    " " in stripped or (entity_type == "LOCATION" and len(stripped) >= 4)
                )
                key = (block_id, local_start, local_end)
                if key in already_covered:
                    break
                already_covered.add(key)
                detections.append(
                    {
                        "id": uuid.uuid4().hex[:12],
                        "block_id": block_id,
                        "start": local_start,
                        "end": local_end,
                        "entity_type": entity_type,
                        "group_key": stripped if is_propagatable else None,
                        "source": "ner",
                        "score": entity.get("score"),
                    }
                )
                if is_propagatable:
                    propagate_candidates[stripped] = entity_type
                break  # an interval belongs to a single block, no need to continue

    detection_start = time.time()
    chunk: list[tuple] = []
    chunk_chars = 0
    for block_id, text in block_texts:
        if not text.strip():
            continue
        if chunk and (chunk_chars + len(text) > TEXT_CHUNK_MAX_CHARS or len(chunk) >= TEXT_CHUNK_MAX_BLOCKS):
            _check_detection_deadline(detection_start)
            _process_chunk(chunk)
            chunk, chunk_chars = [], 0
        chunk.append((block_id, text))
        chunk_chars += len(text)
    _process_chunk(chunk)

    for name, propagated_entity_type in propagate_candidates.items():
        for variant in _name_variants(name):
            for block_id, text in block_texts:
                idx = text.find(variant)
                while idx != -1:
                    key = (block_id, idx, idx + len(variant))
                    if key not in already_covered:
                        already_covered.add(key)
                        detections.append(
                            {
                                "id": uuid.uuid4().hex[:12],
                                "block_id": block_id,
                                "start": idx,
                                "end": idx + len(variant),
                                "entity_type": propagated_entity_type,
                                "group_key": name,
                                "source": "propagation",
                            }
                        )
                    idx = text.find(variant, idx + 1)

    return detections


def _apply_text_redactions(
    non_excluded_detections: list[dict], term_intervals: tuple[dict, int] | None = None
) -> tuple[dict, dict[str, int]]:
    """
    Groups confirmed (non-excluded) detections by block into merged
    intervals — needed to edit the text without overlap — while
    keeping the count per entity type for the summary (the same zone
    detected by two different recognizers counts twice, as for
    the PDF). `term_intervals` (D-092): the reviewer's term occurrences by
    block and their number, counted as MANUEL.
    """
    summary: dict[str, int] = {}
    by_block: dict = {}
    for d in non_excluded_detections:
        by_block.setdefault(d["block_id"], []).append((d["start"], d["end"]))
        summary[d["entity_type"]] = summary.get(d["entity_type"], 0) + 1
    if term_intervals is not None and term_intervals[1]:
        for block_id, spans in term_intervals[0].items():
            by_block.setdefault(block_id, []).extend(spans)
        summary["MANUEL"] = summary.get("MANUEL", 0) + term_intervals[1]

    merged_by_block = {}
    for block_id, spans in by_block.items():
        spans = sorted(spans)
        merged = []
        for s, e in spans:
            if merged and s <= merged[-1][1]:
                merged[-1] = (merged[-1][0], max(merged[-1][1], e))
            else:
                merged.append((s, e))
        merged_by_block[block_id] = merged

    return merged_by_block, summary


def _apply_docx_paragraph_redactions(paragraph, intervals: list[tuple[int, int]]) -> None:
    """
    Actually replaces the text of the runs covered by `intervals` (offsets
    into the paragraph's concatenated text) with REDACTION_MARKER — modifies the
    underlying XML (run.text), not just a visual wrapper.

    The same logical entity can be split across several runs (mixed
    formatting in the middle of a word, common with spell
    checkers or after a copy-paste): in that case, only ONE
    REDACTION_MARKER is inserted, in the first affected run — the
    following runs affected by the SAME entity simply have their
    portion removed (empty string), never a second marker. Without this rule, an
    entity spanning 2 runs would produce two concatenated markers
    ("[MASQUÉ][MASQUÉ]") instead of one — bug fixed after observing it
    in real usage (artifacts like "[MASQUÉ]]]" caused by badly split runs).
    """
    if not intervals:
        return

    runs = paragraph.runs
    run_spans = []
    pos = 0
    for i, run in enumerate(runs):
        length = len(run.text)
        run_spans.append((i, pos, pos + length))
        pos += length

    # ops[i]: list of (local_start, local_end, replacement) for run i.
    # `replacement` is REDACTION_MARKER for the first run touched by a
    # given interval, "" for the following runs of the same interval.
    ops: dict[int, list[tuple[int, int, str]]] = {i: [] for i in range(len(runs))}
    for g_start, g_end in intervals:
        marker_placed = False
        for i, r_start, r_end in run_spans:
            ov_start, ov_end = max(g_start, r_start), min(g_end, r_end)
            if ov_start < ov_end:
                replacement = REDACTION_MARKER if not marker_placed else ""
                ops[i].append((ov_start - r_start, ov_end - r_start, replacement))
                marker_placed = True

    for i, edits in ops.items():
        if not edits:
            continue
        text = runs[i].text
        for local_start, local_end, replacement in sorted(edits, key=lambda e: e[0], reverse=True):
            text = text[:local_start] + replacement + text[local_end:]
        runs[i].text = text


def _render_highlighted_text(text: str, block_clusters: list[dict]) -> str:
    """Splits `text` into segments and inserts a clickable <span> for each
    cluster (detected zone), in order, without overlap (guaranteed by
    _cluster_text_detections). The text is HTML-escaped before insertion."""
    block_clusters = sorted(block_clusters, key=lambda c: c["start"])
    pieces = []
    pos = 0
    for c in block_clusters:
        if c["start"] > pos:
            pieces.append(html.escape(text[pos : c["start"]]))
        segment = html.escape(text[c["start"] : c["end"]])
        group_attr = hashlib.md5(c["group_key"].encode()).hexdigest()[:12] if c.get("group_key") else ""
        pieces.append(
            f'<span class="text-detection" data-id="{c["id"]}" data-group="{group_attr}" '
            f'title="{", ".join(c["entity_types"])}" tabindex="0" role="checkbox" aria-checked="true" '
            f'onclick="toggleTextDetection(this)">{segment}</span>'
        )
        pos = c["end"]
    if pos < len(text):
        pieces.append(html.escape(text[pos:]))
    return "".join(pieces)


def _js_string(value: str) -> str:
    """JavaScript string literal safe inside an inline <script>."""
    return json.dumps(value).replace("</", "<\\/")


def _cancel_job_controls(job_id: str) -> str:
    """ "Cancel this document" button of the review pages (EXT-51, D-048),
    empty when cancellation is disabled. The fetch carries the
    X-Obfusk8-Action header and the browser adds the page's Origin, which
    /api/cancel both require; credentials are the same-origin session cookie."""
    if not ENABLE_JOB_CANCEL:
        return ""
    return f"""
        <button type="button" id="cancel-job" onclick="cancelJob()" style="
            padding:10px 20px; margin-top:8px; background:white; color:#842029;
            border:1px solid #842029; border-radius:4px; cursor:pointer; font-size:1em;">
          {html.escape(STRINGS["cancel_job_button"])}
        </button>
        <script>
          function cancelJob() {{
            if (!confirm({_js_string(STRINGS["cancel_job_confirm"])})) return;
            fetch('/api/cancel/{job_id}', {{
              method: 'POST', credentials: 'same-origin',
              headers: {{'X-Obfusk8-Action': 'cancel', 'Accept': 'application/json'}}
            }}).then(response => {{
              if (response.ok) {{ window.location.href = '/'; }}
              else {{ alert({_js_string(STRINGS["cancel_job_failed"])}); }}
            }}).catch(() => alert({_js_string(STRINGS["cancel_job_failed"])}));
          }}
        </script>"""


def _finalize_script() -> str:
    """Finalization of both review pages by fetch (D-092): on success the
    result page replaces the review, as the form did; on a refusal or an
    error the message shows ABOVE the review, which stays as the reviewer
    left it (exclusions, zones, terms), and the job is still pending
    (refusals happen before it leaves the queue; a redaction that cannot be
    applied puts it back). Errors come as JSON (Accept), success as the
    usual result page (format=html)."""
    return f"""
      <style>
        .text-detection:focus-visible, .detection:focus-visible, .manual-zone:focus-visible,
        .term-occurrence:focus-visible {{ outline: 3px solid #0d6efd; outline-offset: 2px; }}
      </style>
      <script>
        // Keyboard (RGAA, D-092 follow-up): every zone, drawn zone and term occurrence is focusable;
        // Enter or Space toggles it like a click, its role and aria-checked announce the state.
        document.addEventListener('keydown', event => {{
          const target = event.target;
          if ((event.key === 'Enter' || event.key === ' ') && target instanceof HTMLElement
              && target.matches('.text-detection, .detection, .manual-zone, .term-occurrence[tabindex]')) {{
            event.preventDefault();
            event.stopPropagation();
            target.click();
          }}
        }});
      </script>
      <p id="finalize-error" role="alert" hidden style="position:fixed; top:8px; left:50%;
         transform:translateX(-50%); max-width:860px; z-index:20; color:#842029; background:#f8d7da;
         border:1px solid #f5c2c7; padding:10px 14px; border-radius:4px;"></p>
      <script>
        async function postFinalize() {{
          const form = document.getElementById('finalize-form');
          const button = form.querySelector('button');
          const banner = document.getElementById('finalize-error');
          banner.hidden = true;
          button.disabled = true;
          try {{
            const response = await fetch(form.action, {{
              method: 'POST', credentials: 'same-origin',
              headers: {{'Accept': 'application/json'}}, body: new FormData(form)
            }});
            if (response.ok) {{
              const page = await response.text();
              document.open(); document.write(page); document.close();
              return;
            }}
            const data = await response.json().catch(() => ({{}}));
            banner.textContent = typeof data.detail === 'string' ? data.detail
                                 : {_js_string(STRINGS["finalize_failed_kept"])};
          }} catch (error) {{
            banner.textContent = {_js_string(STRINGS["finalize_failed_kept"])};
          }}
          banner.hidden = false;
          button.disabled = false;
        }}
      </script>"""


def _manual_terms_panel(job_id: str, images_note: bool) -> str:
    """D-092: the tool to redact a text the detection missed, on the DOCX and
    CSV review pages, when ENABLE_MANUAL_TERMS is true. The reviewer selects
    a text, the server searches it (POST /api/terms/{job_id}, term in the
    body) and returns the occurrences it will mask; each is highlighted and
    can be unchecked, the whole term cancelled. Nothing is searched in the
    browser: what is highlighted is what the server masks. The term is shown
    only on this page (textContent, never HTML), never sent back: the
    finalization carries term and occurrence ids."""
    if not ENABLE_MANUAL_TERMS:
        return ""
    texts = {
        key: STRINGS[f"term_{key}"]
        for key in ("count", "hidden", "objects", "select_first", "search_failed", "remove_button", "occurrence_label")
    }
    note = (
        f'<p style="margin:4px 0; font-size:0.9em; color:#664d03;">{html.escape(STRINGS["term_images_note"])}</p>'
        if images_note
        else ""
    )
    return f"""
        <div id="manual-terms" style="border:1px solid #ddd; border-radius:4px; padding:8px 12px; margin:8px 0;">
          <strong>{html.escape(STRINGS["term_tool_heading"])}</strong>
          <p style="margin:4px 0; font-size:0.9em;">{html.escape(STRINGS["term_tool_help"])}</p>
          {note}
          <button type="button" id="add-term" onmousedown="event.preventDefault()" onclick="addTerm()">
            {html.escape(STRINGS["term_add_button"])}</button>
          <span id="term-status" role="status" style="margin-left:8px; color:#842029;"></span>
          <ul id="term-list" style="margin:6px 0; padding-left:20px;"></ul>
          <input type="hidden" form="finalize-form" id="manual_term_ids" name="manual_term_ids" value="">
          <input type="hidden" form="finalize-form" id="excluded_term_occurrence_ids"
                 name="excluded_term_occurrence_ids" value="">
        </div>
        <style>
          .term-occurrence {{ background: rgba(220, 40, 40, 0.25); border-bottom: 2px solid #8a1c1c; cursor: pointer; }}
          .term-occurrence.excluded {{ background: rgba(40, 170, 40, 0.12); border-bottom: 2px dashed #2e7d32; }}
        </style>
        <script>
          const TERM_TEXT = {json.dumps(texts).replace("</", "<\\/")};
          const TERMS = {{}};
          function termStatus(text) {{ document.getElementById('term-status').textContent = text || ''; }}
          function textNodes(block) {{
            const walker = document.createTreeWalker(block, NodeFilter.SHOW_TEXT, {{
              acceptNode: node => node.parentElement.closest('.doc-block-label')
                ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT
            }});
            const nodes = [];
            while (walker.nextNode()) nodes.push(walker.currentNode);
            return nodes;
          }}
          function markOccurrence(termId, occurrence) {{
            const block = document.querySelector(`[data-block="${{CSS.escape(String(occurrence.block))}}"]`);
            if (!block) return;
            let position = 0;
            for (const node of textNodes(block)) {{
              const length = node.data.length;
              const from = Math.max(occurrence.start_utf16, position);
              const to = Math.min(occurrence.end_utf16, position + length);
              if (from < to) {{
                const middle = node.splitText(from - position);
                middle.splitText(to - from);
                const mark = document.createElement('mark');
                mark.className = 'term-occurrence';
                mark.dataset.occurrence = occurrence.id;
                mark.dataset.term = termId;
                // Keyboard (RGAA): its own checkbox, unless inside a detected zone, which it then follows.
                if (!node.parentElement.closest('.text-detection')) {{
                  mark.tabIndex = 0;
                  mark.setAttribute('role', 'checkbox');
                  mark.setAttribute('aria-checked', 'true');
                  mark.setAttribute('aria-label', TERM_TEXT.occurrence_label);
                }}
                mark.addEventListener('click', event => {{
                  event.stopPropagation();
                  toggleOccurrence(occurrence.id);
                }});
                middle.replaceWith(mark);
                mark.appendChild(middle);
              }}
              position += length;
            }}
          }}
          function toggleOccurrence(id) {{
            const first = document.querySelector(`.term-occurrence[data-occurrence="${{id}}"]`);
            setOccurrence(id, !first.classList.contains('excluded'));
          }}
          function removeTerm(termId) {{
            document.querySelectorAll(`.term-occurrence[data-term="${{termId}}"]`).forEach(mark => {{
              const parent = mark.parentNode;
              mark.replaceWith(...mark.childNodes);
              parent.normalize();
            }});
            delete TERMS[termId];
            renderTerms();
          }}
          function renderTerms() {{
            const list = document.getElementById('term-list');
            list.replaceChildren();
            for (const [termId, term] of Object.entries(TERMS)) {{
              const item = document.createElement('li');
              const label = document.createElement('strong');
              label.textContent = '"' + term.label + '"';
              let detail = ' ' + TERM_TEXT.count.replace('{{count}}', term.count);
              if (term.hidden) detail += ' (' + TERM_TEXT.hidden.replace('{{hidden}}', term.hidden) + ')';
              if (term.objects.length) detail += '. ' + TERM_TEXT.objects;
              const cancel = document.createElement('button');
              cancel.type = 'button';
              cancel.textContent = TERM_TEXT.remove_button;
              cancel.addEventListener('click', () => removeTerm(termId));
              item.append(label, document.createTextNode(detail + ' '), cancel);
              list.appendChild(item);
            }}
            document.getElementById('manual_term_ids').value = Object.keys(TERMS).join(',');
            toggleObjectTerms();
          }}
          async function addTerm() {{
            const selection = window.getSelection();
            const term = selection ? selection.toString().trim() : '';
            if (!term) {{ termStatus(TERM_TEXT.select_first); return; }}
            termStatus('');
            try {{
              const response = await fetch('/api/terms/{job_id}', {{
                method: 'POST', credentials: 'same-origin',
                headers: {{'Content-Type': 'application/json', 'Accept': 'application/json'}},
                body: JSON.stringify({{term}})
              }});
              const data = await response.json().catch(() => ({{}}));
              if (!response.ok) {{
                termStatus(typeof data.detail === 'string' ? data.detail : TERM_TEXT.search_failed);
                return;
              }}
              selection.removeAllRanges();
              if (TERMS[data.term_id]) return;
              TERMS[data.term_id] = {{
                label: term.slice(0, 80), count: data.count, hidden: data.hidden, objects: data.objects
              }};
              data.occurrences.forEach(occurrence => markOccurrence(data.term_id, occurrence));
              renderTerms();
            }} catch (error) {{
              termStatus(TERM_TEXT.search_failed);
            }}
          }}
          // Replaces the page's own toggleObject (defined later, hence on DOMContentLoaded): a kept
          // object asks for the confirmation when something was detected in it or a term added
          // here appears in it (D-092).
          function toggleObjectTerms(box) {{
            const termObjects = new Set(Object.values(TERMS).flatMap(term => term.objects).map(String));
            document.querySelectorAll('.docx-object').forEach(card => {{
              const remove = card.querySelector('.docx-object-remove');
              const confirmation = card.querySelector('.docx-object-confirm');
              if (!confirmation) return;
              const needed = !confirmation.dataset.termOnly || termObjects.has(remove.dataset.object);
              const show = !remove.checked && needed;
              if (confirmation.hidden !== !show || (box && box === remove)) {{
                confirmation.querySelector('input').checked = false;
              }}
              confirmation.hidden = !show;
            }});
          }}
          document.addEventListener('DOMContentLoaded', () => {{
            window.toggleObject = toggleObjectTerms;
            document.getElementById('finalize-form').addEventListener('formdata', event => {{
              const unchecked = Array.from(document.querySelectorAll('.term-occurrence.excluded'))
                                     .map(mark => mark.dataset.occurrence);
              event.formData.set('excluded_term_occurrence_ids', Array.from(new Set(unchecked)).join(','));
            }});
          }});
        </script>"""


def _build_text_review_page(
    job_id: str, total_detections: int, blocks_html: str, extra_note: str = "", images_html: str = ""
) -> HTMLResponse:
    """Common DOCX/CSV review template: inline highlighting rather than
    image rendering, no manual pixel-precise zone drawing like for PDF
    (see documented limitation) — `images_html` (DOCX only) does,
    however, allow redacting a whole embedded image, see
    _build_docx_images_review_section."""
    return HTMLResponse(f"""
    <!doctype html>
    <html lang="{UI_LANG}">
    <head>
      <meta charset="utf-8">
      <title>{STRINGS["review_page_title"]}</title>
      <style>
        .text-detection {{
          background: rgba(220, 40, 40, 0.25);
          border-bottom: 2px solid rgba(220, 40, 40, 0.9);
          cursor: pointer;
        }}
        .text-detection.excluded {{
          background: rgba(40, 170, 40, 0.12);
          border-bottom: 2px dashed rgba(40, 140, 40, 0.7);
        }}
        .doc-block {{ margin-bottom: 10px; white-space: pre-wrap; line-height: 1.6; }}
        .doc-block-label {{
          display:inline-block; font-size:0.75em; color:#888; text-transform:uppercase;
          margin-right:6px;
        }}
        .toolbar {{
          position: sticky; top: 0; background: white; padding: 12px 0;
          border-bottom: 1px solid #ddd; margin-bottom: 16px; z-index: 10;
        }}
      </style>
    </head>
    <body style="font-family: sans-serif; max-width: 900px; margin: 0 auto; padding: 0 20px;">
      <div class="toolbar">
        <p><a href="/">&larr; {STRINGS["restart_link"]}</a></p>
        <p>
          {STRINGS["review_zone_count_text"].format(count=total_detections)}
        </p>
        {extra_note}
        <form id="finalize-form" action="/api/finalize" method="post">
          <input type="hidden" name="job_id" value="{job_id}">
          <input type="hidden" name="format" value="html">
          <input type="hidden" id="excluded_ids" name="excluded_ids" value="">
          <input type="hidden" id="redacted_image_ids" name="redacted_image_ids" value="">
          <input type="hidden" id="kept_object_ids" name="kept_object_ids" value="">
          <input type="hidden" id="confirmed_object_ids" name="confirmed_object_ids" value="">
          <button type="button" onclick="submitTextFinalize()" style="
              padding:10px 20px; background:#0d6efd; color:white; border:none;
              border-radius:4px; cursor:pointer; font-size:1em;">
            {STRINGS["confirm_and_redact_button"]}
          </button>
        </form>
        {_cancel_job_controls(job_id)}
      </div>

      {images_html}

      {blocks_html}

      <script>
        function toggleTextDetection(el) {{
          const state = !el.classList.contains('excluded');
          const group = el.dataset.group;
          const zones = group ? document.querySelectorAll(`.text-detection[data-group="${{group}}"]`) : [el];
          zones.forEach(zone => {{
            zone.classList.toggle('excluded', state);
            zone.setAttribute('aria-checked', String(!state));
            // D-092: a term occurrence inside the zone follows it (it has no focus of its own).
            zone.querySelectorAll('.term-occurrence').forEach(mark => setOccurrence(mark.dataset.occurrence, state));
          }});
        }}
        function setOccurrence(id, excluded) {{
          document.querySelectorAll(`.term-occurrence[data-occurrence="${{id}}"]`).forEach(mark => {{
            mark.classList.toggle('excluded', excluded);
            if (mark.hasAttribute('role')) mark.setAttribute('aria-checked', String(!excluded));
          }});
        }}
        function toggleObject(box) {{
          const confirmation = box.closest('.docx-object').querySelector('.docx-object-confirm');
          if (!confirmation) return;
          confirmation.hidden = box.checked;
          confirmation.querySelector('input').checked = false;
        }}
        function submitTextFinalize() {{
          const missing = document.querySelector('.docx-object-confirm:not([hidden]) input:not(:checked)');
          if (missing) {{ missing.reportValidity(); return; }}
          const objectIds = selector => Array.from(document.querySelectorAll(selector))
                                             .map(el => el.dataset.object).join(',');
          document.getElementById('kept_object_ids').value = objectIds('.docx-object-remove:not(:checked)');
          document.getElementById('confirmed_object_ids').value =
            objectIds('.docx-object-confirm:not([hidden]) input:checked');
          const excluded = Array.from(document.querySelectorAll('.text-detection.excluded'))
                                 .map(el => el.dataset.id);
          document.getElementById('excluded_ids').value = excluded.join(',');
          const redactedImages = Array.from(document.querySelectorAll('.docx-image-checkbox:checked'))
                                       .map(el => el.dataset.imageId);
          document.getElementById('redacted_image_ids').value = redactedImages.join(',');
          postFinalize();
        }}
      </script>
      {_finalize_script()}
    </body>
    </html>
    """)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.get("/metrics")
def metrics_endpoint():
    """
    Prometheus exposition endpoint (see metrics.py). Does NOT go through
    oauth2-proxy authentication — a Prometheus scraper doesn't do an
    OAuth dance — but remains protected by ipallowlist (see the
    dedicated `app-metrics` Traefik router in docker-compose.yml, restricted by
    default to 127.0.0.1) rather than left open to the whole Internet.
    """
    body, content_type = metrics.metrics_response()
    return Response(content=body, media_type=content_type)


@app.get("/", response_class=HTMLResponse)
def upload_form():
    options = f'<option value="">{STRINGS["theme_none_option"]}</option>'
    for key, theme in THEMES.items():
        options += f'<option value="{key}">{THEME_LABELS.get(key, key)}</option>'

    return f"""
    <!doctype html>
    <html lang="{UI_LANG}"><head><meta charset="utf-8"><title>{STRINGS["home_page_title"]}</title></head>
    <body style="font-family: sans-serif; max-width: 600px; margin: 40px auto;">
      <h1>{STRINGS["home_page_heading"]}</h1>
      <p>{STRINGS["home_page_intro"]}</p>
      <form action="/api/detect" method="post" enctype="multipart/form-data">
        <p>
          <label for="theme">{STRINGS["theme_select_label"]}</label><br>
          <select name="theme" id="theme">{options}</select>
        </p>
        <input type="file" name="file" accept=".pdf,.docx,.csv,.png,.jpg,.jpeg" required>
        <button type="submit">{STRINGS["analyze_button"]}</button>
      </form>
    </body>
    </html>
    """


# ---------------------------------------------------------------------------
# EXT-07 / EXT-34, decision D-019: the document thread
# ---------------------------------------------------------------------------
# Since then, detection (lot 2), generation (EXT-93) and previews (EXT-95) each
# run in a child process: this thread only keeps the reading of a DOCX's images.
#
# Detection, preview and finalization are synchronous (PyMuPDF, python-docx,
# Tesseract, HTTP calls to Presidio). Run as before directly in the async
# routes, they blocked the event loop of the single worker for the whole
# processing (up to MAX_DETECTION_SECONDS): measured in phase 2 step A, a
# 2,000-character text API request waited p95 732 ms during a document
# detection, against 70 ms otherwise; /health waited too. They now run on ONE
# dedicated thread:
#  - one, not a pool: the official PyMuPDF documentation states "PyMuPDF does
#    not support running on multiple threads - doing so may cause incorrect
#    behaviour or even crash Python itself" (recipes-multiprocessing), and
#    the preview route used to render pages from Starlette's thread pool,
#    possibly concurrently (EXT-34). python-docx documents nothing on threads:
#    serialized too. Throughput is unchanged (one document at a time, as when
#    the loop was blocked); the multiprocess option the PyMuPDF documentation
#    recommends for parallelism is deferred (D-019);
#  - deadlines stay cooperative (MAX_DETECTION_SECONDS checks, Tesseract
#    timeout, Presidio HTTP timeout): a Python thread cannot be killed, so
#    the request waits for the thread instead of abandoning it — no orphaned
#    processing, and finalization schedules its own file purge as before;
#  - waiting requests are bounded by the existing limits (Traefik rate limits
#    on upload/finalize and preview, MAX_PENDING_JOBS).
_DOCUMENT_EXECUTOR = ThreadPoolExecutor(max_workers=1, thread_name_prefix="document")


# EXT-95: MuPDF renders a page, and encodes it in PNG, while holding Python's
# global lock: the whole process stood still (314 ms per scanned page, measured
# on 2026-12-24), uploads and prompts included, and a review asks for all its
# pages at once. Each page is now rendered by a child process
# (document_worker), which these threads only wait for.
MAX_CONCURRENT_PREVIEWS = max(1, int(os.environ.get("MAX_CONCURRENT_PREVIEWS", "2")))
_PREVIEW_EXECUTOR = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_PREVIEWS, thread_name_prefix="preview")
# A page takes well under a second; past this its child is killed.
PREVIEW_DEADLINE_SECONDS = 60


async def _run_preview_work(function, *args):
    """Runs `function(*args)` (a preview, rendered in a child process) on a
    preview thread; its return value or exception is the route's."""
    return await asyncio.get_running_loop().run_in_executor(_PREVIEW_EXECUTOR, function, *args)


def _render_page(source: bytes | str, page_index: int) -> bytes:
    """In the child process: page `page_index` of a PDF (its bytes, or the path
    of a final file) as PNG, PREVIEW_ZOOM times its size. Nothing is written
    to disk. Pillow at its fastest compression: same pixels as MuPDF's PNG,
    encoded several times faster for a slightly larger file."""
    try:
        doc = fitz.open(source) if isinstance(source, str) else fitz.open(stream=source, filetype="pdf")
        try:
            if page_index < 0 or page_index >= len(doc):
                raise HTTPException(status_code=404, detail=STRINGS["page_not_found"])
            page = doc[page_index]
            _check_page_images_sane(page)
            pix = page.get_pixmap(matrix=fitz.Matrix(PREVIEW_ZOOM, PREVIEW_ZOOM))
            out = io.BytesIO()
            Image.frombytes("RGB", (pix.width, pix.height), pix.samples).save(out, format="PNG", compress_level=1)
            return out.getvalue()
        finally:
            doc.close()
    except HTTPException:
        raise
    except Exception as exc:
        # The class only: a MuPDF message may quote the file.
        log.warning("Échec du rendu de la page %s : %s", page_index, type(exc).__name__)
        raise HTTPException(status_code=400, detail=STRINGS["page_preview_invalid_structure"]) from exc


def _render_page_isolated(source: bytes | str, page_index: int) -> bytes:
    """_render_page in a child process, killed at PREVIEW_DEADLINE_SECONDS."""
    try:
        return document_worker.run_isolated("main", "_render_page", (source, page_index), PREVIEW_DEADLINE_SECONDS)
    except (document_worker.WorkTimedOut, document_worker.WorkCrashed, RuntimeError) as exc:
        log.warning("Rendu de la page %s interrompu (%s)", page_index, type(exc).__name__)
        raise HTTPException(status_code=400, detail=STRINGS["page_preview_invalid_structure"]) from exc


async def _run_document_work(function, *args):
    """Runs `function(*args)` on the document thread without blocking the
    event loop; its return value or exception is the route's."""
    return await asyncio.get_running_loop().run_in_executor(_DOCUMENT_EXECUTOR, _then_empty_store, function, *args)


def _then_empty_store(function, *args):
    """On the document thread: the work, then MuPDF's store of decoded images
    emptied. Every preview reopens its document, so the store is never hit
    again, yet it kept the decoded pages: 618 MB left in the app container once
    every document was deleted (measured 2026-12-24), about 470 MB of them
    after the previews of a few colour scans (test_document_thread_memory.py)."""
    try:
        return function(*args)
    finally:
        fitz.TOOLS.store_shrink(100)


@app.post("/api/detect")
async def detect_document(
    request: Request,
    file: UploadFile = File(...),
    theme: str = Form(default=""),
):
    """
    Phase 1 of the review flow, common to the four accepted formats
    (PDF/DOCX/CSV/image): detects entities without redacting them, stores the
    job in memory, returns a review page (image rendering + pixel
    clickable zones for PDF and image; inline highlighting for
    DOCX/CSV — see _build_text_review_page). The file's actual type is
    determined from its binary content (_detect_file_kind), never from the
    Content-Type declared by the client, which is forgeable.

    The processing itself runs on the document thread (EXT-07, D-019, see
    _run_document_work); only reading the upload stays on the event loop.
    """
    # Refused before the upload is even read (D-048 point 3, EXT-47).
    _require_same_origin(request)
    _document_user(request)
    raw = await file.read()
    # Passe finale, lot 2: admitted now (size, identity, quota), analysed in
    # the background; the waiting page asks for its state.
    job_id = uuid.uuid4().hex
    _start_analysis(request, raw, file.filename, theme, job_id, render=True)
    return _waiting_page(job_id, status_code=202)


# Seconds between two state requests of the waiting page.
ANALYSIS_REFRESH_SECONDS = 2


def _analysis_progress_html(entry: dict | None) -> str:
    """perf/pdf-longs: where the analysis stands, for the waiting page: waiting
    for its turn, or the page of a PDF being analysed (an indeterminate bar
    otherwise)."""
    label = html.escape(STRINGS["analysis_waiting_title"])
    if entry is not None and entry.get("queued"):
        return f'<p>{html.escape(STRINGS["analysis_queued_text"])}</p><progress aria-label="{label}"></progress>'
    page, pages = entry.get("progress", (0, 0)) if entry is not None else (0, 0)
    if pages:
        text = html.escape(STRINGS["analysis_progress_text"].format(page=page, pages=pages))
        return f'<p>{text}</p><progress aria-label="{label}" value="{page}" max="{pages}"></progress>'
    return f'<progress aria-label="{label}"></progress>'


def _waiting_page(job_id: str, status_code: int = 200, entry: dict | None = None) -> HTMLResponse:
    """Page shown while the document is analysed: it reloads its state every
    ANALYSIS_REFRESH_SECONDS (no script needed), shows where the analysis
    stands (`entry`, its ANALYSES entry) and offers the cancellation."""
    return HTMLResponse(
        f"""
    <!doctype html>
    <html lang="{UI_LANG}">
    <head>
      <meta charset="utf-8">
      <meta http-equiv="refresh" content="{ANALYSIS_REFRESH_SECONDS};url=/api/analysis/{job_id}">
      <title>{STRINGS["analysis_waiting_title"]}</title>
    </head>
    <body style="font-family:sans-serif; margin:2em;">
      <h1>{STRINGS["analysis_waiting_title"]}</h1>
      <p role="status">{html.escape(STRINGS["analysis_waiting_text"])}</p>
      {_analysis_progress_html(entry)}
      <p>{_cancel_job_controls(job_id)}</p>
    </body>
    </html>
    """,
        status_code=status_code,
        headers={"Cache-Control": "no-store"},
    )


@app.get("/api/analysis/{job_id}")
async def analysis_state(job_id: str, request: Request) -> HTMLResponse:
    """State of one of the caller's analyses (web, passe finale lot 2): the
    waiting page while it runs, its refusal once if it failed, then its
    review page (which can now be reloaded). Someone else's, unknown or
    expired job: the same 404."""
    user_sub = _document_user(request)
    if not _JOB_ID_PATTERN.fullmatch(job_id):
        raise HTTPException(status_code=404, detail=STRINGS["job_not_found_expired"])
    refusal = _take_failed_analysis(job_id, user_sub)
    if refusal is not None:
        raise refusal
    entry = _analysis_of(job_id, user_sub)
    if entry is not None:
        return _waiting_page(job_id, entry=entry)
    job = _get_pending_job_for(job_id, request)
    review = job.get("review_html")
    if review is None:
        raise HTTPException(status_code=404, detail=STRINGS["job_not_found_expired"])
    return HTMLResponse(review, headers={"Cache-Control": "no-store"})


def _detect_document_sync(
    request: Request,
    raw: bytes,
    upload_filename: str | None,
    theme: str,
    job_id: str | None = None,
    render: bool = True,
):
    """Body of detect_document, on the document thread. The extension's
    document API (documents_api.py, D-068) runs this very function, so that
    both accesses share the engine, the rules, the quotas and the audit: it
    chooses the job id itself and asks for no HTML (`render=False`); the
    review data it serves is the job's "review" entry, filled by the same
    handlers for both accesses."""

    size_mb = len(raw) / (1024 * 1024)
    if size_mb > MAX_UPLOAD_MB:
        raise HTTPException(
            status_code=413,
            detail=STRINGS["upload_too_large"].format(size_mb=f"{size_mb:.1f}", max_mb=MAX_UPLOAD_MB),
        )

    filename_hash = _filename_hash(upload_filename or "")

    _run_antivirus_scan(raw, upload_filename or "", filename_hash)

    kind = _detect_file_kind(raw)

    # Sanitized once, at the source: the same value is the job's owner, the
    # quota key and the audit identity (EXT-47: never a shared fallback).
    user_sub = _document_user(request)

    # Quotas of jobs pending review (independent of the Traefik rate
    # limits): per user first (EXT-51), then global — raw documents never
    # accumulate in memory beyond a safe threshold. The place is reserved
    # until the job is stored or the detection fails.
    with _PENDING_JOBS_LOCK:
        _reserve_pending_place(user_sub, ANALYSIS_RESERVED_FILES * size_mb)
    try:
        return _detect_reserved(raw, kind, theme, filename_hash, user_sub, size_mb, job_id, render)
    finally:
        with _PENDING_JOBS_LOCK:
            _release_pending_place(user_sub, ANALYSIS_RESERVED_FILES * size_mb)


# ---------------------------------------------------------------------------
# Passe finale, lot 2 (D-068 point 3, D-045 point 29): the analysis in the
# BACKGROUND, with its state. The upload answers at once; the analysis runs
# on the document thread (submitted to it directly: it does not depend on the
# request's event loop); the page (web) and the extension (API) ask for its
# state; a cancellation, the extension's erasures included (D-015), kills the
# child process doing it. Admission (size, identity, quota) stays immediate:
# a refusal is answered to the upload itself.
# ---------------------------------------------------------------------------
# job_id -> {"user_sub", "state": "analysing" | "failed", "cancel": Event,
# "error": (status, detail, headers), "created_at", "render", "future"}.
# Under _PENDING_JOBS_LOCK. A finished analysis leaves it: its job is then in
# PENDING_JOBS (with "review_html" for the web page).
ANALYSES: dict[str, dict] = {}


def _check_upload_size(raw: bytes) -> float:
    size_mb = len(raw) / (1024 * 1024)
    if size_mb > MAX_UPLOAD_MB:
        raise HTTPException(
            status_code=413,
            detail=STRINGS["upload_too_large"].format(size_mb=f"{size_mb:.1f}", max_mb=MAX_UPLOAD_MB),
        )
    return size_mb


def _start_analysis(request: Request, raw: bytes, upload_filename: str | None, theme: str, job_id: str, render: bool):
    """Admits the document (size, identity, pending place: refused at once),
    then submits its analysis to the document thread and returns."""
    size_mb = _check_upload_size(raw)
    user_sub = _document_user(request)
    cancel = threading.Event()
    with _PENDING_JOBS_LOCK:
        _reserve_pending_place(user_sub, ANALYSIS_RESERVED_FILES * size_mb)
        ANALYSES[job_id] = {
            "user_sub": user_sub,
            "state": "analysing",
            "cancel": cancel,
            "created_at": time.time(),
            "render": render,
        }
    try:
        future = _ANALYSIS_EXECUTOR.submit(
            _run_analysis, raw, upload_filename, theme, job_id, render, user_sub, size_mb, cancel
        )
    except BaseException:
        with _PENDING_JOBS_LOCK:
            ANALYSES.pop(job_id, None)
            _release_pending_place(user_sub, ANALYSIS_RESERVED_FILES * size_mb)
        raise
    with _PENDING_JOBS_LOCK:
        if job_id in ANALYSES:
            ANALYSES[job_id]["future"] = future


def _run_analysis(raw, upload_filename, theme, job_id, render, user_sub, size_mb, cancel):
    """On an analysis thread: the analysis of an admitted document, once its
    turn comes (_wait_analysis_turn); its outcome recorded for the state
    requests. Never raises."""
    turn = False
    try:
        if cancel.is_set():
            raise document_worker.WorkCancelled
        filename_hash = _filename_hash(upload_filename or "")
        _run_antivirus_scan(raw, upload_filename or "", filename_hash)
        kind = _detect_file_kind(raw)
        turn = _wait_analysis_turn(job_id, user_sub, cancel)
        response = _detect_reserved(
            raw,
            kind,
            theme,
            filename_hash,
            user_sub,
            size_mb,
            job_id,
            render,
            cancel,
            progress=lambda value: _record_progress(job_id, value),
        )
        with _PENDING_JOBS_LOCK:
            job = PENDING_JOBS.get(job_id)
            if cancel.is_set() and job is not None:
                # Cancelled while the job was being stored: dropped, never shown.
                PENDING_JOBS.pop(job_id, None)
                metrics.PENDING_JOBS.set(len(PENDING_JOBS))
            elif job is not None and response is not None:
                job["review_html"] = bytes(response.body).decode("utf-8")
            ANALYSES.pop(job_id, None)
    except document_worker.WorkCancelled:
        with _PENDING_JOBS_LOCK:
            ANALYSES.pop(job_id, None)
        log.info("Job %s : analyse annulée, processus arrêté", job_id)
    except HTTPException as exc:
        _analysis_failed(job_id, exc.status_code, exc.detail, dict(exc.headers or {}))
    except Exception as exc:  # noqa: BLE001 - recorded as a generic failure, logged by its class only
        log.error("Job %s : échec inattendu de l'analyse (%s)", job_id, type(exc).__name__)
        _analysis_failed(job_id, 500, STRINGS["document_worker_failed"], {})
    finally:
        if turn:
            _end_analysis_turn(user_sub)
        with _PENDING_JOBS_LOCK:
            _release_pending_place(user_sub, ANALYSIS_RESERVED_FILES * size_mb)


# perf/pdf-longs: the analyses no longer run on the document thread. Each
# one's computation already runs in its own child process (document_worker):
# the thread only waits for it, so the previews, finalizations and term
# searches of other agents (still on the document thread, PyMuPDF being used
# there) no longer wait behind a long document. At most
# MAX_CONCURRENT_ANALYSES children run at once (each one holds a document in
# memory and uses the CPU of the `app` container), and at most one per
# agent: a long document of one agent never takes every turn; a freed turn
# goes to the agent served least recently (_next_analysis). 1 keeps the
# previous order (one analysis at a time). One thread per pending place: an
# admitted document waits on its thread, never in an unbounded queue.
MAX_CONCURRENT_ANALYSES = max(1, int(os.environ.get("MAX_CONCURRENT_ANALYSES", "1")))
_ANALYSIS_EXECUTOR = ThreadPoolExecutor(max_workers=max(1, MAX_PENDING_JOBS), thread_name_prefix="analysis")
# EXT-93 (decision of 2026-12-24): the generations wait on their own threads,
# their work in a child process (_generate_isolated): a long generation no
# longer holds the document thread, so other agents' previews go on. At most
# MAX_CONCURRENT_ANALYSES at once (each child holds a document in memory).
_GENERATION_EXECUTOR = ThreadPoolExecutor(max_workers=MAX_CONCURRENT_ANALYSES, thread_name_prefix="generation")


async def _run_generation_work(function, *args):
    """Runs a generation (_finalize_document_sync) on a generation thread."""
    return await asyncio.get_running_loop().run_in_executor(_GENERATION_EXECUTOR, function, *args)


_ANALYSIS_TURNS = threading.Condition()
_ANALYSING_USERS: set[str] = set()  # under _ANALYSIS_TURNS
# Equity (decision of 2026-12-24): the waiting analyses, in arrival order, and
# when each of their agents last got a turn (a counter, not a clock). A freed
# turn goes to the agent served least recently, then to the oldest document:
# without it, an agent's next document raced another agent's waiting one and
# won half of the time (test_freed_turn_goes_to_the_agent_not_served). Both
# bounded by the pending places (MAX_PENDING_JOBS); an agent's entry in
# _LAST_TURNS goes once it has nothing running nor waiting.
class _WaitingAnalysis(NamedTuple):
    job_id: str
    user_sub: str
    since: float  # time.monotonic() of its arrival in the queue


_WAITING_ANALYSES: list[_WaitingAnalysis] = []  # under _ANALYSIS_TURNS
_LAST_TURNS: dict[str, int] = {}  # under _ANALYSIS_TURNS
_TURNS_GIVEN = itertools.count(1)
# EXT-96: the equity alone let a document wait for ever while the queue never
# emptied, every new agent counting as never served (927 s measured on
# 2026-12-24, three analyses at once, peak of 50 agents). A document waiting
# longer than this goes first, the oldest one before the others. 30 s: a
# ten-page document takes 12 s, up to 20 s under load, so an overdue one is
# still ready within the minute aimed at; at the average rate no document
# waits that long (4 s at most), and the equity alone decides.
OVERDUE_ANALYSIS_SECONDS = 30.0
# How often a waiting analysis looks at its cancellation.
_ANALYSIS_TURN_POLL_SECONDS = 0.5


def _next_analysis() -> str | None:
    """The job that takes the next turn, if one is free (lock held): the
    oldest overdue document, otherwise the one of the agent served least
    recently; never a second analysis of the same agent."""
    if len(_ANALYSING_USERS) >= MAX_CONCURRENT_ANALYSES:
        return None
    ready = [waiting for waiting in _WAITING_ANALYSES if waiting.user_sub not in _ANALYSING_USERS]
    if not ready:
        return None
    oldest = min(ready, key=lambda waiting: waiting.since)
    if time.monotonic() - oldest.since >= OVERDUE_ANALYSIS_SECONDS:
        return oldest.job_id
    # min() keeps the first of equals: the oldest document, the list being in arrival order.
    return min(ready, key=lambda waiting: _LAST_TURNS.get(waiting.user_sub, 0)).job_id


def _forget_idle_agents() -> None:
    busy = _ANALYSING_USERS | {waiting.user_sub for waiting in _WAITING_ANALYSES}
    for user in [user for user in _LAST_TURNS if user not in busy]:
        del _LAST_TURNS[user]


def _wait_analysis_turn(job_id: str, user_sub: str, cancel: threading.Event) -> bool:
    """Waits until fewer than MAX_CONCURRENT_ANALYSES analyses run, none of
    `user_sub`'s, and this document is the next one (_next_analysis), then
    takes the turn (True). A cancellation while waiting raises WorkCancelled."""
    waiting = _WaitingAnalysis(job_id, user_sub, time.monotonic())
    with _ANALYSIS_TURNS:
        _WAITING_ANALYSES.append(waiting)
        try:
            while _next_analysis() != job_id:
                if cancel.is_set():
                    raise document_worker.WorkCancelled
                _set_analysis_queued(job_id, True)
                _ANALYSIS_TURNS.wait(_ANALYSIS_TURN_POLL_SECONDS)
            if cancel.is_set():
                raise document_worker.WorkCancelled
            _ANALYSING_USERS.add(user_sub)
            _LAST_TURNS[user_sub] = next(_TURNS_GIVEN)
        finally:
            _WAITING_ANALYSES.remove(waiting)
            _forget_idle_agents()
            _ANALYSIS_TURNS.notify_all()  # the next one may start too, or now be first
    _set_analysis_queued(job_id, False)
    return True


def _end_analysis_turn(user_sub: str) -> None:
    with _ANALYSIS_TURNS:
        _ANALYSING_USERS.discard(user_sub)
        _forget_idle_agents()
        _ANALYSIS_TURNS.notify_all()


def _set_analysis_queued(job_id: str, queued: bool) -> None:
    with _PENDING_JOBS_LOCK:
        entry = ANALYSES.get(job_id)
        if entry is not None:
            entry["queued"] = queued


def _record_progress(job_id: str, value: object) -> None:
    """The child's report (page, pages) kept for the state requests; any
    other value is ignored (the child never sends anything else)."""
    match value:
        case tuple((int() as page, int() as pages)) if type(page) is type(pages) is int and 0 <= page <= pages:
            with _PENDING_JOBS_LOCK:
                entry = ANALYSES.get(job_id)
                if entry is not None:
                    entry["progress"] = (page, pages)


def _analysis_failed(job_id: str, status: int, detail: str, headers: dict) -> None:
    with _PENDING_JOBS_LOCK:
        entry = ANALYSES.get(job_id)
        if entry is not None:
            entry.update(state="failed", error=(status, detail, headers), created_at=time.time())


def _analysis_of(job_id: str, user_sub: str) -> dict | None:
    """The caller's analysis still in progress or failed, else None (someone
    else's is never revealed). Lock held by the caller or not: a read."""
    with _PENDING_JOBS_LOCK:
        entry = ANALYSES.get(job_id)
        return entry if entry is not None and entry["user_sub"] == user_sub else None


def _take_failed_analysis(job_id: str, user_sub: str) -> HTTPException | None:
    """A failed analysis is answered once, as the refusal it is, then forgotten."""
    with _PENDING_JOBS_LOCK:
        entry = ANALYSES.get(job_id)
        if entry is None or entry["user_sub"] != user_sub or entry["state"] != "failed":
            return None
        del ANALYSES[job_id]
    status, detail, headers = entry["error"]
    return HTTPException(status_code=status, detail=detail, headers=headers or None)


def _cancel_analysis(job_id: str, user_sub: str) -> bool:
    """Cancels the caller's analysis in progress (kills its child process) or
    forgets a failed one. False when there is none."""
    with _PENDING_JOBS_LOCK:
        entry = ANALYSES.get(job_id)
        if entry is None or entry["user_sub"] != user_sub:
            return False
        if entry["state"] == "failed":
            del ANALYSES[job_id]
        else:
            entry["cancel"].set()
    return True


def _sweep_stale_analyses() -> None:
    """Failed analyses never asked for: forgotten after JOB_REVIEW_TTL_SECONDS."""
    now = time.time()
    with _PENDING_JOBS_LOCK:
        for job_id in [
            j for j, e in ANALYSES.items() if e["state"] == "failed" and now - e["created_at"] > JOB_REVIEW_TTL_SECONDS
        ]:
            del ANALYSES[job_id]


# EXT-75, D-045 point 29 (passe finale, lot 2): the detection runs in a child
# process (document_worker), killed at a hard deadline: the cooperative
# MAX_DETECTION_SECONDS checks keep their precise message, and this margin
# leaves them the time to fire first; past it, nothing can hold the
# document thread any longer (the PDF zone localization and grouping never
# checked the deadline, EXT-75).
DETECTION_KILL_MARGIN_SECONDS = int(os.environ.get("DETECTION_KILL_MARGIN_SECONDS", "10"))


def _detect_reserved(
    raw, kind, theme, filename_hash, user_sub, size_mb, job_id=None, render=True, cancel=None, *, progress=None
):
    """Rest of _detect_document_sync, once a pending place is reserved: the
    computation in a child process (_detect_in_child), then, here, the job
    stored, the metrics and the review page. `cancel` (a threading.Event)
    kills the child when set (lot 2: cancellation during the analysis);
    `progress` receives the child's reports (perf/pdf-longs)."""
    job_id = job_id or uuid.uuid4().hex
    try:
        job, body, seconds = document_worker.run_isolated(
            "main",
            "_detect_in_child",
            (raw, kind, theme, filename_hash, user_sub, size_mb, job_id, render),
            MAX_DETECTION_SECONDS + DETECTION_KILL_MARGIN_SECONDS,
            cancel,
            progress=progress,
        )
    except HTTPException as exc:
        reason = getattr(exc, "reject_reason", None)
        if reason is not None:
            metrics.DOCUMENTS_REJECTED.labels(reason=reason).inc()
        raise
    except document_worker.WorkTimedOut:
        log.warning("Job %s : traitement arrêté à l'échéance (%d s), processus tué", job_id, MAX_DETECTION_SECONDS)
        _reject(
            "trop_volumineux",
            400,
            STRINGS["pdf_detection_timeout" if kind == "pdf" else "detection_timeout"].format(
                max_seconds=MAX_DETECTION_SECONDS
            ),
        )
    except (document_worker.WorkCrashed, RuntimeError) as exc:
        log.error("Job %s : le processus de traitement s'est arrêté sans réponse (%s)", job_id, type(exc).__name__)
        raise HTTPException(status_code=500, detail=STRINGS["document_worker_failed"]) from exc
    metrics.DETECTION_DURATION_SECONDS.labels(format=job["kind"]).observe(seconds)
    # MAX_PENDING_MB counts what the job really holds, its web page included.
    job["memory_mb"] = _memory_mb(job) + (len(body) / (1024 * 1024) if body is not None else 0.0)
    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = job
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))
    return HTMLResponse(body) if body is not None else None


def _detect_in_child(raw, kind, theme, filename_hash, user_sub, size_mb, job_id, render):
    """In the child process: the handlers as before (they store the job in
    the child's own PENDING_JOBS, which dies with it), then the job and the
    review page handed back to the parent. Nothing of the document is
    logged beyond what the handlers already log."""
    started = time.monotonic()
    response = _detect_compute(raw, kind, theme, filename_hash, user_sub, size_mb, job_id, render)
    with _PENDING_JOBS_LOCK:
        job = PENDING_JOBS.pop(job_id)
    body = bytes(response.body).decode("utf-8") if response is not None else None
    return job, body, time.monotonic() - started


def _detect_compute(raw, kind, theme, filename_hash, user_sub, size_mb, job_id, render):
    """The detection itself (in the child process since lot 2)."""

    # The `theme` field is a form field freely controlled by the
    # client (forgeable, unbounded, not constrained to a known theme). It
    # later joins the audit log (`_record_audit_event(theme=...)`)
    # AND the output file name (`theme_slug`). Without handling here:
    #  - a Unicode formatting character (RTL override U+202E, category
    #    Cf) passes through intact and enables the same visual log spoofing
    #    already neutralized on `X-Auth-Request-User` (audit section 3.5);
    #  - a very long value produces a `theme_slug` exceeding the
    #    system's filename length limit (Errno 36), causing
    #    finalization to fail with a misleading message ("corrupted file").
    # Sanitized once, at the source, exactly like `user_sub` above,
    # then length-bounded (a real theme is short: medical/it/accounting).
    theme = _strip_unicode_control_and_format_chars(theme)[:MAX_THEME_CHARS]

    selected_theme = THEMES.get(theme) if theme else None
    if theme and selected_theme is None:
        log.warning("Thème inconnu demandé (%r), poursuite sans thème", theme)

    if kind == "docx":
        return _handle_detect_docx(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render)
    if kind == "csv":
        return _handle_detect_csv(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render)
    if kind == "image":
        return _handle_detect_image(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render)
    return _handle_detect_pdf(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render)


def _group_attr(cluster: dict) -> str:
    """Same occurrence-group marker as the review pages' data-group attribute."""
    return hashlib.md5(cluster["group_key"].encode()).hexdigest()[:12] if cluster.get("group_key") else ""


def _pixel_review_data(page_sizes: list[tuple[float, float]], zoom: float, clusters: list[dict]) -> dict:
    """Review data of a PDF or image job for the extension's document API
    (D-068): the same clusters as the review page, rectangles in page units
    (PDF points; image pixels), i.e. preview pixels divided by `zoom`."""
    return {
        "zoom": zoom,
        "pages": [[width, height] for width, height in page_sizes],
        "zones": [
            {
                "id": c["id"],
                "page": c["page"],
                "rect": [value / zoom for value in c["display_rect"]],
                "entity_types": c["entity_types"],
                "group": _group_attr(c),
            }
            for c in clusters
        ],
    }


def _text_review_zones(clusters: list[dict], shown_blocks: set) -> list[dict]:
    """Text clusters of the blocks the review page shows, as the API serves them."""
    return [
        {
            "id": c["id"],
            "block": c["block_id"],
            "start": c["start"],
            "end": c["end"],
            "entity_types": c["entity_types"],
            "group": _group_attr(c),
        }
        for c in clusters
        if c["block_id"] in shown_blocks
    ]


def _docx_review_data(
    blocks: list, block_texts: list[str], clusters: list[dict], document: WordDocument, objects: list[dict]
) -> dict:
    """Review data of a DOCX job (D-068): the non-empty blocks the review page
    shows (same MAX_REVIEW_ROWS cut), their clusters, the document's images."""
    shown = []
    truncated = False
    for block_id, (label, _, _table_ref) in enumerate(blocks):
        if not block_texts[block_id].strip():
            continue
        if len(shown) >= MAX_REVIEW_ROWS:
            truncated = True
            break
        shown.append({"id": block_id, "label": label, "text": block_texts[block_id]})
    images = [
        {
            "id": str(part.partname),
            "content_type": part.content_type or "application/octet-stream",
            "bytes": len(part.blob),
        }
        for part in _collect_docx_image_parts(document)[:MAX_DOCX_IMAGES]
    ]
    return {
        "blocks": shown,
        "truncated": truncated,
        "zones": _text_review_zones(clusters, {block["id"] for block in shown}),
        "images": images,
        "hidden_images": _undisplayed_docx_images(document),
        "objects": objects,
    }


def _csv_review_data(rows: list[list[str]], clusters: list[dict]) -> dict:
    """Review data of a CSV job (D-068): the rows the review page shows (same
    MAX_REVIEW_ROWS cut), their clusters (block id "row:column")."""
    shown_rows = rows[:MAX_REVIEW_ROWS]
    shown = {f"{r}:{c}" for r, row in enumerate(shown_rows) for c in range(len(row))}
    return {
        "rows": shown_rows,
        "truncated": len(rows) > MAX_REVIEW_ROWS,
        "total_rows": len(rows),
        "zones": _text_review_zones(clusters, shown),
    }


def _handle_detect_pdf(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render=True):
    """PDF detection logic — unchanged from the PDF-only version,
    only extracted into its own function to allow dispatching."""
    try:
        doc = fitz.open(stream=raw, filetype="pdf")
    except Exception as exc:
        raise HTTPException(status_code=400, detail=STRINGS["pdf_unreadable"]) from exc

    if doc.needs_pass:
        doc.close()
        raise HTTPException(
            status_code=400,
            detail=STRINGS["pdf_password_protected"],
        )

    if len(doc) > MAX_PDF_PAGES:
        page_count = len(doc)
        doc.close()
        raise HTTPException(
            status_code=400,
            detail=STRINGS["pdf_too_many_pages"].format(page_count=page_count, max_pages=MAX_PDF_PAGES),
        )

    try:
        image_pages, image_on_text_pages = _scan_pdf_pages(doc)
        inserted: dict = {"read": set(), "small": set(), "without_text": set()}
        with metrics.DETECTION_DURATION_SECONDS.labels(format="pdf").time():
            detections, localization_issues = _detect_pdf(
                doc,
                theme=selected_theme,
                image_pages=frozenset(image_pages),
                pages_with_images=frozenset(image_on_text_pages),
                inserted=inserted,
            )
        # Lot 3: only the placements too small to be read are still "not analyzed".
        image_on_text_pages = sorted(inserted["small"])
        image_text_pages = sorted(inserted["read"])
        unreadable_image = bool(inserted["without_text"])
        clusters = _cluster_detections(detections)

        page_sizes = []
        page_points = []
        for page in doc:
            r = page.rect
            page_sizes.append((round(r.width * PREVIEW_ZOOM), round(r.height * PREVIEW_ZOOM)))
            page_points.append((r.width, r.height))
    except HTTPException:
        raise
    except Exception as exc:
        # PyMuPDF can succeed at opening a PDF (fitz.open raises nothing) but
        # fail later, during processing, on an invalid structure
        # discovered late (e.g. a cycle in an object's resources).
        # Without this safety net, the raw exception would propagate up to
        # Starlette and display its generic, unstyled error page — not
        # dangerous in itself, but an unnecessary information leak (internal
        # paths, library name) for a rejection that is, fundamentally,
        # just an "invalid PDF".
        log.warning("Échec du traitement PDF après ouverture réussie : %s", exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["pdf_corrupt_structure"],
        ) from exc
    finally:
        doc.close()

    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = {
            "kind": "pdf",
            "raw_pdf": raw,
            "detections": detections,
            "localization_issues": localization_issues,
            "clusters": {c["id"]: c["member_ids"] for c in clusters},
            "review": {
                **_pixel_review_data(page_points, PREVIEW_ZOOM, clusters),
                "scanned_pages": image_pages,
                "unanalyzed_image_pages": image_on_text_pages,
                **({"unreadable_image": True} if unreadable_image else {}),
            },
            # EXT-74: decided once, applied as is at finalization.
            "image_pages": image_pages,
            "image_on_text_pages": image_on_text_pages,
            # Lot 3: text pages whose images held a value: rebuilt as images, their zones burnt into the pixels.
            "image_text_pages": image_text_pages,
            **({"unreadable_image": True} if unreadable_image else {}),
            "theme": theme,
            "filename_hash": filename_hash,
            "user_sub": user_sub,
            "size_mb": size_mb,
            "created_at": time.time(),
        }
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))

    log.info(
        "Job %s en révision: fichier#%s, %d détection(s) (%d zone(s) après regroupement), thème=%s, "
        "%d page(s) lue(s) par OCR, %d page(s) avec images non analysées",
        job_id,
        filename_hash,
        len(detections),
        len(clusters),
        theme or "aucun",
        len(image_pages),
        len(image_on_text_pages),
    )

    # EXT-35 / D-026: the reviewer is warned only about what is still not
    # covered; values completed by the fallback are logged (and audited at
    # finalization). Metadata only (entity types and counts), never the value.
    issue_counts: dict[str, int] = {}
    for status in ("unlocated", "incomplete"):
        for entity_type, count in localization_issues[status].items():
            issue_counts[entity_type] = issue_counts.get(entity_type, 0) + count
    if any(localization_issues.values()):
        log.log(
            logging.WARNING if issue_counts else logging.INFO,
            "Job %s: localisation PDF (EXT-35, D-026) : %s",
            job_id,
            json.dumps(localization_issues, sort_keys=True),
        )
    if not render:
        return None
    warning_html = ""
    if issue_counts:
        types = ", ".join(f"{entity_type} ({count})" for entity_type, count in sorted(issue_counts.items()))
        message = STRINGS["pdf_localization_warning"].format(count=sum(issue_counts.values()), types=types)
        warning_html = (
            '<p class="localization-warning" role="alert" style="color:#842029; background:#f8d7da; '
            f'padding:8px 12px; border-radius:4px;">{html.escape(message)}</p>'
        )
    warning_html += _page_notices_html(image_pages, image_on_text_pages)

    pages_html = _build_page_containers_html(job_id, page_sizes, clusters)
    return _build_pixel_review_page(
        job_id, len(clusters), pages_html, warning_html=warning_html, image_check=unreadable_image
    )


def _page_notices_html(image_pages: list[int], image_on_text_pages: list[int]) -> str:
    """EXT-74 (D-069) warnings of the review page: pages read by the OCR, and
    text pages whose inserted images are not analyzed."""
    notices = []
    if image_pages:
        notices.append(STRINGS["pdf_scanned_pages_warning"].format(pages=pdf_pages.page_list(image_pages)))
    if image_on_text_pages:
        notices.append(STRINGS["pdf_unanalyzed_images_warning"].format(pages=pdf_pages.page_list(image_on_text_pages)))
    return "".join(
        '<p class="scan-warning" role="alert" style="color:#664d03; background:#fff3cd; '
        f'padding:8px 12px; border-radius:4px;">{html.escape(notice)}</p>'
        for notice in notices
    )


def _scan_pdf_pages(doc: fitz.Document) -> tuple[list[int], list[int]]:
    """EXT-74, EXT-75 (D-069): classifies every page before any analysis and
    refuses the document when its estimated cost is over the ceiling.
    Returns the image pages and the text pages carrying images."""
    scans = [pdf_pages.scan_page(page) for page in doc]
    cost = pdf_pages.analysis_cost(scans, PDF_OCR_PAGE_COST_CHARS)
    if cost > MAX_PDF_ANALYSIS_CHARS:
        log.info(
            "PDF refusé avant analyse (EXT-75) : coût %d > %d, %d page(s) dont %d lue(s) par OCR",
            cost,
            MAX_PDF_ANALYSIS_CHARS,
            len(scans),
            sum(scan.image_page for scan in scans),
        )
        _reject(
            "trop_volumineux",
            400,
            STRINGS["pdf_too_long"].format(
                cost=cost,
                max_cost=MAX_PDF_ANALYSIS_CHARS,
                ocr_page_cost=PDF_OCR_PAGE_COST_CHARS,
                # max(): a cost of 0 set by mistake must not turn the refusal into a 500.
                max_scanned_pages=MAX_PDF_ANALYSIS_CHARS // max(PDF_OCR_PAGE_COST_CHARS, 1),
            ),
        )
    image_pages = [index for index, scan in enumerate(scans) if scan.image_page]
    image_on_text_pages = [index for index, scan in enumerate(scans) if not scan.image_page and scan.images]
    return image_pages, image_on_text_pages


def _build_page_containers_html(job_id: str, page_sizes: list[tuple[int, int]], clusters: list[dict]) -> str:
    """Builds the pages' HTML with clickable overlays (one per cluster,
    not per raw detection — see _cluster_detections for why).
    Common to PDF (several pages) and image (a single "page" = the
    entire image) — see _build_pixel_review_page for the enclosing template."""
    pages_html = []
    for page_index, (width, height) in enumerate(page_sizes):
        overlays = "".join(
            f'<div class="detection" data-id="{c["id"]}" '
            f'data-group="{hashlib.md5(c["group_key"].encode()).hexdigest()[:12] if c.get("group_key") else ""}" '
            f'title="{", ".join(c["entity_types"])}" '
            f'style="left:{c["display_rect"][0]:.0f}px; top:{c["display_rect"][1]:.0f}px; '
            f"width:{c['display_rect'][2] - c['display_rect'][0]:.0f}px; "
            f'height:{c["display_rect"][3] - c["display_rect"][1]:.0f}px;" '
            f'tabindex="0" role="checkbox" aria-checked="true" aria-label="{", ".join(c["entity_types"])}" '
            f'onclick="toggleDetection(this)"></div>'
            for c in clusters
            if c["page"] == page_index
        )
        pages_html.append(f"""
        <div class="page-container" data-page="{page_index}" style="position:relative; width:{width}px; height:{height}px; margin-bottom:16px;">
          <img src="/api/preview_image/{job_id}/{page_index}" width="{width}" height="{height}" style="display:block;">
          {overlays}
        </div>
        """)
    return "".join(pages_html)


def _image_check_html() -> str:
    """D-073: the mandatory confirmation of an image without readable text,
    in the finalization form (the server checks it again)."""
    return (
        '<p style="background:#fff3cd;border-left:4px solid #b58100;padding:8px 12px;">'
        '<label><input type="checkbox" id="image_checked" name="image_checked" value="1" required> '
        f"{html.escape(STRINGS['image_check_label'])}</label></p>"
    )


def _build_pixel_review_page(
    job_id: str, total_detections: int, pages_html: str, warning_html: str = "", image_check: bool = False
) -> HTMLResponse:
    """Common PDF/image review template: image rendering + pixel
    clickable zones to exclude a detection, AND manual drawing of a new zone
    (manual_zones) — unlike the DOCX/CSV text template
    (_build_text_review_page), which does not offer this possibility.
    `warning_html` (already escaped): EXT-35 localization warning, shown at
    the top of the toolbar; empty otherwise, the page is then unchanged."""
    return HTMLResponse(f"""
    <!doctype html>
    <html lang="{UI_LANG}">
    <head>
      <meta charset="utf-8">
      <title>{STRINGS["review_page_title"]}</title>
      <style>
        .detection {{
          position: absolute;
          background: rgba(220, 40, 40, 0.35);
          border: 1px solid rgba(220, 40, 40, 0.9);
          cursor: pointer;
        }}
        .detection.excluded {{
          background: rgba(40, 170, 40, 0.15);
          border: 1px dashed rgba(40, 140, 40, 0.7);
        }}
        .manual-zone {{
          position: absolute;
          background: rgba(40, 80, 220, 0.35);
          border: 1px solid rgba(40, 80, 220, 0.9);
          cursor: pointer;
        }}
        .page-container.manual-mode {{ cursor: crosshair; }}
        .drag-preview {{
          position: absolute;
          border: 2px dashed rgba(40, 80, 220, 0.9);
          background: rgba(40, 80, 220, 0.15);
          pointer-events: none;
        }}
        .toolbar {{
          position: sticky; top: 0; background: white; padding: 12px 0;
          border-bottom: 1px solid #ddd; margin-bottom: 16px; z-index: 10;
        }}
      </style>
    </head>
    <body style="font-family: sans-serif; max-width: 1000px; margin: 0 auto; padding: 0 20px;">
      <div class="toolbar">
        <p><a href="/">&larr; {STRINGS["restart_link"]}</a></p>
        <p>
          {STRINGS["review_zone_count_text"].format(count=total_detections)}
        </p>{warning_html}
        <button type="button" id="manual-mode-btn" onclick="toggleManualMode()" style="
            padding:8px 16px; background:#e9ecef; border:1px solid #ccc;
            border-radius:4px; cursor:pointer; margin-bottom:8px;">
          {STRINGS["add_manual_zone_button"]}
        </button>
        <form id="finalize-form" action="/api/finalize" method="post">
          <input type="hidden" name="job_id" value="{job_id}">
          <input type="hidden" name="format" value="html">
          <input type="hidden" id="excluded_ids" name="excluded_ids" value="">
          <input type="hidden" id="manual_zones" name="manual_zones" value="[]">
          {_image_check_html() if image_check else ""}
          <button type="button" onclick="submitFinalize()" style="
              padding:10px 20px; background:#0d6efd; color:white; border:none;
              border-radius:4px; cursor:pointer; font-size:1em;">
            {STRINGS["confirm_and_redact_button"]}
          </button>
        </form>
        {_cancel_job_controls(job_id)}
      </div>

      {pages_html}

      <script>
        let manualModeActive = false;
        let manualZones = [];
        let dragState = null;

        function toggleManualMode() {{
          manualModeActive = !manualModeActive;
          document.querySelectorAll('.page-container').forEach(el =>
            el.classList.toggle('manual-mode', manualModeActive));
          document.getElementById('manual-mode-btn').textContent = manualModeActive
            ? {json.dumps(STRINGS["manual_mode_active_button"])}
            : {json.dumps(STRINGS["add_manual_zone_button"])};
        }}

        document.querySelectorAll('.page-container').forEach(container => {{
          const pageIndex = parseInt(container.dataset.page, 10);

          container.addEventListener('mousedown', (e) => {{
            if (!manualModeActive || e.target.closest('.manual-zone')) return;
            const rect = container.getBoundingClientRect();
            dragState = {{
              startX: e.clientX - rect.left,
              startY: e.clientY - rect.top,
              preview: document.createElement('div'),
            }};
            dragState.preview.className = 'drag-preview';
            container.appendChild(dragState.preview);
            e.preventDefault();
          }});

          container.addEventListener('mousemove', (e) => {{
            if (!dragState) return;
            const rect = container.getBoundingClientRect();
            const curX = e.clientX - rect.left, curY = e.clientY - rect.top;
            const x0 = Math.min(dragState.startX, curX), y0 = Math.min(dragState.startY, curY);
            Object.assign(dragState.preview.style, {{
              left: x0 + 'px', top: y0 + 'px',
              width: Math.abs(curX - dragState.startX) + 'px',
              height: Math.abs(curY - dragState.startY) + 'px',
            }});
          }});

          container.addEventListener('mouseup', (e) => {{
            if (!dragState) return;
            const rect = container.getBoundingClientRect();
            const curX = e.clientX - rect.left, curY = e.clientY - rect.top;
            const x0 = Math.min(dragState.startX, curX), y0 = Math.min(dragState.startY, curY);
            const x1 = Math.max(dragState.startX, curX), y1 = Math.max(dragState.startY, curY);
            dragState.preview.remove();

            if (x1 - x0 > 6 && y1 - y0 > 6) {{
              const id = 'manual-' + Date.now() + '-' + Math.floor(Math.random() * 1000);
              manualZones.push({{ id, page: pageIndex, x0, y0, x1, y1 }});
              const zoneEl = document.createElement('div');
              zoneEl.className = 'manual-zone';
              zoneEl.dataset.id = id;
              zoneEl.title = {json.dumps(STRINGS["manual_zone_tooltip"])};
              zoneEl.tabIndex = 0;
              zoneEl.setAttribute('role', 'button');
              zoneEl.setAttribute('aria-label', {json.dumps(STRINGS["manual_zone_tooltip"])});
              Object.assign(zoneEl.style, {{
                left: x0 + 'px', top: y0 + 'px',
                width: (x1 - x0) + 'px', height: (y1 - y0) + 'px',
              }});
              zoneEl.onclick = (ev) => {{
                ev.stopPropagation();
                manualZones = manualZones.filter(z => z.id !== id);
                zoneEl.remove();
              }};
              container.appendChild(zoneEl);
            }}
            dragState = null;
          }});
        }});

        function toggleDetection(el) {{
          el.classList.toggle('excluded');
          el.setAttribute('aria-checked', String(!el.classList.contains('excluded')));
          const group = el.dataset.group;
          if (!group) return;
          // The same person may be detected several times in the
          // document (see server-side propagation) — excluding one
          // occurrence excludes all others in the same group, to avoid
          // having to click every occurrence individually.
          const state = el.classList.contains('excluded');
          document.querySelectorAll(`.detection[data-group="${{group}}"]`).forEach(sibling => {{
            sibling.classList.toggle('excluded', state);
            sibling.setAttribute('aria-checked', String(!state));
          }});
        }}

        function submitFinalize() {{
          const check = document.getElementById('image_checked');
          if (check && !check.checked) {{
            check.reportValidity();
            return;
          }}
          const excluded = Array.from(document.querySelectorAll('.detection.excluded'))
                                 .map(el => el.dataset.id);
          document.getElementById('excluded_ids').value = excluded.join(',');
          document.getElementById('manual_zones').value = JSON.stringify(
            manualZones.map(({{page, x0, y0, x1, y1}}) => ({{page, rect: [x0, y0, x1, y1]}}))
          );
          postFinalize();
        }}
      </script>
      {_finalize_script()}
    </body>
    </html>
    """)


# EXIF orientation tag (0x0112) and its values: 1 is upright, 2 to 8 turn or
# mirror the stored pixels (EXIF 2.32, table of Orientation).
_EXIF_ORIENTATION_TAG = 0x0112
_EXIF_ORIENTATIONS_TO_APPLY = range(2, 9)


def _upright_image(img: Image.Image, raw: bytes, image_format: str) -> tuple[Image.Image, bytes]:
    """EXT-78 (D-072): a phone stores its photo's pixels sideways and an EXIF
    orientation the browser applies. The preview (raw bytes, turned by the
    browser) and the zones (on the stored pixels) were then in two different
    frames, and the OCR read the letter sideways. The orientation is applied
    once, here: the job keeps the upright image, re-encoded WITHOUT any
    metadata (as the result), for the preview, the reading and the burning
    alike. An image without orientation (or with the normal one) is kept
    byte for byte."""
    if img.getexif().get(_EXIF_ORIENTATION_TAG, 1) not in _EXIF_ORIENTATIONS_TO_APPLY:
        return img, raw
    upright = ImageOps.exif_transpose(img)
    clean = _strip_image_metadata_and_encode(upright, image_format)
    reopened = Image.open(io.BytesIO(clean))
    reopened.load()
    return reopened, clean


def _handle_detect_image(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render=True):
    """
    Image detection: input validation (_open_and_validate_image), OCR +
    PII detection (_detect_image), then the same pixel review screen as
    the PDF (_build_pixel_review_page/_build_page_containers_html), adapted to a
    single image rather than multiple pages (a single "page", index 0).
    """
    img = _open_and_validate_image(raw)
    try:
        img.load()
    except Exception as exc:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["image_corrupt_truncated"],
        ) from exc

    image_format = img.format
    img, raw = _upright_image(img, raw, image_format)
    width, height = img.size

    try:
        with metrics.DETECTION_DURATION_SECONDS.labels(format="image").time():
            detections, unreadable = _read_and_detect_image(img, theme=selected_theme)
        clusters = _cluster_detections(detections)
    except HTTPException:
        raise
    except Exception as exc:
        log.warning("Échec du traitement image après ouverture réussie : %s", exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["image_invalid_structure"],
        ) from exc

    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = {
            "kind": "image",
            "raw_image": raw,
            "image_format": image_format,
            "detections": detections,
            "clusters": {c["id"]: c["member_ids"] for c in clusters},
            "review": {
                **_pixel_review_data([(width, height)], 1.0, clusters),
                # D-073: only when true, like the other optional review fields.
                **({"unreadable_image": True} if unreadable else {}),
            },
            **({"unreadable_image": True} if unreadable else {}),
            "theme": theme,
            "filename_hash": filename_hash,
            "user_sub": user_sub,
            "size_mb": size_mb,
            "created_at": time.time(),
        }
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))

    log.info(
        "Job %s en révision (image): fichier#%s, %d détection(s) (%d zone(s) après regroupement), thème=%s",
        job_id,
        filename_hash,
        len(detections),
        len(clusters),
        theme or "aucun",
    )

    if not render:
        return None
    pages_html = _build_page_containers_html(job_id, [(width, height)], clusters)
    return _build_pixel_review_page(job_id, len(clusters), pages_html, image_check=unreadable)


def _check_docx_image_count(document: WordDocument) -> None:
    """EXT-89: only the first MAX_DOCX_IMAGES images are offered for redaction;
    the others, never shown, would leave unreviewed. Refused at the analysis,
    like any other limit."""
    image_count = len(_collect_docx_image_parts(document))
    if image_count > MAX_DOCX_IMAGES:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["docx_too_many_images"].format(count=image_count, max_images=MAX_DOCX_IMAGES),
        )


def _handle_detect_docx(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render=True):
    try:
        document = WordDocument(io.BytesIO(raw))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=STRINGS["docx_unreadable"]) from exc

    try:
        blocks, note_parts = _iter_docx_paragraphs(document)
        objects = docx_objects.list_objects(document, note_parts)
        if len(blocks) > MAX_DOCX_PARAGRAPHS:
            raise HTTPException(
                status_code=400,
                detail=STRINGS["docx_too_many_paragraphs"].format(
                    count=len(blocks), max_paragraphs=MAX_DOCX_PARAGRAPHS
                ),
            )
        _check_docx_image_count(document)
        block_texts = ["".join(run.text for run in p.runs) for _, p, _ in blocks]
        # EXT-83 (D-084): the text of each chart or SmartArt is analyzed with the document, names propagated both
        # ways; its detections are not zones to redact, they decide what keeping the object requires.
        indexed_texts = list(enumerate(block_texts)) + [(f"object:{o.index}", o.text) for o in objects if o.text]
        structural = _docx_table_structural_entities(blocks, block_texts, _resolve_column_keywords(selected_theme))
        with metrics.DETECTION_DURATION_SECONDS.labels(format="docx").time():
            found = _detect_text_blocks(indexed_texts, theme=selected_theme, extra_detections=structural)
        detections = [d for d in found if not str(d["block_id"]).startswith("object:")]
        clusters = _cluster_text_detections(detections)
        object_clusters = _cluster_text_detections([d for d in found if str(d["block_id"]).startswith("object:")])
        objects_review = [
            {
                "index": o.index,
                "kind": o.kind,
                "location": o.location,
                "page": o.page,
                "text": o.text,
                "zones": [
                    {"start": c["start"], "end": c["end"], "entity_types": c["entity_types"]}
                    for c in object_clusters
                    if c["block_id"] == f"object:{o.index}"
                ],
            }
            for o in objects
        ]
    except HTTPException:
        raise
    except Exception as exc:
        log.warning("Échec du traitement DOCX après ouverture réussie : %s", exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["docx_corrupt_structure"],
        ) from exc

    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = {
            "kind": "docx",
            "raw_docx": raw,
            "detections": detections,
            "clusters": {c["id"]: c["member_ids"] for c in clusters},
            "review": _docx_review_data(blocks, block_texts, clusters, document, objects_review),
            **_term_search_data(indexed_texts),
            "theme": theme,
            "filename_hash": filename_hash,
            "user_sub": user_sub,
            "size_mb": size_mb,
            "created_at": time.time(),
        }
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))

    log.info(
        "Job %s en révision (DOCX): fichier#%s, %d détection(s) (%d zone(s) après regroupement), thème=%s",
        job_id,
        filename_hash,
        len(detections),
        len(clusters),
        theme or "aucun",
    )

    if not render:
        return None
    clusters_by_block: dict[int, list[dict]] = {}
    for c in clusters:
        clusters_by_block.setdefault(c["block_id"], []).append(c)

    blocks_html_parts = []
    rendered_count = 0
    truncated = False
    for block_id, (label, _, _table_ref) in enumerate(blocks):
        text = block_texts[block_id]
        if not text.strip():
            continue
        if rendered_count >= MAX_REVIEW_ROWS:
            truncated = True
            break
        rendered = _render_highlighted_text(text, clusters_by_block.get(block_id, []))
        label_text = STRINGS.get(f"docx_block_label_{label}", label)
        label_html = f'<span class="doc-block-label">{html.escape(label_text)}</span>' if label != "body" else ""
        blocks_html_parts.append(
            f'<div class="doc-block"{f" data-block={chr(34)}{block_id}{chr(34)}" if ENABLE_MANUAL_TERMS else ""}>'
            f"{label_html}{rendered}</div>"
        )
        rendered_count += 1

    limitation_note = (
        '<p style="color:#a15c00; font-size:0.85em; background:#fff8e6; padding:8px 12px; '
        f'border-radius:4px;">{STRINGS["docx_limitation_warning"]}</p>'
    )
    if truncated:
        limitation_note += (
            '<p style="color:#a15c00; font-size:0.85em; background:#fff8e6; padding:8px 12px; '
            f'border-radius:4px;">{STRINGS["docx_truncated_note"].format(max_rows=MAX_REVIEW_ROWS)}</p>'
        )

    images_html = _build_docx_objects_review_section(objects_review) + _build_docx_images_review_section(
        document, _undisplayed_docx_images(document)
    )

    return _build_text_review_page(
        job_id=job_id,
        total_detections=len(clusters),
        blocks_html="".join(blocks_html_parts),
        extra_note=limitation_note + _manual_terms_panel(job_id, images_note=True),
        images_html=images_html,
    )


def _handle_detect_csv(raw, theme, selected_theme, job_id, filename_hash, user_sub, size_mb, render=True):
    text, _encoding = _decode_csv_bytes(raw)
    delimiter = _detect_csv_delimiter(text)
    rows = _parse_csv_rows(text, delimiter)

    total_cells = sum(len(r) for r in rows)
    if total_cells > MAX_CSV_CELLS:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["csv_too_many_cells"].format(count=total_cells, max_cells=MAX_CSV_CELLS),
        )

    try:
        indexed_texts = [(f"{r}:{c}", cell) for r, row in enumerate(rows) for c, cell in enumerate(row)]
        structural = _csv_structural_entities(rows, _resolve_column_keywords(selected_theme))
        with metrics.DETECTION_DURATION_SECONDS.labels(format="csv").time():
            detections = _detect_text_blocks(indexed_texts, theme=selected_theme, extra_detections=structural)
        clusters = _cluster_text_detections(detections)
    except HTTPException:
        raise
    except Exception as exc:
        log.warning("Échec du traitement CSV après lecture réussie : %s", exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["csv_corrupt_structure"],
        ) from exc

    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = {
            "kind": "csv",
            "csv_text": text,
            "csv_delimiter": delimiter,
            "detections": detections,
            "clusters": {c["id"]: c["member_ids"] for c in clusters},
            "review": _csv_review_data(rows, clusters),
            **_term_search_data(indexed_texts),
            "theme": theme,
            "filename_hash": filename_hash,
            "user_sub": user_sub,
            "size_mb": size_mb,
            "created_at": time.time(),
        }
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))

    log.info(
        "Job %s en révision (CSV): fichier#%s, %d détection(s) (%d zone(s) après regroupement), thème=%s, délimiteur=%r",
        job_id,
        filename_hash,
        len(detections),
        len(clusters),
        theme or "aucun",
        delimiter,
    )

    if not render:
        return None
    clusters_by_block: dict[str, list[dict]] = {}
    for c in clusters:
        clusters_by_block.setdefault(c["block_id"], []).append(c)

    truncated = len(rows) > MAX_REVIEW_ROWS
    table_rows_html = []
    for row_idx, row in enumerate(rows[:MAX_REVIEW_ROWS]):
        cells_html = []
        for col_idx, cell in enumerate(row):
            rendered = _render_highlighted_text(cell, clusters_by_block.get(f"{row_idx}:{col_idx}", []))
            cell_attr = f' data-block="{row_idx}:{col_idx}"' if ENABLE_MANUAL_TERMS else ""
            cells_html.append(f'<td style="border:1px solid #ddd; padding:4px 8px;"{cell_attr}>{rendered}</td>')
        table_rows_html.append(f"<tr>{''.join(cells_html)}</tr>")

    table_html = (
        f'<table style="border-collapse:collapse; width:100%; font-size:0.9em;">{"".join(table_rows_html)}</table>'
    )

    truncation_note = (
        (
            '<p style="color:#a15c00; font-size:0.85em; background:#fff8e6; padding:8px 12px; '
            f'border-radius:4px;">{STRINGS["csv_truncated_note"].format(max_rows=MAX_REVIEW_ROWS, total_rows=len(rows))}</p>'
        )
        if truncated
        else ""
    )

    return _build_text_review_page(
        job_id=job_id,
        total_detections=len(clusters),
        blocks_html=table_html,
        extra_note=truncation_note + _manual_terms_panel(job_id, images_note=False),
    )


def _request_user(request: Request) -> str:
    """Caller identity (OIDC `sub`, D-057 point 9) for the text API's audit
    (`/api/v1/`, which refuses a request without identity beforehand, D-035).
    The document flow uses _document_user, which has no fallback (EXT-47)."""
    return _strip_unicode_control_and_format_chars(request.headers.get("x-auth-request-user", "inconnu"))


def _document_user(request: Request) -> str:
    """Caller identity of the document flow as guaranteed by oauth2-proxy via
    Traefik (`X-Auth-Request-User`, replaced — never passed through as-is —
    by the forwardAuth), sanitized like every logged value so that ownership
    comparisons are exact.

    D-057 point 9: the identity is the OIDC `sub`, which oauth2-proxy puts in
    X-Auth-Request-User for a cookie session and for a bearer token alike
    (observed on the lab stack on 2026-10-12, v7.15.5). The e-mail is not an
    identity any more: optional in a token, and replaced by the `sub` when a
    token has none, it would split one person into two owners and quotas.

    EXT-47: a missing or empty identity used to fall back to "inconnu",
    shared by every such request (ownership of their jobs, one common quota).
    Reachable through Traefik: oauth2-proxy accepts a bearer token whose
    `sub` is empty and sets no identity header (throwaway trial of the
    "option 2" phase): 403, like /api/v1/ (D-035)."""
    user = _strip_unicode_control_and_format_chars(request.headers.get("x-auth-request-user", ""))
    if not user.strip():
        raise HTTPException(status_code=403, detail=STRINGS["identity_missing"])
    return user


def _request_origin(request: Request) -> str | None:
    """Origin the browser declares for the request: the Origin header, else
    the scheme and host of the Referer (Referrer-Policy: same-origin keeps it
    on the application's own requests). None when neither is usable."""
    origin = request.headers.get("origin")
    if origin is not None:
        return origin
    referer = request.headers.get("referer", "")
    try:
        parts = urllib.parse.urlsplit(referer)
    except ValueError:
        return None
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}"


def _require_same_origin(request: Request) -> None:
    """D-048 point 3: a state-changing document request must come from the
    application's own pages. Exact comparison with APP_ORIGIN; a missing
    origin, "null" (sandboxed or privacy-stripped), another scheme, host or
    port are all refused. Fails closed when APP_DOMAIN is unset."""
    if APP_ORIGIN is None or _request_origin(request) != APP_ORIGIN:
        raise HTTPException(status_code=403, detail=STRINGS["cross_origin_refused"])


def _retry_after_seconds(created_ats: list[float], now: float) -> int:
    """Seconds until the user's oldest pending job leaves the queue: its
    remaining review time plus one sweep period (it is purged by the next
    pass, not at expiry). Without a stored job (only a detection still
    running), one detection deadline."""
    if not created_ats:
        return MAX_DETECTION_SECONDS
    remaining = JOB_REVIEW_TTL_SECONDS - (now - min(created_ats)) + SWEEP_INTERVAL_SECONDS
    return max(1, math.ceil(remaining))


# An analysis under way holds its file, then, while its result comes back,
# the file returned with the job as well: twice the file at worst (measured
# 2026-12-24, probe of the app process: no other copy).
ANALYSIS_RESERVED_FILES = 2


def _memory_mb(value: object) -> float:
    """Memory held by a job (MAX_PENDING_MB): the sizes of every object it
    reaches, each counted once. Measured 2026-12-24 on a 50-page scan (48 MiB,
    8 000 detections): 1.2 to 1.65 times its file in the app process, which
    this estimate follows (test_pending_megabytes.py)."""
    seen: set[int] = set()
    todo = [value]
    total = 0
    while todo:
        item = todo.pop()
        if id(item) in seen:
            continue
        seen.add(id(item))
        total += sys.getsizeof(item)
        if isinstance(item, dict):
            todo.extend(item.keys())
            todo.extend(item.values())
        elif isinstance(item, (list, tuple, set, frozenset)):
            todo.extend(item)
    return total / (1024 * 1024)


def _pending_memory_mb() -> float:
    """What the pending documents hold (caller holds _PENDING_JOBS_LOCK)."""
    stored = sum(job.get("memory_mb", job.get("size_mb", 0.0)) for job in PENDING_JOBS.values())
    return stored + sum(_PENDING_RESERVED_MB.values())


def _reserve_pending_place(user: str, size_mb: float = 0.0) -> None:
    """Takes one pending place for `user` or refuses the upload: 429 with
    Retry-After when their own quota is full (EXT-51), 503 when the global
    cap is, in documents or in megabytes (MAX_PENDING_MB). A refusal at the
    entrance only: nothing already admitted is ever dropped to make room.
    Caller holds _PENDING_JOBS_LOCK."""
    if MAX_PENDING_JOBS_PER_USER:
        created_ats = [job["created_at"] for job in PENDING_JOBS.values() if job.get("user_sub") == user]
        if len(created_ats) + _PENDING_RESERVATIONS.get(user, 0) >= MAX_PENDING_JOBS_PER_USER:
            log.warning("Quota par utilisateur atteint (%d document(s) en attente)", MAX_PENDING_JOBS_PER_USER)
            raise HTTPException(
                status_code=429,
                detail=STRINGS["too_many_pending_jobs_user"].format(count=MAX_PENDING_JOBS_PER_USER),
                headers={"Retry-After": str(_retry_after_seconds(created_ats, time.time()))},
            )
    if len(PENDING_JOBS) + sum(_PENDING_RESERVATIONS.values()) >= MAX_PENDING_JOBS:
        raise HTTPException(status_code=503, detail=STRINGS["too_many_pending_jobs"])
    if MAX_PENDING_MB and _pending_memory_mb() + size_mb > MAX_PENDING_MB:
        log.warning("Plafond des documents en attente atteint (%d Mo)", MAX_PENDING_MB)
        raise HTTPException(status_code=503, detail=STRINGS["too_many_pending_megabytes"].format(max_mb=MAX_PENDING_MB))
    _PENDING_RESERVATIONS[user] = _PENDING_RESERVATIONS.get(user, 0) + 1
    _PENDING_RESERVED_MB[user] = _PENDING_RESERVED_MB.get(user, 0.0) + size_mb


def _release_pending_place(user: str, size_mb: float = 0.0) -> None:
    """Gives back the place taken by _reserve_pending_place. Caller holds
    _PENDING_JOBS_LOCK."""
    left = _PENDING_RESERVATIONS.get(user, 0) - 1
    if left > 0:
        _PENDING_RESERVATIONS[user] = left
        _PENDING_RESERVED_MB[user] = max(0.0, _PENDING_RESERVED_MB.get(user, 0.0) - size_mb)
    else:
        _PENDING_RESERVATIONS.pop(user, None)
        _PENDING_RESERVED_MB.pop(user, None)


def _get_pending_job_for(job_id: str, request: Request, pop: bool = False) -> dict:
    """Finds a job pending review **belonging to the caller**.

    Until now, knowing a `job_id` (uuid4, unpredictable, but present in
    Traefik's access logs and the browser's history) was enough to
    see the ORIGINAL document preview (before redaction) of any
    other user and finalize their job in their place. Audit decision 1.18
    (no ownership check on download) relied on
    "file already redacted" — an argument that doesn't apply here. A job belonging to another
    user is treated exactly like a non-existent job (404), without
    revealing its existence, and above all without removing it from the queue (`pop`
    only once ownership is confirmed) — otherwise a third party could
    destroy another user's job under review just by attempting this."""
    user = _document_user(request)
    with _PENDING_JOBS_LOCK:
        job = PENDING_JOBS.get(job_id)
        if job is None or job.get("user_sub") != user:
            raise HTTPException(status_code=404, detail=STRINGS["job_not_found_expired"])
        if pop:
            PENDING_JOBS.pop(job_id, None)
            metrics.PENDING_JOBS.set(len(PENDING_JOBS))
    return job


@app.get("/api/preview_image/{job_id}/{page_index}")
async def preview_image(job_id: str, page_index: int, request: Request):
    """Runs _preview_image_sync on a preview thread; PyMuPDF renders in a child
    process, never in this one (EXT-34, EXT-95)."""
    return await _run_preview_work(_preview_image_sync, job_id, page_index, request)


def _preview_image_sync(job_id: str, page_index: int, request: Request):
    """Renders a page of the PDF (or the whole image, for an image job) that is
    pending review — only for the job's owner (preview of the
    ORIGINAL document, see _get_pending_job_for)."""
    job = _get_pending_job_for(job_id, request)

    if job.get("kind") == "image":
        if page_index != 0:
            raise HTTPException(status_code=404, detail=STRINGS["page_not_found"])
        # Original raw bytes (already validated in Phase 1 at detection
        # time): this is the pre-redaction PREVIEW, exactly like for PDF —
        # the actual redaction only happens at finalization.
        media_type = "image/png" if job["image_format"] == "PNG" else "image/jpeg"
        return Response(content=job["raw_image"], media_type=media_type)

    if job.get("kind") != "pdf":
        raise HTTPException(status_code=400, detail=STRINGS["image_preview_pdf_image_only"])

    return Response(content=_render_page_isolated(job["raw_pdf"], page_index), media_type="image/png")


def _apply_selected_redactions(doc: fitz.Document, detections: list[dict], excluded_ids: set) -> dict:
    """
    Applies redaction only for detections whose id is
    NOT in excluded_ids (those the user unchecked during review).
    """
    summary: dict[str, int] = {}
    by_page: dict[int, list[dict]] = {}
    for d in detections:
        if d["id"] not in excluded_ids:
            by_page.setdefault(d["page"], []).append(d)

    for page_index, page_detections in by_page.items():
        page = doc[page_index]
        for d in page_detections:
            page.add_redact_annot(fitz.Rect(d["page_rect"]), fill=(0, 0, 0))
            summary[d["entity_type"]] = summary.get(d["entity_type"], 0) + 1
        page.apply_redactions()

    return summary


class _RedactionIncomplete(Exception):
    """A redaction the reviewer asked for, already checked, that could still not
    be applied: the generation stops (EXT-89), it never goes on without it."""


def _checked_manual_zones(job: dict, raw: str) -> list[dict]:
    """The manual zones of the finalize form, each checked against the job's
    pages BEFORE the job leaves the queue (EXT-89, D-092): a zone that cannot
    be applied blocks the generation with a message naming it, instead of
    being skipped. Preview pixels, like the review page sends them."""
    try:
        zones = json.loads(raw)
    except (json.JSONDecodeError, TypeError, ValueError, RecursionError) as exc:
        # RecursionError: a deeply nested array ("[[[[...") of ~200 KB exceeds the decoder's depth.
        raise HTTPException(status_code=400, detail=STRINGS["manual_zones_unreadable"]) from exc
    if not isinstance(zones, list):
        raise HTTPException(status_code=400, detail=STRINGS["manual_zones_unreadable"])
    if len(zones) > MAX_MANUAL_ZONES:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["too_many_manual_zones"].format(count=len(zones), max_zones=MAX_MANUAL_ZONES),
        )
    if not zones:
        return []
    if job.get("kind", "pdf") not in ("pdf", "image"):
        raise HTTPException(status_code=400, detail=STRINGS["manual_zones_not_supported"])
    review = job.get("review", {})
    zoom, pages = review.get("zoom", PREVIEW_ZOOM), review.get("pages", [])
    checked = []
    for index, zone in enumerate(zones, 1):
        page = zone.get("page") if isinstance(zone, dict) else None
        rect = zone.get("rect") if isinstance(zone, dict) else None
        valid = (
            type(page) is int
            and 0 <= page < len(pages)
            and _is_rect(rect)
            and all(type(v) in (int, float) and math.isfinite(v) for v in rect)
        )
        if valid:
            width, height = pages[page][0] * zoom, pages[page][1] * zoom
            x0, x1 = sorted((rect[0], rect[2]))
            y0, y1 = sorted((rect[1], rect[3]))
            valid = min(x1, width) - max(x0, 0) > 0 and min(y1, height) - max(y0, 0) > 0
        if not valid:
            raise HTTPException(status_code=400, detail=STRINGS["manual_zone_invalid"].format(index=index))
        # Drawn from right to left or bottom to top: ordered, else the rectangle would be empty for PyMuPDF.
        checked.append({"page": page, "rect": [float(x0), float(y0), float(x1), float(y1)]})
    return checked


def _term_search_data(indexed_texts: list) -> dict:
    """D-092: the blocks a term is searched in and their index, kept with the
    job when ENABLE_MANUAL_TERMS is true. Built here, in the analysis' child
    process: normalizing and folding a long document takes seconds on one CPU
    (manual_terms_cost.py), which must not land on the single worker."""
    if not ENABLE_MANUAL_TERMS:
        return {}
    return {"term_blocks": indexed_texts, "term_index": manual_terms.TermIndex(indexed_texts)}


def _review_shown_blocks(job: dict) -> set:
    """Blocks the review shows (same MAX_REVIEW_ROWS cut as the page and the API)."""
    review = job.get("review", {})
    if job["kind"] == "docx":
        return {block["id"] for block in review.get("blocks", [])}
    return {f"{r}:{c}" for r, row in enumerate(review.get("rows", [])) for c in range(len(row))}


def _search_manual_term(job_id: str, job: dict, term: str) -> dict:
    """D-092: every occurrence of `term` in a DOCX or CSV under review
    (manual_terms.py), kept with the job under a term id; the finalization
    masks exactly these intervals when the reviewer sends the id back.
    Occurrences inside a chart or SmartArt are not masked (the object is kept
    or removed whole): they make keeping it ask for the confirmation (EXT-83).
    Returned: the occurrences of the blocks the review shows, up to
    MAX_TERM_OCCURRENCES_SHOWN, with code point and UTF-16 offsets like the
    extension's review zones; `hidden` counts the others (beyond the review
    cut or the shown limit), masked all the same and never refused. An
    occurrence id is the term's serial and the occurrence's rank (12 hex):
    nothing is stored per occurrence but its 12 compact bytes. The term itself
    is neither stored nor logged."""
    if job.get("kind") not in ("docx", "csv") or "term_blocks" not in job:
        raise HTTPException(status_code=400, detail=STRINGS["manual_terms_not_supported"])
    if len(term) > MAX_TERM_CHARS:
        raise HTTPException(status_code=400, detail=STRINGS["manual_term_too_long"].format(max_chars=MAX_TERM_CHARS))
    pattern = manual_terms.compile_term(term)
    if pattern is None:
        raise HTTPException(status_code=400, detail=STRINGS["manual_term_too_short"])
    index = job.get("term_index")
    if index is None:
        index = job["term_index"] = manual_terms.TermIndex(job["term_blocks"])
    found = index.find(pattern)
    blocks = [index.block(p) for p in found.positions]
    objects = sorted({int(str(b).split(":", 1)[1]) for b in blocks if str(b).startswith("object:")})
    in_text = manual_terms.Occurrences(*(array.array("I") for _ in range(3)))
    for position, block, start, end in zip(found.positions, blocks, found.starts, found.ends, strict=True):
        if not str(block).startswith("object:"):
            in_text.positions.append(position)
            in_text.starts.append(start)
            in_text.ends.append(end)
    if not len(found):
        raise HTTPException(status_code=400, detail=STRINGS["manual_term_not_found"])
    digest = in_text.digest() + ",".join(map(str, objects)).encode()
    with _PENDING_JOBS_LOCK:
        terms = job.setdefault("manual_terms", {})
        term_id = next((tid for tid, stored in terms.items() if stored["digest"] == digest), None)
        if term_id is None:  # the same selection twice is the same term
            if len(terms) >= MAX_MANUAL_TERMS:
                raise HTTPException(
                    status_code=400, detail=STRINGS["too_many_manual_terms"].format(max_terms=MAX_MANUAL_TERMS)
                )
            term_id = uuid.uuid4().hex[:12]
            terms[term_id] = {"serial": len(terms), "digest": digest, "occurrences": in_text, "objects": objects}
        stored = terms[term_id]
    shown = _review_shown_blocks(job)
    occurrences = []
    kept: manual_terms.Occurrences = stored["occurrences"]
    for rank, (position, start, end) in enumerate(zip(kept.positions, kept.starts, kept.ends, strict=True)):
        if len(occurrences) >= MAX_TERM_OCCURRENCES_SHOWN:
            break
        block = index.block(position)
        if block in shown:
            start16, end16 = manual_terms.utf16_offsets(index.text(position), start, end)
            occurrences.append(
                {
                    "id": f"{stored['serial']:04x}{rank:08x}",
                    "block": block,
                    "start": start,
                    "end": end,
                    "start_utf16": start16,
                    "end_utf16": end16,
                }
            )
    log.info("Job %s : terme ajouté à la main, %d occurrence(s), %d objet(s)", job_id, len(kept), len(objects))
    return {
        "term_id": term_id,
        "count": len(kept),
        "hidden": len(kept) - len(occurrences),
        "occurrences": occurrences,
        "objects": objects,
    }


def _checked_terms_and_objects(
    job: dict, term_ids: str, excluded_ids: str, kept_ids: str, confirmed_ids: str
) -> tuple[tuple[dict, int], set[int]]:
    """The reviewer's terms (D-092) and the objects kept (EXT-83), checked
    together: a term found in a kept object asks for its confirmation."""
    term_intervals, term_count, term_objects = _checked_manual_terms(job, term_ids, excluded_ids)
    return (term_intervals, term_count), _checked_kept_objects(job, kept_ids, confirmed_ids, term_objects)


def _generate_kind(
    job: dict,
    job_id: str,
    kind: str,
    excluded_set: set,
    manual_zones_data: list,
    redacted_image_id_set: set,
    kept_objects: set,
    term_intervals: tuple[dict, int],
) -> tuple[dict, Path, int]:
    """The final file of a job, by kind (in the generation's child process)."""
    if kind == "pdf":
        return _finalize_pdf_job(job, job_id, excluded_set, manual_zones_data)
    if kind == "docx":
        return _finalize_docx_job(
            job, job_id, excluded_set, redacted_image_id_set, kept_objects=kept_objects, term_intervals=term_intervals
        )
    if kind == "csv":
        return _finalize_csv_job(job, job_id, excluded_set, term_intervals)
    if kind == "image":
        return _finalize_image_job(job, job_id, excluded_set, manual_zones_data)
    raise HTTPException(status_code=400, detail=STRINGS["unknown_document_type"])  # pragma: no cover - defensive


def _generate_in_child(*args: object) -> tuple:
    """In the child process: _generate_kind's outcome, a redaction that could
    not be applied handed back as such (_RedactionIncomplete is not sent
    across processes); a refusal (HTTPException) goes back by itself."""
    try:
        summary, output_path, manual_count = _generate_kind(*args)
    except _RedactionIncomplete:
        return ("incomplete",)
    return ("done", summary, str(output_path), manual_count)


def _generate_isolated(job: dict, job_id: str, *args: object) -> tuple[dict, Path, int]:
    """EXT-93 (decision of 2026-12-24): the final file is written by a child
    process, as the analysis is (document_worker), killed at the deadline
    (MAX_DETECTION_SECONDS: the generation of a dense 100-page PDF took
    13.6 s, D-093). Measured on the lot, the file is the one generated before
    (test_generation_isolated.py). On any failure no partial file stays."""
    try:
        outcome = document_worker.run_isolated(
            "main",
            "_generate_in_child",
            (job, job_id, *args),
            MAX_DETECTION_SECONDS + DETECTION_KILL_MARGIN_SECONDS,
        )
    except document_worker.WorkTimedOut as exc:
        _drop_partial_outputs(job_id)
        log.warning("Job %s : génération arrêtée à l'échéance (%d s), processus tué", job_id, MAX_DETECTION_SECONDS)
        raise HTTPException(
            status_code=500, detail=STRINGS["generation_timeout"].format(max_seconds=MAX_DETECTION_SECONDS)
        ) from exc
    except (document_worker.WorkCrashed, RuntimeError) as exc:
        _drop_partial_outputs(job_id)
        log.error("Job %s : la génération s'est arrêtée sans réponse (%s)", job_id, type(exc).__name__)
        raise HTTPException(status_code=500, detail=STRINGS["generation_failed"]) from exc
    except BaseException:
        _drop_partial_outputs(job_id)
        raise
    if outcome[0] == "incomplete":
        raise _RedactionIncomplete
    _, summary, output_path, manual_count = outcome
    return summary, Path(output_path), manual_count


def _drop_partial_outputs(job_id: str) -> None:
    """A generation stopped midway may have begun its file (named after the job)."""
    for path in WORKDIR.glob(f"{job_id}-*"):
        path.unlink(missing_ok=True)


def _requeue_failed(job_id: str, job: dict) -> None:
    """EXT-93: a generation that failed gives the job back to the queue; the
    reviewer keeps the review, and the expiry still purges it (D-015)."""
    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = job
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))
    log.warning("Job %s (%s) : génération en échec, révision conservée", job_id, job.get("kind"))


def _requeue_incomplete(job_id: str, job: dict) -> None:
    """D-092: a redaction that could not be applied gives the job back to the queue."""
    with _PENDING_JOBS_LOCK:
        PENDING_JOBS[job_id] = job
        metrics.PENDING_JOBS.set(len(PENDING_JOBS))
    log.error("Job %s (%s) : un masquage demandé n'a pas été appliqué, rien n'est généré", job_id, job.get("kind"))


def _checked_manual_terms(job: dict, term_ids: str, excluded_ids: str) -> tuple[dict, int, frozenset[int]]:
    """D-092, before the job leaves the queue: the terms the reviewer kept, as
    the intervals to mask by block (minus the occurrences unchecked), their
    number, and the objects they appear in. An unknown term is refused, never
    ignored; an unknown occurrence id unchecks nothing (more is masked, never less)."""
    ids = {i for i in term_ids.split(",") if i}
    excluded = {i for i in excluded_ids.split(",") if i}
    if not ids:
        return {}, 0, frozenset()
    if job.get("kind") not in ("docx", "csv") or "term_blocks" not in job:
        raise HTTPException(status_code=400, detail=STRINGS["manual_terms_not_supported"])
    if len(ids) > MAX_MANUAL_TERMS:
        raise HTTPException(status_code=400, detail=STRINGS["too_many_manual_terms"].format(max_terms=MAX_MANUAL_TERMS))
    if len(excluded) > MAX_EXCLUDED_IDS:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["too_many_excluded_zones"].format(count=len(excluded), max_ids=MAX_EXCLUDED_IDS),
        )
    terms = job.get("manual_terms", {})
    if not ids <= terms.keys():
        raise HTTPException(status_code=400, detail=STRINGS["manual_term_unknown"])
    index = job["term_index"]
    by_block: dict = {}
    count = 0
    for term_id in sorted(ids):
        stored = terms[term_id]
        occurrences: manual_terms.Occurrences = stored["occurrences"]
        prefix = f"{stored['serial']:04x}"
        for rank, (position, start, end) in enumerate(
            zip(occurrences.positions, occurrences.starts, occurrences.ends, strict=True)
        ):
            if excluded and f"{prefix}{rank:08x}" in excluded:
                continue
            by_block.setdefault(index.block(position), []).append((start, end))
            count += 1
    return by_block, count, frozenset(i for term_id in ids for i in terms[term_id]["objects"])


def _apply_manual_redactions(doc: fitz.Document, manual_zones: list[dict]) -> int:
    """
    Applies redaction on zones manually drawn by the user
    (false negatives fixed by hand). The received coordinates are in preview
    pixels (display_rect), converted back to PDF coordinates via PREVIEW_ZOOM,
    exactly like for automatic detections.
    """
    count = 0
    by_page: dict[int, list] = {}
    # Every zone, already checked by _checked_manual_zones (EXT-89: the former
    # manual_zones[:200] dropped zones 201 to MAX_MANUAL_ZONES in silence).
    for zone in manual_zones:
        by_page.setdefault(zone["page"], []).append(zone["rect"])

    for page_index, rects in by_page.items():
        page = doc[page_index]
        page_bounds = page.rect
        for x0, y0, x1, y1 in rects:
            pdf_rect = fitz.Rect(
                x0 / PREVIEW_ZOOM,
                y0 / PREVIEW_ZOOM,
                x1 / PREVIEW_ZOOM,
                y1 / PREVIEW_ZOOM,
            )
            pdf_rect.intersect(page_bounds)
            if pdf_rect.is_empty:
                raise _RedactionIncomplete
            page.add_redact_annot(pdf_rect, fill=(0, 0, 0))
            count += 1
        page.apply_redactions()

    return count


_RECT_VALUES = 4  # x0, y0, x1, y1


def _is_rect(value: object) -> bool:
    """A manual zone's rectangle as the review page sends it: four values."""
    return isinstance(value, list) and len(value) == _RECT_VALUES


def _rasterize_image_pages(
    doc: fitz.Document,
    image_pages: set,
    detections: list[dict],
    excluded_ids: set,
    manual_zones: list,
) -> tuple[dict, int]:
    """Finalization of the image pages (EXT-74, D-069): every one of them is
    rebuilt as an image (pdf_pages.rasterize_page), its kept detections and
    manual zones burnt into the pixels, even when it has none — its text
    layer, if any, never reaches the output. Manual zones arrive in preview
    pixels, like for _apply_manual_redactions. Returns the summary per
    entity type and the number of manual zones burnt."""
    summary: dict[str, int] = {}
    manual_count = 0
    for page_index in sorted(image_pages):
        if page_index < 0 or page_index >= len(doc):
            continue
        rects = []
        for d in detections:
            if d["page"] == page_index and d["id"] not in excluded_ids:
                rects.append(d["page_rect"])
                summary[d["entity_type"]] = summary.get(d["entity_type"], 0) + 1
        manual = [
            [value / PREVIEW_ZOOM for value in zone["rect"]]
            for zone in manual_zones
            if isinstance(zone, dict) and zone.get("page") == page_index and _is_rect(zone.get("rect"))
        ]
        page = doc[page_index]
        _check_page_images_sane(page)
        _, burnt_manual = pdf_pages.rasterize_page(page, [rects, manual], pdf_pages.ocr_zoom(page, MAX_IMAGE_PIXELS))
        manual_count += burnt_manual
    return summary, manual_count


def _wipe_pdf_metadata(doc: fitz.Document) -> None:
    """
    Clears metadata likely to carry an identity (author,
    creator/producer, creation/modification dates, title, subject,
    keywords) and the associated XMP packet. `apply_redactions()` only
    touches the visible content of pages; without this cleanup, the
    "anonymized" document remains dated and attributed like the original — same
    underlying point as for DOCX (_wipe_core_properties): a structured field whose
    nature is known by convention, no need to run it through NER.
    """
    doc.set_metadata({})
    if doc.xref_xml_metadata():
        doc.del_xml_metadata()


def _finalize_pdf_job(job: dict, job_id: str, excluded_set: set, manual_zones_data: list) -> tuple[dict, Path, int]:
    """PDF finalization logic."""
    doc = fitz.open(stream=job["raw_pdf"], filetype="pdf")
    # Lot 3: a text page whose images held a value is rebuilt as an image too (zones burnt into the pixels).
    image_pages = set(job.get("image_pages", ())) | set(job.get("image_text_pages", ()))
    try:
        # D-082: fields and annotations become page content (the redactions do not reach a field's value);
        # a page that still hides something is rebuilt from its display alone (EXT-81).
        hidden_content.bake_pdf(doc)
        image_pages |= hidden_content.pdf_pages_hiding_content(doc)
        summary = _apply_selected_redactions(
            doc, [d for d in job["detections"] if d["page"] not in image_pages], excluded_set
        )
        text_zones = [zone for zone in manual_zones_data if zone["page"] not in image_pages]
        manual_count = _apply_manual_redactions(doc, text_zones)
        image_summary, image_manual = _rasterize_image_pages(
            doc,
            image_pages,
            _shown_zone_rects(job["detections"], job.get("clusters", {})),
            excluded_set,
            manual_zones_data,
        )
        manual_count += image_manual
        if manual_count != len(manual_zones_data):
            raise _RedactionIncomplete
        for entity_type, count in image_summary.items():
            summary[entity_type] = summary.get(entity_type, 0) + count
        if manual_count:
            summary["MANUEL"] = summary.get("MANUEL", 0) + manual_count

        _wipe_pdf_metadata(doc)
        hidden_content.strip_pdf(doc)

        theme = job["theme"]
        theme_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", theme) if theme else "document"
        output_path = WORKDIR / f"{job_id}-{theme_slug}-anonymise.pdf"
        # garbage=4 + clean=True: purges objects that became orphaned after
        # apply_redactions() (the old pre-redaction page content is
        # never removed from the file by default, only dereferenced —
        # see the session finding verified on caviar_test.pdf: original
        # text recoverable in cleartext in the "anonymized" file with any
        # tool that walks all PDF objects instead of following
        # only the current page tree).
        doc.save(output_path, garbage=4, clean=True, deflate=True)
    except HTTPException:
        raise
    except Exception as exc:
        log.warning("Échec de la finalisation PDF (job %s) : %s", job_id, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["pdf_finalize_corrupt"],
        ) from exc
    finally:
        doc.close()
    return summary, output_path, manual_count


_IMAGE_MODES_KEPT_AS_IS = ("RGB", "RGBA", "L", "LA")


def _normalize_image_mode_for_editing(img: "Image.Image") -> "Image.Image":
    """
    Converts to a mode that is directly drawable/encodable before redaction
    (e.g. indexed palette "P", CMYK...) — the redaction rectangle's
    fill color depends on the mode (see _black_fill_for_mode), so
    we first normalize to a small set of known modes rather than
    handling every possible Pillow mode.
    """
    if img.mode == "P":
        return img.convert("RGBA" if "transparency" in img.info else "RGB")
    if img.mode not in _IMAGE_MODES_KEPT_AS_IS:
        return img.convert("RGB")
    return img


def _black_fill_for_mode(mode: str):
    if mode == "RGBA":
        return (0, 0, 0, 255)
    if mode == "LA":
        return (0, 0)
    if mode == "L":
        return 0
    return (0, 0, 0)  # RGB and any mode already normalized to RGB


def _zone_summary(job: dict, excluded_cluster_ids: set) -> dict[str, int]:
    """Kept zones per entity type (D-073): each zone shown to the reviewer
    (a cluster of detections) counts once, under the type most of its
    detections carry (ties: alphabetical order), whatever the number of
    detections behind it. An excluded zone is not counted. A PDF detection
    standing for several identical ones counts for its "weight"
    (perf/pdf-longs, _detect_pdf)."""
    types = {d["id"]: (d["entity_type"], d.get("weight", 1)) for d in job["detections"]}
    summary: dict[str, int] = {}
    for cluster_id, members in job.get("clusters", {}).items():
        if cluster_id in excluded_cluster_ids:
            continue
        counts: dict[str, int] = {}
        for member in members:
            if member in types:
                entity_type, weight = types[member]
                counts[entity_type] = counts.get(entity_type, 0) + weight
        if counts:
            entity_type = min(counts, key=lambda t: (-counts[t], t))
            summary[entity_type] = summary.get(entity_type, 0) + 1
    return summary


def _shown_zone_rects(detections: list[dict], clusters: dict[str, list[str]]) -> list[dict]:
    """The detections of a pixel job (image, PDF page read as an image) with
    the rectangle of the zone the reviewer saw: the bounding box of their
    group (_cluster_detections), what is burnt is what was shown (D-072).
    Observed: with two readings (page_reading), a word's two boxes overlap
    without matching; their group showed their bounding box, the burning
    drew each box, and a corner of the shown zone kept the paper (gray 184).
    A group is excluded whole (cluster id -> its members): burning its box
    never burns what the reviewer excluded. Never smaller than a member."""
    box_of: dict[str, list[float]] = {}
    by_id = {d["id"]: d for d in detections}
    for members in clusters.values():
        rects = [by_id[m]["page_rect"] for m in members if m in by_id]
        if rects:
            union = [
                min(r[0] for r in rects),
                min(r[1] for r in rects),
                max(r[2] for r in rects),
                max(r[3] for r in rects),
            ]
            for member in members:
                box_of[member] = union
    return [{**d, "page_rect": box_of.get(d["id"], d["page_rect"])} for d in detections]


def _apply_selected_image_redactions(
    draw: "ImageDraw.ImageDraw", mode: str, detections: list[dict], excluded_ids: set
) -> dict:
    """Draws an opaque solid rectangle directly into the pixels for
    each non-excluded detection — same guarantees as PDF redaction
    (redact_annot): the original pixels under the rectangle are overwritten,
    not merely covered by a layer."""
    summary: dict[str, int] = {}
    fill = _black_fill_for_mode(mode)
    for d in detections:
        if d["id"] in excluded_ids:
            continue
        x0, y0, x1, y1 = d["page_rect"]
        draw.rectangle([x0, y0, x1, y1], fill=fill)
        summary[d["entity_type"]] = summary.get(d["entity_type"], 0) + 1
    return summary


def _apply_manual_image_redactions(
    draw: "ImageDraw.ImageDraw", mode: str, size: tuple[int, int], manual_zones: list[dict]
) -> int:
    """Applies redaction on zones manually drawn by
    the user (false negatives fixed by hand) — same pixel
    coordinates as the preview (no zoom applied for image, unlike
    PDF), same MAX_MANUAL_ZONES anti-abuse guardrail as for PDF."""
    count = 0
    fill = _black_fill_for_mode(mode)
    width, height = size
    for zone in manual_zones:  # checked by _checked_manual_zones (EXT-89)
        rect = zone["rect"]
        x0, x1 = sorted((rect[0], rect[2]))
        y0, y1 = sorted((rect[1], rect[3]))
        x0, y0 = max(0.0, x0), max(0.0, y0)
        x1, y1 = min(float(width), x1), min(float(height), y1)
        if x1 - x0 <= 0 or y1 - y0 <= 0:
            raise _RedactionIncomplete
        draw.rectangle([x0, y0, x1, y1], fill=fill)
        count += 1
    return count


def _strip_image_metadata_and_encode(img: "Image.Image", output_format: str) -> bytes:
    """
    ENTIRELY strips metadata before saving: full EXIF (including
    GPS coordinates and embedded EXIF thumbnail), PNG text chunks
    (tEXt/zTXt/iTXt), and ICC profile.

    Deliberately radical approach rather than field-by-field removal
    (EXIF, then GPS, then thumbnail, then tEXt, then ICC...): rebuilding
    a brand-new image from the raw pixel bytes alone
    (Image.frombytes) produces an object whose `.info` dictionary is empty
    by construction — no risk of forgetting an existing metadata
    field, or one introduced by a future Pillow version, including the
    embedded EXIF thumbnail (carried in the `exif` bytes of `.info`,
    never copied here). `.save()` adds neither exif, nor
    icc_profile, nor pnginfo/comment by default unless explicitly passed.
    """
    clean = Image.frombytes(img.mode, img.size, img.tobytes())
    buffer = io.BytesIO()
    save_kwargs: dict = {}
    if output_format == "JPEG":
        if clean.mode not in ("RGB", "L"):
            clean = clean.convert("RGB")
        save_kwargs["quality"] = 95
    clean.save(buffer, format=output_format, **save_kwargs)
    return buffer.getvalue()


def _finalize_image_job(job: dict, job_id: str, excluded_set: set, manual_zones_data: list) -> tuple[dict, Path, int]:
    """Image finalization logic: reopens from the raw bytes
    stored in the job (never the Pillow object from the detection phase),
    actual redaction via solid rectangles in the pixels, then a full
    metadata strip before writing the output file."""
    try:
        img = Image.open(io.BytesIO(job["raw_image"]))
        img.load()
    except Exception as exc:
        log.warning("Échec de la finalisation image (job %s) : %s", job_id, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["image_finalize_corrupt"],
        ) from exc

    img = _normalize_image_mode_for_editing(img)

    try:
        draw = ImageDraw.Draw(img)
        summary = _apply_selected_image_redactions(
            draw, img.mode, _shown_zone_rects(job["detections"], job.get("clusters", {})), excluded_set
        )
        manual_count = _apply_manual_image_redactions(draw, img.mode, img.size, manual_zones_data)
        if manual_count != len(manual_zones_data):
            raise _RedactionIncomplete
        if manual_count:
            summary["MANUEL"] = summary.get("MANUEL", 0) + manual_count

        output_format = job["image_format"]
        out_bytes = _strip_image_metadata_and_encode(img, output_format)

        theme = job["theme"]
        theme_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", theme) if theme else "document"
        extension = ".png" if output_format == "PNG" else ".jpg"
        output_path = WORKDIR / f"{job_id}-{theme_slug}-anonymise{extension}"
        output_path.write_bytes(out_bytes)
    except HTTPException:
        raise
    except Exception as exc:
        log.warning("Échec de la finalisation image (job %s) : %s", job_id, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["image_finalize_corrupt"],
        ) from exc

    return summary, output_path, manual_count


def _finalize_docx_job(
    job: dict,
    job_id: str,
    excluded_set: set,
    redacted_image_ids: set,
    *,
    kept_objects: set[int] | None = None,
    term_intervals: tuple[dict, int] | None = None,
) -> tuple[dict, Path, int]:
    non_excluded = [d for d in job["detections"] if d["id"] not in excluded_set]
    merged_by_block, summary = _apply_text_redactions(non_excluded, term_intervals)
    term_count = summary.get("MANUEL", 0)

    try:
        document = WordDocument(io.BytesIO(job["raw_docx"]))
        blocks, note_parts = _iter_docx_paragraphs(document)
        for block_id, intervals in merged_by_block.items():
            if not 0 <= block_id < len(blocks):
                raise _RedactionIncomplete  # D-092: a zone that cannot be applied blocks, never skipped
            _, paragraph, _ = blocks[block_id]
            _apply_docx_paragraph_redactions(paragraph, intervals)

        # Structural zones removed entirely rather than redacted
        # (see _wipe_comments/_wipe_core_properties): only at
        # finalization, since they are neither analyzed nor presented on
        # the review screen.
        _wipe_comments(document)
        _wipe_core_properties(document)
        _wipe_docx_thumbnail(document)

        # The objects after the images: a picture inside a kept object can be masked too.
        image_count = _apply_docx_image_redactions(document, redacted_image_ids)
        if image_count != len(redacted_image_ids):
            raise _RedactionIncomplete
        docx_objects.apply_choices(document, note_parts, kept_objects or set())
        _save_note_parts(note_parts)
        if image_count:
            summary["IMAGE"] = summary.get("IMAGE", 0) + image_count
        hidden_content.strip_docx(document)

        theme = job["theme"]
        theme_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", theme) if theme else "document"
        output_path = WORKDIR / f"{job_id}-{theme_slug}-anonymise.docx"
        document.save(output_path)
    except (HTTPException, _RedactionIncomplete):
        raise
    except Exception as exc:
        log.warning("Échec de la finalisation DOCX (job %s) : %s", job_id, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["docx_finalize_corrupt"],
        ) from exc
    return summary, output_path, image_count + term_count


def _finalize_csv_job(
    job: dict, job_id: str, excluded_set: set, term_intervals: tuple[dict, int] | None = None
) -> tuple[dict, Path, int]:
    non_excluded = [d for d in job["detections"] if d["id"] not in excluded_set]
    merged_by_block, summary = _apply_text_redactions(non_excluded, term_intervals)

    try:
        rows = _parse_csv_rows(job["csv_text"], job["csv_delimiter"])
        for block_id, intervals in merged_by_block.items():
            row_idx, col_idx = (int(part) for part in block_id.split(":"))
            if not (row_idx < len(rows) and col_idx < len(rows[row_idx])):
                raise _RedactionIncomplete  # D-092: a zone that cannot be applied blocks, never skipped
            cell = rows[row_idx][col_idx]
            for start, end in sorted(intervals, reverse=True):
                cell = cell[:start] + REDACTION_MARKER + cell[end:]
            rows[row_idx][col_idx] = cell

        theme = job["theme"]
        theme_slug = re.sub(r"[^a-zA-Z0-9_-]", "_", theme) if theme else "document"
        output_path = WORKDIR / f"{job_id}-{theme_slug}-anonymise.csv"
        # utf-8-sig (BOM): French Excel correctly displays accented
        # characters without the user having to manually pick the encoding on import.
        with open(output_path, "w", newline="", encoding="utf-8-sig") as f:
            writer = csv.writer(f, delimiter=job["csv_delimiter"])
            for row in rows:
                writer.writerow([_neutralize_csv_formula(cell) for cell in row])
    except (HTTPException, _RedactionIncomplete):
        raise
    except Exception as exc:
        log.warning("Échec de la finalisation CSV (job %s) : %s", job_id, exc)
        raise HTTPException(
            status_code=400,
            detail=STRINGS["csv_finalize_corrupt"],
        ) from exc
    return summary, output_path, summary.get("MANUEL", 0)


@app.post("/api/finalize")
async def finalize_document(
    request: Request,
    job_id: str = Form(...),
    excluded_ids: str = Form(default=""),
    manual_zones: str = Form(default="[]"),
    redacted_image_ids: str = Form(default=""),
    response_format: str = Form(default="json", alias="format"),
    image_checked: str = Form(default=""),
    kept_object_ids: Annotated[str, Form()] = "",
    confirmed_object_ids: Annotated[str, Form()] = "",
    *,
    manual_term_ids: Annotated[str, Form()] = "",
    excluded_term_occurrence_ids: Annotated[str, Form()] = "",
):
    """
    Phase 2 of the review flow, common to all three formats: applies
    redaction only to the detections the user has not
    excluded (plus manual zones for PDF and whole images
    selected for DOCX — see _apply_manual_redactions /
    _apply_docx_image_redactions, not offered for CSV, a pure text format
    with no image container), produces the final file in its
    original format.

    Runs on a generation thread, its PyMuPDF and python-docx work in a child
    process (EXT-93, _generate_isolated): the document thread stays free.
    """
    _require_same_origin(request)
    return await _run_generation_work(
        functools.partial(
            _finalize_document_sync,
            manual_term_ids=manual_term_ids,
            excluded_term_occurrence_ids=excluded_term_occurrence_ids,
        ),
        request,
        job_id,
        excluded_ids,
        manual_zones,
        redacted_image_ids,
        response_format,
        None,
        image_checked == "1",  # channel (web: none), D-073 confirmation
        kept_object_ids,
        confirmed_object_ids,
    )


def _pdf_audit_fields(job: dict) -> dict:
    """Audit fields of a PDF job, each only when there is something to count,
    so that an ordinary job's audit line keeps its previous fields: EXT-35,
    the counts per entity type of detections not (fully) located; EXT-74
    (D-069), the numbers of pages read by the OCR and of text pages whose
    images are not analyzed. Metadata only."""
    fields: dict = {}
    localization_issues = job.get("localization_issues") or {}
    if any(localization_issues.values()):
        fields["pdf_localization_issues"] = localization_issues
    if job.get("image_pages"):
        fields["ocr_pages"] = len(job["image_pages"])
    if job.get("image_on_text_pages"):
        fields["unanalyzed_image_pages"] = len(job["image_on_text_pages"])
    return fields


def _finalize_document_sync(
    request: Request,
    job_id: str,
    excluded_ids: str,
    manual_zones: str,
    redacted_image_ids: str,
    response_format: str,
    channel: str | None = None,
    image_checked: bool = False,
    kept_object_ids: str = "",
    confirmed_object_ids: str = "",
    *,
    manual_term_ids: str = "",
    excluded_term_occurrence_ids: str = "",
):
    """Body of finalize_document, on the document thread. `channel` is set
    only by the extension's document API (documents_api.py, D-068), never by
    a form field: it goes into the audit event, and the function then hands
    back the output file instead of a response (the API moves it out of the
    web download's reach and deletes it at the first download)."""
    # Ownership checked BEFORE removing the job from the queue (see
    # _get_pending_job_for): a third party can neither finalize nor destroy
    # another user's job under review.
    # D-073: an image without readable text is generated only once the
    # reviewer has confirmed it, checked BEFORE the job leaves the queue: a
    # missing tick costs a click, not the job.
    if _get_pending_job_for(job_id, request).get("unreadable_image") and not image_checked:
        raise HTTPException(status_code=400, detail=STRINGS["image_check_required"])
    pending = _get_pending_job_for(job_id, request)
    term_intervals, kept_objects = _checked_terms_and_objects(
        pending, manual_term_ids, excluded_term_occurrence_ids, kept_object_ids, confirmed_object_ids
    )
    excluded_cluster_ids = {i for i in excluded_ids.split(",") if i}
    redacted_image_id_set = {i for i in redacted_image_ids.split(",") if i}
    # These form fields do not go through the MAX_UPLOAD_MB check
    # (which only applies to the original file) — we explicitly cap
    # their size to prevent a buggy or malicious client from causing
    # disproportionate CPU/memory consumption during parsing/application.
    # EXT-89: every check, and every refusal, BEFORE the job leaves the queue.
    if len(excluded_cluster_ids) > MAX_EXCLUDED_IDS:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["too_many_excluded_zones"].format(count=len(excluded_cluster_ids), max_ids=MAX_EXCLUDED_IDS),
        )
    if len(redacted_image_id_set) > MAX_DOCX_IMAGES:
        raise HTTPException(
            status_code=400,
            detail=STRINGS["too_many_selected_images"].format(
                count=len(redacted_image_id_set), max_images=MAX_DOCX_IMAGES
            ),
        )
    manual_zones_data = _checked_manual_zones(pending, manual_zones)
    offered_images = {image["id"] for image in pending.get("review", {}).get("images", [])}
    if not redacted_image_id_set <= offered_images:
        raise HTTPException(status_code=400, detail=STRINGS["selected_image_unknown"])

    job = _get_pending_job_for(job_id, request, pop=True)
    objects = job.get("review", {}).get("objects", [])
    removed_objects = [item for item in objects if item["index"] not in kept_objects]

    # excluded_ids received from the browser are CLUSTER ids (a
    # visible zone can group several overlapping detections) — they must be
    # expanded to all underlying detection ids before applying
    # redaction, otherwise an invisible detection left "hidden behind"
    # another one at the same spot would keep being redacted despite the click.
    # An unknown id excludes nothing: more is redacted, never less.
    excluded_set = set()
    for cluster_id in excluded_cluster_ids:
        excluded_set.update(job["clusters"].get(cluster_id, []))

    kind = job.get("kind", "pdf")
    theme = job["theme"]
    try:
        summary, output_path, manual_count = _generate_isolated(
            job, job_id, kind, excluded_set, manual_zones_data, redacted_image_id_set, kept_objects, term_intervals
        )
    except _RedactionIncomplete as exc:
        # A checked request that could still not be applied: nothing leaves (EXT-89). The job goes back
        # to the queue (D-092): the reviewer keeps the review, can retry or cancel, and the expiry
        # still purges it (D-015). Nothing was written: every _RedactionIncomplete is raised before the save.
        _requeue_incomplete(job_id, job)
        raise HTTPException(status_code=500, detail=STRINGS["redaction_incomplete"]) from exc
    except BaseException:
        # EXT-93: any other failure of the generation (refusal, deadline, crash) gives the review back too.
        _requeue_failed(job_id, job)
        raise

    # D-073: counted per zone shown (the per-kind summaries count detections,
    # and a word read twice by the OCR was counted twice); manual zones and
    # whole DOCX images keep their own counts.
    summary = {
        **_zone_summary(job, excluded_cluster_ids),
        **{key: count for key, count in summary.items() if key in ("MANUEL", "IMAGE")},
    }
    total = sum(summary.values())
    excluded_count = len(excluded_cluster_ids)

    metrics.DOCUMENTS_PROCESSED.labels(format=kind).inc()
    for entity_type, count in summary.items():
        metrics.ENTITIES_REDACTED.labels(entity_type=entity_type).inc(count)

    log.info(
        "Job %s finalisé (%s): %d entité(s) caviardée(s), %d zone(s) exclue(s), %d zone(s) manuelle(s)",
        job_id,
        kind,
        total,
        excluded_count,
        manual_count,
    )

    extra_audit = _pdf_audit_fields(job)
    _record_audit_event(
        job_id=job_id,
        format=kind,
        user=job["user_sub"],
        theme=theme or "aucun",
        file_size_mb=round(job["size_mb"], 2),
        filename_hash=job["filename_hash"],
        entities_found=summary,
        total_redactions=total,
        manually_excluded=excluded_count,
        manually_added=manual_count,
        **extra_audit,
        **({"image_check_confirmed": True} if job.get("unreadable_image") else {}),
        **(
            {
                "objects_removed": len(removed_objects),
                "objects_kept": [
                    {"object": item["kind"], "detections": bool(item["zones"])}
                    for item in objects
                    if item["index"] in kept_objects
                ],
            }
            if objects
            else {}
        ),
        **(
            {
                "manual_terms": len({i for i in manual_term_ids.split(",") if i}),
                "manual_term_occurrences": term_intervals[1],
            }
            if term_intervals[1]
            else {}
        ),
        **({"channel": channel} if channel else {}),
    )
    if job.get("unreadable_image") and _SECURITY_EVENTS_JOURNAL is not None:
        # Lot 4 (D-045 point 36): the confirmation is also a security event, written by the server itself
        # (the document audit keeps its own field); the job's id links the two journals.
        events_api.write_event(
            _SECURITY_EVENTS_JOURNAL,
            event="image_confirmation",
            user=job["user_sub"],
            site=None,
            mode=None,
            client=None,
            request_id=job_id,
            channel=channel or "web",
        )
    if _SECURITY_EVENTS_JOURNAL is not None:
        for item in objects:
            if item["index"] in kept_objects:  # D-084: one event per object kept, never its text
                events_api.write_event(
                    _SECURITY_EVENTS_JOURNAL,
                    event="object_kept",
                    user=job["user_sub"],
                    site=None,
                    mode=None,
                    client=None,
                    request_id=job_id,
                    channel=channel or "web",
                    object=item["kind"],
                    detections=bool(item["zones"]),
                )

    if channel is not None:
        return {
            "output_path": output_path,
            "kind": kind,
            "theme": theme,
            "summary": summary,
            "total": total,
            "excluded": excluded_count,
            "manual": manual_count,
            "removed_objects": [{key: item[key] for key in ("kind", "location", "page")} for item in removed_objects],
        }

    _remember_result_owner(job_id, job["user_sub"])
    _schedule_cleanup(output_path)

    download_url = f"/api/download/{job_id}"

    if response_format == "html":
        rows = (
            "".join(
                f"<tr><td>{entity_type}</td><td style='text-align:right'>{count}</td></tr>"
                for entity_type, count in sorted(summary.items())
            )
            or f"<tr><td colspan='2'>{STRINGS['no_entity_redacted']}</td></tr>"
        )

        ttl_minutes = FILE_TTL_SECONDS // 60
        excluded_note = (
            f"<p style='color:#555;'>{STRINGS['excluded_zones_note'].format(count=excluded_count)}</p>"
            if excluded_count
            else ""
        )
        if removed_objects:
            names = "; ".join(_docx_object_name(item) for item in removed_objects)
            excluded_note += (
                f"<p role='alert'>{html.escape(STRINGS['docx_objects_removed_note'].format(objects=names))}</p>"
            )

        # Inline preview only works for PDF (native browser
        # rendering via iframe) and image (plain <img> tag) — a
        # .docx/.csv does not display correctly inline, so only
        # download is offered for these two formats.
        if kind == "pdf":
            preview_html = (
                f"<h2>{STRINGS['preview_visual_check_heading']}</h2>"
                f'<iframe src="{download_url}" style="width:100%; height:900px; border:1px solid #ccc;"></iframe>'
            )
        elif kind == "image":
            preview_html = (
                f"<h2>{STRINGS['preview_visual_check_heading']}</h2>"
                f'<img src="{download_url}" style="max-width:100%; border:1px solid #ccc;">'
            )
        else:
            preview_html = ""

        return HTMLResponse(f"""
        <!doctype html>
        <html lang="{UI_LANG}">
        <head><meta charset="utf-8"><title>{STRINGS["result_page_title"]}</title></head>
        <body style="font-family: sans-serif; max-width: 900px; margin: 40px auto;">
          <p><a href="/">&larr; {STRINGS["anonymize_another_doc_link"]}</a></p>
          <h1>{STRINGS["anonymized_document_heading"]}</h1>

          <p>
            {STRINGS["total_redacted_elements_text"].format(count=total)}
            <a href="{download_url}" download style="
                display:inline-block; margin-left:1em; padding:8px 16px;
                background:#0d6efd; color:white; text-decoration:none;
                border-radius:4px;">
              {STRINGS["download_anonymized_button"]}
            </a>
          </p>
          {excluded_note}

          <table style="border-collapse: collapse; margin-bottom: 24px;">
            <thead>
              <tr>
                <th style="text-align:left; border-bottom:1px solid #ccc; padding:4px 12px 4px 0;">{STRINGS["table_header_data_type"]}</th>
                <th style="text-align:right; border-bottom:1px solid #ccc; padding:4px 0 4px 12px;">{STRINGS["table_header_occurrences"]}</th>
              </tr>
            </thead>
            <tbody>{rows}</tbody>
          </table>

          <p style="color:#555; font-size:0.9em;">
            {STRINGS["file_auto_deleted_note"].format(minutes=ttl_minutes)}
          </p>
          {preview_html}
        </body>
        </html>
        """)

    return JSONResponse(
        {
            "job_id": job_id,
            "format": kind,
            "entities_found": summary,
            "total_redactions": total,
            "manually_excluded": excluded_count,
            "manually_added": manual_count,
            "download_url": download_url,
        }
    )


_DOWNLOAD_MEDIA_TYPES = {
    ".pdf": "application/pdf",
    ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    ".csv": "text/csv",
    ".png": "image/png",
    ".jpg": "image/jpeg",
}

_INLINE_EXTENSIONS = {".pdf", ".png", ".jpg"}


_JOB_ID_PATTERN = re.compile(r"[0-9a-f]{32}")  # uuid4().hex, see detect and download
CANCEL_ACTION_HEADER = "x-obfusk8-action"


@app.post("/api/cancel/{job_id}")
async def cancel_document(job_id: str, request: Request) -> JSONResponse:
    """Cancels one of the caller's own documents pending review and frees
    their quota place at once (EXT-51, D-048).

    Only the review page can trigger it: same-origin request (D-048 point 3)
    carrying the X-Obfusk8-Action header, which a cross-site form cannot set.
    A malformed, unknown, expired or someone else's job_id gets the same
    generic 404 — nothing tells whether a job exists. A pending job has no
    file on disk (raw document in memory only, see PENDING_JOBS): dropping
    it from the queue is the purge. Not run on the document thread: nothing
    here touches PyMuPDF, and a cancellation must not wait behind a long
    detection."""
    if not ENABLE_JOB_CANCEL:
        # Exactly what Starlette answers for a route that does not exist.
        raise StarletteHTTPException(status_code=404)
    _require_same_origin(request)
    if request.headers.get(CANCEL_ACTION_HEADER) != "cancel":
        raise HTTPException(status_code=403, detail=STRINGS["cross_origin_refused"])
    _document_user(request)
    if not _JOB_ID_PATTERN.fullmatch(job_id):
        raise HTTPException(status_code=404, detail=STRINGS["job_not_found_expired"])
    # Passe finale, lot 2: during the analysis, its child process is killed.
    user_sub = _document_user(request)
    if _cancel_analysis(job_id, user_sub):
        _record_audit_event(event="cancellation", job_id=job_id, format="inconnu", user=user_sub, theme="aucun")
        log.info("Job %s : analyse annulée par son propriétaire", job_id)
        return JSONResponse({"status": "cancelled"})
    job = _get_pending_job_for(job_id, request, pop=True)
    _record_audit_event(
        event="cancellation",
        job_id=job_id,
        format=job["kind"],
        user=job["user_sub"],
        theme=job["theme"] or "aucun",
        file_size_mb=round(job["size_mb"], 2),
        filename_hash=job["filename_hash"],
    )
    log.info("Job %s annulé par son propriétaire", job_id)
    return JSONResponse({"status": "cancelled"})


def manual_term_from_body(body: bytes) -> str | None:
    """The term of a body {"term": "..."} (D-092), or None when the body is
    anything else. Shared with the extension's route (documents_api.py)."""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict) or set(data) != {"term"} or not isinstance(data["term"], str):
        return None
    return data["term"]


def manual_term_for(job_id: str, request: Request, term: str) -> dict:
    """The search of one term in one of the caller's own jobs (owner checked
    by _get_pending_job_for), common to the review page and the extension."""
    return _search_manual_term(job_id, _get_pending_job_for(job_id, request), term)


@app.post("/api/terms/{job_id}")
async def search_manual_term(job_id: str, request: Request) -> JSONResponse:
    """D-092: the occurrences of a term the reviewer selected on a DOCX or CSV
    review page. The term travels in the JSON body, never in the URL (access
    logs). Same-origin request with a JSON body, which a cross-site form
    cannot send. Not run on the document thread: no PyMuPDF here, and a
    search must not wait behind another user's detection; its first call
    normalizes the document's text (manual_terms.TermIndex), bounded by the
    document limits."""
    if not ENABLE_MANUAL_TERMS:
        raise StarletteHTTPException(status_code=404)
    _require_same_origin(request)
    _document_user(request)
    if not _JOB_ID_PATTERN.fullmatch(job_id):
        raise HTTPException(status_code=404, detail=STRINGS["job_not_found_expired"])
    if request.headers.get("content-type", "").split(";")[0].strip() != "application/json":
        raise HTTPException(status_code=400, detail=STRINGS["manual_term_invalid"])
    term = manual_term_from_body(await request.body())
    if term is None:
        raise HTTPException(status_code=400, detail=STRINGS["manual_term_invalid"])
    return JSONResponse(await run_in_threadpool(manual_term_for, job_id, request, term))


# EXT-76 (D-069 point 3): owner of each result finalized by the web flow,
# with its finalization time. Audit decision 1.18 left /api/download without
# an owner check ("the file is already redacted"): anyone who knew a job id
# (Traefik's access logs, the browser's history) downloaded another user's
# document, with what its reviewer chose to leave readable. In memory only,
# like PENDING_JOBS: after a restart the leftover files have no known owner
# and are refused until the sweeper purges them (fail closed). An entry never
# outlives FILE_TTL_SECONDS, the life of the file itself.
_RESULT_OWNERS: dict[str, tuple[str, float]] = {}
_RESULT_OWNERS_LOCK = threading.Lock()


def _prune_result_owners(now: float) -> None:
    """Drops the entries older than FILE_TTL_SECONDS (lock held)."""
    for job_id in [j for j, (_, at) in _RESULT_OWNERS.items() if now - at > FILE_TTL_SECONDS]:
        del _RESULT_OWNERS[job_id]


def _remember_result_owner(job_id: str, user_sub: str) -> None:
    with _RESULT_OWNERS_LOCK:
        now = time.time()
        _prune_result_owners(now)
        _RESULT_OWNERS[job_id] = (user_sub, now)


def _result_owner(job_id: str) -> str | None:
    with _RESULT_OWNERS_LOCK:
        _prune_result_owners(time.time())
        entry = _RESULT_OWNERS.get(job_id)
    return entry[0] if entry else None


@app.get("/api/download/{job_id}")
def download(job_id: str, request: Request):
    # job_id is a uuid4().hex (hexadecimal characters only), so
    # safe to use in a glob pattern without risk of path injection.
    if not re.fullmatch(r"[0-9a-f]{32}", job_id):
        raise HTTPException(status_code=400, detail=STRINGS["invalid_job_id"])

    # EXT-76: only the user who finalized the document gets it; anyone else
    # gets the answer of an unknown id, before the file is even looked for
    # (no difference in answer or timing reveals that it exists).
    if _result_owner(job_id) != _document_user(request):
        raise HTTPException(status_code=404, detail=STRINGS["file_not_found_purged"])

    matches = list(WORKDIR.glob(f"{job_id}-*-anonymise.*"))
    if not matches:
        raise HTTPException(status_code=404, detail=STRINGS["file_not_found_purged"])
    path = matches[0]

    extension = path.suffix.lower()
    media_type = _DOWNLOAD_MEDIA_TYPES.get(extension)
    if media_type is None:  # pragma: no cover - defensive, extension is always known in practice
        raise HTTPException(status_code=500, detail=STRINGS["output_format_unrecognized"])

    # Rebuilds an explicit download name (document type +
    # short reference) without ever exposing the original file name.
    theme_slug = path.name[len(job_id) + 1 : -len(f"-anonymise{extension}")]
    public_filename = f"caviarde_{theme_slug}_{job_id[:8]}{extension}"

    is_inline = extension in _INLINE_EXTENSIONS
    return FileResponse(
        path,
        media_type=media_type,
        filename=public_filename,
        content_disposition_type="inline" if is_inline else "attachment",
        headers=_INLINE_PREVIEW_HEADERS if is_inline else None,
    )


# Administrator groups allowed to read the audit log (decision of 2026-12-22,
# D-086, app/audit_access.py). Empty (the default) = GET /api/audit closed to
# everyone. An invalid value fails startup.
AUDIT_ADMIN_GROUPS = audit_access.admin_groups_from_env(os.environ)


@app.get("/api/audit")
def read_audit_log(request: Request):
    """
    Audit log consultation (the last n entries, 50 by default).
    Never contains document content or a cleartext file name —
    only who, when, which theme, how many elements redacted.

    Reserved to the members of AUDIT_ADMIN_GROUPS (D-086): every signed-in
    agent used to read the metadata of everyone's documents. Any other
    caller gets a 403 and sees nothing. The route has its own Traefik router
    without oauth2-errors (docker-compose.yml, app-audit): behind it, this 403
    would have been turned into a sign-out (EXT-57).
    """
    _document_user(request)  # 403 without identity (EXT-47), before the groups
    if not audit_access.is_audit_admin(request.headers.get(audit_access.GROUPS_HEADER, ""), AUDIT_ADMIN_GROUPS):
        # Neither the identity nor the groups: the refusal itself is enough to
        # notice an agent trying (correlation by Traefik's access log).
        log.warning("Audit log consultation refused: caller outside AUDIT_ADMIN_GROUPS")
        raise HTTPException(status_code=403, detail=STRINGS["audit_forbidden"])
    # Read here, not declared as a parameter: FastAPI < 0.163.2 handles declared query parameters in quadratic
    # time (CVE-2026-155328, D-085). Measured: 1 s of the single worker for a 60 KB URL.
    try:
        n = int(request.query_params.get("n", "50"))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=STRINGS["documents_api_invalid_request"]) from exc
    n = max(1, min(n, 500))  # avoids negative values (inconsistent slice) and excessive requests

    log_path = AUDIT_DIR / "audit.log"
    if not log_path.exists():
        return JSONResponse({"entries": []})

    try:
        with open(log_path, encoding="utf-8") as f:
            lines = f.readlines()[-n:]
    except OSError as exc:
        log.error("Lecture du journal d'audit impossible : %s", exc)
        raise HTTPException(status_code=500, detail=STRINGS["audit_log_unavailable"]) from exc

    entries = []
    for line in lines:
        try:
            entries.append(json.loads(line))
        except json.JSONDecodeError:
            continue

    return JSONResponse({"entries": entries})


# ---------------------------------------------------------------------------
# Text API for the browser extension (phase 1, text_api.py)
# ---------------------------------------------------------------------------
# Disabled by default (ENABLE_EXTENSION_API=false): the router is then never
# built — the /api/v1/ routes do not exist (FastAPI's usual 404), no audit
# file is created, and the document flow is strictly unchanged. An invalid
# value of one of its variables fails startup (TextApiConfigError), same
# fail-fast choice as the antivirus configuration.
TEXT_API_SETTINGS = text_api.TextApiSettings.from_env()


def _text_api_deps() -> text_api.TextApiDeps:
    """The text API's dependencies (also used by benchmarks/quality/ext46_bench.py,
    so that the benchmark measures exactly this wiring). Name hints on (EXT-46)."""
    return text_api.TextApiDeps(
        detect_blocks=lambda blocks, theme, timeout: _detect_text_blocks(
            blocks, theme=theme, timeout=timeout, name_hints_on=True
        ),
        themes=THEMES,
        theme_labels=THEME_LABELS,
        common_recognizers=COMMON_RECOGNIZERS,
        strings=STRINGS,
        send_alert=_send_alert,
        request_user=_request_user,
        audit_dir=AUDIT_DIR,
        extension_dir=THEMES_DIR / "extension",
        analyzer_url=ANALYZER_URL,
        analyzer_language=LANGUAGE,
        default_score_threshold=DEFAULT_SCORE_THRESHOLD,
        detection_versions=detection_versions(),
    )


def _build_text_api_router(settings: text_api.TextApiSettings) -> APIRouter:
    return text_api.create_router(settings, _text_api_deps())


if TEXT_API_SETTINGS.enabled:
    app.include_router(_build_text_api_router(TEXT_API_SETTINGS))


# ---------------------------------------------------------------------------
# Document API of the browser extension (/api/v1/documents, D-068).
# ---------------------------------------------------------------------------
# Disabled by default (ENABLE_DOCUMENTS_API=false): the router is never built
# and the document flow is strictly unchanged. The router borrows the web
# flow's own functions (same engine, rules, quotas, audit): see
# documents_api.py for what differs (token, Origin, owner of the result).
DOCUMENTS_API_SETTINGS = documents_api.DocumentsApiSettings.from_env()


def _documents_api_deps() -> documents_api.DocumentsApiDeps:
    return documents_api.DocumentsApiDeps(
        run_document_work=_run_document_work,
        run_preview_work=_run_preview_work,
        run_generation_work=_run_generation_work,
        start_analysis=lambda request, raw, filename, theme, job_id: _start_analysis(
            request, raw, filename, theme, job_id, render=False
        ),
        analysis_of=_analysis_of,
        take_failed_analysis=_take_failed_analysis,
        cancel_analysis=_cancel_analysis,
        pending_job=lambda job_id, request, pop: _get_pending_job_for(job_id, request, pop=pop),
        preview=_preview_image_sync,
        render_page=_render_page_isolated,
        finalize=lambda request, job_id, excluded, zones, images, image_checked, kept, confirmed, terms, unchecked: (
            _finalize_document_sync(
                request,
                job_id,
                excluded,
                zones,
                images,
                "json",
                channel="extension",
                image_checked=image_checked,
                kept_object_ids=kept,
                confirmed_object_ids=confirmed,
                manual_term_ids=terms,
                excluded_term_occurrence_ids=unchecked,
            )
        ),
        search_term=manual_term_for if ENABLE_MANUAL_TERMS else None,
        docx_image_parts=lambda raw: _collect_docx_image_parts(WordDocument(io.BytesIO(raw)))[:MAX_DOCX_IMAGES],
        document_user=_document_user,
        record_audit=_record_audit_event,
        schedule_cleanup=lambda path, delay: _schedule_cleanup(path, delay),
        strings=STRINGS,
        themes=THEMES,
        allowed_origins=TEXT_API_SETTINGS.allowed_origins,
        allowed_azp=TEXT_API_SETTINGS.allowed_azp,
        results_dir=WORKDIR / EXTENSION_RESULTS_DIRNAME,
        file_ttl_seconds=FILE_TTL_SECONDS,
        review_ttl_seconds=JOB_REVIEW_TTL_SECONDS,
        max_manual_zones=MAX_MANUAL_ZONES,
        max_excluded_ids=MAX_EXCLUDED_IDS,
        max_docx_images=MAX_DOCX_IMAGES,
        max_docx_image_preview_bytes=MAX_DOCX_IMAGE_PREVIEW_BYTES,
    )


if DOCUMENTS_API_SETTINGS.enabled:
    app.include_router(documents_api.create_router(_documents_api_deps()))


# ---------------------------------------------------------------------------
# Security events of the browser extension (/api/v1/events, D-045 point 36,
# passe finale lot 4): disabled by default; a dedicated journal, rotated every
# night, SECURITY_EVENTS_RETENTION_DAYS files kept (default to be set by the DPO).
# ---------------------------------------------------------------------------
EVENTS_SETTINGS = events_api.EventsSettings.from_env()
_SECURITY_EVENTS_JOURNAL = (
    events_api.make_journal(AUDIT_DIR, EVENTS_SETTINGS.retention_days) if EVENTS_SETTINGS.enabled else None
)
if _SECURITY_EVENTS_JOURNAL is not None:
    app.include_router(
        events_api.create_router(
            events_api.EventsDeps(
                journal=_SECURITY_EVENTS_JOURNAL,
                allowed_origins=TEXT_API_SETTINGS.allowed_origins,
                allowed_azp=TEXT_API_SETTINGS.allowed_azp,
                request_user=_request_user,
                strings=STRINGS,
            )
        )
    )

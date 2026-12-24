# Python base, digest-pinned (EXT-01), defined in ONE place for app and the
# analyzer: the x-python-base anchor of docker-compose.build.yml (Python
# phase, D-043 point 5, D-052), Python 3.14 since 2026-10-07, 3.14.11 since
# 2026-12-18 (D-065) (3.15 is a release candidate and excluded by Presidio and
# the spaCy stack, <3.15). This
# supersedes the choice of 3.12 in D-040 point 2; the seccomp profile was
# revalidated on 3.14 (seccomp/README.md). No default: building without
# --build-arg PYTHON_BASE fails rather than picking an unpinned image.
ARG PYTHON_BASE
FROM ${PYTHON_BASE}

WORKDIR /app

# No libgl1 (removed in phase 2 bis, D-040): the PyMuPDF wheel does not link
# it, and no process of the running app mapped it (/proc/<pid>/maps); it only
# pulled mesa, LLVM (which links the system libxml2, EXT-33) and the X11
# libraries into the image.
#
# tesseract-ocr + tesseract-ocr-fra: OCR engine for image support
# (PNG/JPEG) and its French language data — essential, this
# project handles French; without this data package, OCR would default
# to English and produce degraded text on accented characters,
# hence degraded PII detection.
#
# WARNING - documented residual risk (same spirit as the note on
# python-icap "Alpha" in antivirus.py): the version packaged by Debian
# trixie at time of writing (5.5.0-1+b1) has several known CVEs
# still open upstream at time of writing (CVE-2026-73066,
# CVE-2026-73067 - fixed in 5.5.3 but not yet republished by Debian -
# and CVE-2026-88047 to CVE-2026-88054, with no upstream fix available at this
# time). All require a forged .traineddata (language model)
# file to be exploited; the application ONLY loads the
# language data packages installed here via apt (fra/eng), never a file
# supplied by the user — the uploaded PNG/JPEG image is never
# interpreted as a .traineddata. The exploitation vector documented by
# these CVEs therefore does not apply to this project's upload flow. To be reassessed
# if Debian publishes a fix, or if a user/external source of .traineddata
# were ever introduced.
#
# `apt-get upgrade` applies the Debian security updates available at build
# time (EXT-33: the image had a fixable libpcre2 not applied).
RUN apt-get update && apt-get upgrade -y --no-install-recommends \
    && apt-get install -y --no-install-recommends \
    tesseract-ocr \
    tesseract-ocr-fra \
    && rm -rf /var/lib/apt/lists/*

# pip upgraded first from a hash-pinned file (EXT-24), then removed once the
# dependencies are installed: never used at runtime, and even the latest pip
# vendors copies flagged by trivy (urllib3, msgpack, setuptools).
# requirements.lock: the full transitive set of requirements.txt, hash-pinned
# (EXT-01); `--no-deps` so that nothing outside the lock gets installed.
# Production dependencies only: pytest and the test suite are not in the
# image (EXT-09), the tests are mounted at run time (docs/DECISIONS.md D-016).
COPY requirements-build.txt requirements.lock /tmp/
RUN pip install --no-cache-dir --require-hashes --no-deps -r /tmp/requirements-build.txt \
    && pip install --no-cache-dir --require-hashes --no-deps -r /tmp/requirements.lock \
    && pip check \
    && rm /tmp/requirements-build.txt /tmp/requirements.lock \
    && python -m pip uninstall -y pip

COPY main.py .
COPY antivirus.py .
COPY metrics.py .
COPY supervision.py .
COPY branding.py .
# Text API for the browser extension (phase 1), only active when
# ENABLE_EXTENSION_API=true — see docs/api-extension.en.md.
COPY text_api.py text_api_models.py ./
# Document API of the browser extension (D-068).
COPY documents_api.py ./
# PDF pages read as images and cost of a PDF (EXT-74, EXT-75, D-069).
COPY pdf_pages.py ./
# Reading of a photographed page: orientation, deskew, refusal of an unreadable page (D-071).
COPY page_reading.py ./
# A document's processing in a child process stopped at its hard deadline (EXT-75, passe finale lot 2).
COPY document_worker.py ./
COPY events_api.py ./
COPY audit_access.py ./
COPY hidden_content.py ./
# Terms the reviewer adds to a DOCX or CSV, every occurrence masked (D-092).
COPY manual_terms.py ./
COPY docx_objects.py ./
# Unicode normalization before detection (phase 2, D-014).
COPY text_normalization.py ./
# Name hints of the text API (EXT-46, D-064) and their given names (INSEE,
# Licence Ouverte 2.0, derived by tools/firstnames/build_firstnames.py).
COPY name_hints.py name_hints_firstnames.txt ./
# Declared analyzer versions, part of the detection_config fingerprint
# (phase 2 bis step G; copy of presidio/analyzer-build/versions.json).
COPY analyzer_versions.json ./
COPY themes/ ./themes/
COPY i18n/ ./i18n/

# Dedicated non-root user (fixed UID/GID so host-side bind-mount volume
# permissions can be aligned — see deployment). Only the data directories
# belong to it: the code, themes and translations in /app stay root-owned,
# so the runtime user cannot modify them even without the read-only rootfs
# (phase 2 bis; the app never writes under /app).
RUN mkdir -p /data/tmp /data/audit && \
    groupadd -g 1000 appuser && \
    useradd -u 1000 -g appuser -s /usr/sbin/nologin -M appuser && \
    chown -R appuser:appuser /data/tmp /data/audit

USER appuser

# Avoids .pyc bytecode writes, useless here and incompatible with
# a read-only root filesystem (see docker-compose.yml).
ENV PYTHONDONTWRITEBYTECODE=1
# FastAPI >= 0.163 brings opentelemetry-api (D-086): never any export. The
# SDK is not even installed; this variable is the standard off switch, read
# by FastAPI's auto-configuration and by any OpenTelemetry component.
ENV OTEL_SDK_DISABLED=true

EXPOSE 8000

# --no-proxy-headers (phase 2 ter, D-043): the app never uses the client
# address, and only Traefik may speak for the client (EXT-48). uvicorn
# otherwise trusts X-Forwarded-For/-Proto from its default FORWARDED_ALLOW_IPS
# (127.0.0.1, plus ::1 since 0.53.0), with a handling of duplicated headers
# that changed in 0.48.0 and 0.49.0; with 0.35.0, a header sent from the
# loopback did replace the client address (tests/test_proxy_headers_trust.py,
# observed failing before this flag). If the client address is ever needed,
# the only acceptable setting is --forwarded-allow-ips limited to Traefik's
# fixed address (10.89.18.10).
#
# --timeout-keep-alive (EXT-98): longer than the 90 s Traefik keeps an idle
# connection to a server (its idleConnTimeout, default of v3.7), so that
# Traefik always closes it first. With uvicorn's default (5 s), a request
# sent on a connection uvicorn was closing got a 502 from Traefik, which does
# not send a POST again.
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000", "--no-proxy-headers", "--timeout-keep-alive", "100"]

# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
What blocks the whole `app` process (EXT-95): the real server (uvicorn, its
real child processes) in a throwaway container, a fake analyzer, and a client
asking /health every 5 ms from another process while each step of the flow runs
on heavy synthetic documents. A step that keeps Python's global lock, or the
event loop, delays /health by as much: the longest answer is the number to read.

Usage (production limits and seccomp profile, no network):
  docker run --rm --network none --cpus 4 --memory 4g --read-only --tmpfs /tmp \
    --tmpfs /data/tmp:uid=1000,gid=1000 --tmpfs /data/audit:uid=1000,gid=1000 \
    --security-opt seccomp=seccomp/app-enforce.json --cap-drop ALL -v "$PWD:/repo:ro" \
    --entrypoint python <app image> /repo/benchmarks/load/blocking_probe.py [case ...]
"""

import base64
import io
import json
import os
import re
import subprocess
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

import pymupdf
import requests
from docx import Document as WordDocument
from PIL import Image

NAME = "Camille Martin"
APP, ANALYZER = "http://127.0.0.1:8000", 3000
ORIGIN = "https://banc.invalid"
EXTENSION = "chrome-extension://" + "a" * 32
DOCS = f"{APP}/api/v1/documents"
BEATS = Path("/tmp/beats")  # noqa: S108 - the throwaway container's own tmpfs


class Analyzer(BaseHTTPRequestHandler):
    """Finds the one fictitious name: the shape of Presidio's answer."""

    def do_GET(self) -> None:
        self._answer(b"ok")

    def do_POST(self) -> None:
        text = json.loads(self.rfile.read(int(self.headers["Content-Length"])))["text"]
        found = [
            {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85}
            for m in re.finditer(NAME, text)
        ]
        self._answer(json.dumps(found).encode())

    def _answer(self, body: bytes) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, format: str, *args: Any) -> None:
        pass


def analyzer() -> None:
    ThreadingHTTPServer(("127.0.0.1", ANALYZER), Analyzer).serve_forever()


def heartbeat() -> None:
    """One line per /health answer: start and end, on the clock every process shares."""
    with requests.Session() as session, BEATS.open("w", buffering=1) as beats:
        while True:
            started = time.monotonic()
            session.get(f"{APP}/health", timeout=120)
            beats.write(f"{started} {time.monotonic()}\n")
            time.sleep(0.005)


def longest_answer(since: float, until: float) -> float:
    """Longest /health answer, in ms, among those under way in the interval."""
    beats = [line.split() for line in BEATS.read_text().splitlines()]
    return max(((float(e) - float(s)) * 1000 for s, e in beats if float(e) >= since and float(s) <= until), default=0.0)


def colour_scan(pages: int) -> bytes:
    """Text pages rendered at 300 dpi in colour, with a scanner's slight noise."""
    source = pymupdf.open(stream=dense_pdf(1), filetype="pdf")
    pix = source[0].get_pixmap(dpi=300)
    clean = Image.frombytes("RGB", (pix.width, pix.height), pix.samples)
    noisy = Image.blend(clean, Image.effect_noise(clean.size, 60).convert("RGB"), 0.12)
    buffer = io.BytesIO()
    noisy.save(buffer, format="JPEG", quality=80)
    doc = pymupdf.open()
    for number in range(pages):
        # One image per page (a scanner's file), told apart by trailing bytes the decoder skips.
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buffer.getvalue() + str(number).encode())
    return bytes(doc.tobytes())


def dense_pdf(pages: int) -> bytes:
    doc = pymupdf.open()
    for _ in range(pages):
        page = doc.new_page()
        for line in range(45):
            page.insert_text((40, 40 + 17 * line), f"L{line} : {NAME}, rendez-vous fictif ce jour.", fontsize=9)
    return bytes(doc.tobytes())


def long_docx() -> bytes:
    document = WordDocument()
    for number in range(1200):
        document.add_paragraph(f"Ligne {number} : {NAME}, compte rendu fictif sans autre valeur.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def long_csv() -> bytes:
    return ("nom;note\n" + f"{NAME};compte rendu fictif\n" * 2400).encode()


CASES: dict[str, tuple[str, Any, int]] = {
    "dense": ("dense.pdf", lambda: dense_pdf(100), 10),
    "scan": ("scan.pdf", lambda: colour_scan(6), 6),
    "docx": ("long.docx", long_docx, 0),
    "csv": ("long.csv", long_csv, 0),
}


def flow(case: str) -> None:
    """The extension's flow, then the web one's; prints each step."""
    name, build, previews = CASES[case]
    data = build()
    token = "e30." + base64.urlsafe_b64encode(b'{"azp":"banc"}').rstrip(b"=").decode() + ".x"
    session = requests.Session()
    session.headers.update({"X-Auth-Request-User": "agent-banc", "X-Auth-Request-Email": "banc@example.invalid"})
    api = {"Origin": EXTENSION, "Authorization": f"Bearer {token}"}

    def timed(label: str, call: Any) -> Any:
        started = time.monotonic()
        answer = call()
        ended = time.monotonic()
        time.sleep(1)  # the answer under way at the end is written too
        longest = longest_answer(started, ended)
        print(f"{case:<6} {label:<24} {ended - started:6.2f} s   /health au plus {longest:6.0f} ms", flush=True)
        if answer.status_code >= 400:
            raise RuntimeError(f"{label}: HTTP {answer.status_code} {answer.text[:200]}")
        return answer

    def analysed(url: str, busy: Any, headers: dict[str, str]) -> Any:
        while True:
            answer = session.get(url, headers=headers, timeout=300)
            if not busy(answer):
                return answer
            time.sleep(0.3)

    sent = timed("dépôt", lambda: session.post(DOCS, files={"file": (name, data)}, headers=api, timeout=300))
    job = sent.json()["job_id"]
    timed("analyse", lambda: analysed(f"{DOCS}/{job}", lambda a: a.json().get("state") == "analysing", api))
    timed("lecture de la révision", lambda: session.get(f"{DOCS}/{job}", headers=api, timeout=300))
    for label, path in (("aperçus", "pages"), ("aperçus du résultat", "result/pages")):
        if path == "result/pages":
            timed("génération", lambda: session.post(f"{DOCS}/{job}/finalize", json={}, headers=api, timeout=300))

        def shown(path: str = path) -> Any:
            for page in range(previews):
                answer = session.get(f"{DOCS}/{job}/{path}/{page}", headers=api, timeout=300)
            return answer

        if previews:
            timed(label, shown)
    timed("téléchargement", lambda: session.get(f"{DOCS}/{job}/result", headers=api, timeout=300))
    web = {"Origin": ORIGIN}
    sent = timed(
        "dépôt web", lambda: session.post(f"{APP}/api/detect", files={"file": (name, data)}, headers=web, timeout=300)
    )
    job = str(re.search(r"/api/analysis/([0-9a-f]{32})", sent.text)[1])  # type: ignore[index]
    page = timed(
        "analyse web",
        lambda: analysed(f"{APP}/api/analysis/{job}", lambda a: "url=/api/analysis/" in a.text, web),
    )
    print(f"{case:<6} page de révision web : {len(page.content) / 2**20:.1f} Mio")
    if case in ("docx", "csv"):
        for _ in range(2):
            timed(
                "terme ajouté",
                lambda: session.post(f"{APP}/api/terms/{job}", json={"term": "rendu"}, headers=web, timeout=300),
            )


HELPERS = {"analyzer": analyzer, "heartbeat": heartbeat}


def main() -> int:
    cases = sys.argv[1:] or list(CASES)
    if cases[0] in HELPERS:
        HELPERS[cases[0]]()
    helpers = [subprocess.Popen([sys.executable, __file__, "analyzer"])]
    environment = {
        **os.environ,
        "PRESIDIO_ANALYZER_URL": f"http://127.0.0.1:{ANALYZER}",
        "APP_DOMAIN": ORIGIN.removeprefix("https://"),
        "ENABLE_EXTENSION_API": "true",
        "ENABLE_EXTENSION_OIDC": "true",
        "ENABLE_DOCUMENTS_API": "true",
        "ENABLE_MANUAL_TERMS": "true",
        "EXTENSION_ALLOWED_ORIGINS": EXTENSION,
        "EXTENSION_ALLOWED_AZP": "banc",
        "MAX_PENDING_MB": "1000",
        "MAX_PENDING_JOBS_PER_USER": "0",
        "OMP_THREAD_LIMIT": "1",
    }
    command = ["uvicorn", "main:app", "--port", "8000", "--no-proxy-headers", "--no-access-log"]
    log = Path("/tmp/app.log").open("wb")  # noqa: SIM115, S108 - the container's own tmpfs, closed with it
    server = subprocess.Popen(command, cwd="/app", env=environment, stdout=log, stderr=log)
    try:
        for _ in range(300):
            try:
                requests.get(f"{APP}/health", timeout=5)
                break
            except requests.ConnectionError:
                time.sleep(0.1)
        helpers.append(subprocess.Popen([sys.executable, __file__, "heartbeat"]))
        time.sleep(1)
        for case in cases:
            flow(case)
    finally:
        for process in (server, *helpers):
            process.kill()
    return 0


if __name__ == "__main__":
    sys.exit(main())

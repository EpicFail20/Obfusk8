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
The extension's document API (/api/v1/documents, D-068) THROUGH THE FULL
CHAIN (Traefik, oauth2-proxy, gateway secret, app under seccomp, analyzer),
with real tokens of the lab Keycloak, obtained like the extension does
(e2e_extension_oidc.sign_in). Synthetic documents only, built at run time.

Checks (exit code 1 on any failure):
  - the session cookie is refused (401), a POST without the extension's
    Origin is refused (403);
  - PDF: upload, review, page preview, finalization with a manual zone over
    a value the analyzer misses, preview of the result, download: in the
    FINAL file the detected name and the manual zone's text are gone; a
    second download is refused (deleted at the first one);
  - DOCX: upload, image masked, final file checked;
  - same result as the web interface for the same document (final text and
    rendered pages identical);
  - another account never reaches the first account's job (404);
  - cancellation, Traefik's 128 KiB body cap on the finalization;
  - scanned pages (EXT-74, D-069): a scanned PDF and a "searchable" one
    (invisible text layer, moved away from the pixels) are read by the OCR;
    in the FINAL file the pages carry no text, the pixels under every zone
    are black and an OCR of the result no longer reads the name;
  - a PDF over the cost ceiling (EXT-75) is refused at the entrance, by the
    API and by the web interface, with the same message;
  - a result of the web interface is downloaded by its owner only (EXT-76);
  - photos of a letter saved as PDFs (D-071, app/tests/synthetic_photos.py):
    sideways, upside down, under a strong shadow; in the FINAL file no value
    of the letter is read again by an OCR that turns the page upright first;
    an unreadable photo is refused by the API and by the web interface with
    the same message, naming the page;
  - photos uploaded directly as images (D-072, EXT-78): a phone JPEG stored
    sideways with its EXIF orientation, an upside-down JPEG, a JPEG under a
    strong shadow, a sideways PNG; no value read again in the FINAL image by
    an OCR that turns it upright; a blurred photo (no readable text) is
    generated only once the reviewer confirms it, in both accesses (D-073),
    the confirmation in the audit; counts per zone;
  - terms added by the reviewer (D-092, mode `terms`, also run by `flow`;
    needs ENABLE_MANUAL_TERMS=true): a DOCX and a CSV holding a value the
    analyzer misses, in every form (capitals, no accents, narrow no-break
    space, split runs, header, table); the term searched through the web
    route (Traefik router app-terms) and the extension's route: same counts;
    finalized with one occurrence unchecked: in the FINAL file only that one
    remains, in both accesses; Traefik's 8 KiB cap and the Origin check;
  - `long`: duration of a long scanned PDF (OCR) through the chain, to set
    the client's timeout (D-068 point 3);
  - `concurrent` (perf/pdf-longs, D-093): how long a second agent's one-page
    PDF waits while the first agent's long scanned PDF (--pages) is analysed;
  - `memory` (decision of 2026-12-24): --reviews colour scans of --pages pages
    (about --upload-mb MB each) under review with their previews, then
    --analyses more at once; the app container's peak is read on the host
    (cgroup memory.peak), the lab's quotas raised for the run;
  - `cap` (decision of 2026-12-24): documents of --upload-mb MB until the
    server refuses one: 503 at the entrance with the clear message, every
    review under way intact (lab .env: MAX_PENDING_MB, quotas allowing it);
  - `equity` (decision of 2026-12-24): agent 1's three scanned PDFs, then agent
    2's one: agent 1 never has two analyses running, agent 2 starts first.
NO TOKEN IS EVER PRINTED (--fragments: see e2e_extension_oidc.py).

Usage (throwaway client container of the app image, lab CA trusted):
  docker run --rm -e REQUESTS_CA_BUNDLE=/ca.crt -v ~/.obfusk8-lab-ca/ca.crt:/ca.crt:ro \\
    -e BENCH_RESOLVE_ADDRESS=192.168.1.35 -e BENCH_ACCOUNTS_FILE=/accounts -e OMP_THREAD_LIMIT=1 \\
    -v ~/.obfusk8-test-accounts:/accounts:ro -v "$PWD:/repo:ro" -w /repo \\
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev \\
    benchmarks/e2e/e2e_documents_api.py flow
OMP_THREAD_LIMIT=1 (EXT-91): the final files are read again by Tesseract in this container; with one OpenMP
thread per host CPU it can stall past the 120 s lifetime of the test tokens.
"""

import argparse
import hashlib
import io
import os
import re
import sys
import threading
import time
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

import pymupdf
import pytesseract
import requests
from docx import Document as WordDocument
from PIL import Image, ImageDraw, ImageFont

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
sys.path.insert(0, str(Path(__file__).resolve().parent))
# The repository's app directory: the synthetic photos of the tests and the
# reading of a page (orientation, deskew) to check a final file upright.
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "app"))
import e2e_extension_oidc as oidc

import page_reading
from obfusk8_client import BASE_URL, EXTENSION_ORIGIN, follow_analysis, login, read_accounts
from tests import synthetic_photos as photos

DOCS = "/api/v1/documents"
NAME = "Camille Martin"
MISSED = "repere zzq leurre"
FAILURES: list[str] = []
# A zone counts as burnt when 98 % of its pixels (2x rendering, edges left
# out) are near black: the JPEG of a rebuilt page blurs nothing inside a zone.
BLACK = 40
BURNT_SHARE = 0.98


def check(label: str, ok: bool, observed: object) -> None:
    print(f"[{'OK' if ok else 'ÉCHEC'}] {label} : {observed}")
    if not ok:
        FAILURES.append(label)


def pdf(lines: list[str]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    for i, line in enumerate(lines):
        page.insert_text((60, 90 + 28 * i), line, fontsize=12)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def png() -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (40, 20), (20, 90, 160)).save(buffer, format="PNG")
    return buffer.getvalue()


def docx() -> bytes:
    document = WordDocument()
    document.add_paragraph(f"Patiente : {NAME}, suivie en consultation.")
    document.add_paragraph("Compte rendu fictif sans autre nom.")
    document.add_picture(io.BytesIO(png()))
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def scanned_pdf(pages: int) -> bytes:
    """A long scanned document: every page is an image of text (OCR)."""
    font = ImageFont.load_default(size=28)
    doc = pymupdf.open()
    for number in range(pages):
        image = Image.new("L", (1240, 1754), 255)
        draw = ImageDraw.Draw(image)
        for line in range(30):
            draw.text(
                (80, 80 + 52 * line), f"Page {number + 1}, ligne {line + 1} : {NAME}, compte rendu fictif.", font=font
            )
        buffer = io.BytesIO()
        # A scanner's output: grayscale JPEG (a PNG page is ~1.5 MB, over
        # the upload cap at 20 pages).
        image.save(buffer, format="JPEG", quality=60)
        page = doc.new_page(width=595, height=842)
        page.insert_image(page.rect, stream=buffer.getvalue())
    data: bytes = doc.tobytes()
    doc.close()
    return data


def searchable_pdf(shift: float) -> bytes:
    """A "searchable" scan: one scanned page under an invisible text layer
    (render mode 3, what a scanner's own OCR writes), moved down by `shift`
    points (a misaligned layer: the name is not where the layer says)."""
    font = ImageFont.load_default(size=28)
    lines = [f"Ligne {i + 1} : dossier fictif." for i in range(5)] + [f"Patient : {NAME}, compte rendu fictif."]
    image = Image.new("L", (1240, 1754), 255)
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        draw.text((80, 80 + 52 * i), line, font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    doc = pymupdf.open()
    page = doc.new_page(width=595, height=842)
    page.insert_image(page.rect, stream=buffer.getvalue())
    scale = 595 / 1240
    for i, line in enumerate(lines):
        page.insert_text((80 * scale, (80 + 52 * i + 24) * scale + shift), line, fontsize=28 * scale, render_mode=3)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def text_pdf(pages: int) -> bytes:
    """A long text PDF: 45 dense lines per page, a name on every line."""
    doc = pymupdf.open()
    for number in range(pages):
        page = doc.new_page()
        for line in range(45):
            page.insert_text(
                (40, 40 + 17 * line),
                f"P{number + 1} L{line + 1} : {NAME}, rendez-vous fictif au 06 12 34 56 78.",
                fontsize=9,
            )
    data: bytes = doc.tobytes()
    doc.close()
    return data


def big_image() -> bytes:
    """A large photograph of a page (OCR): A4 at 400 dpi, dense text."""
    font = ImageFont.load_default(size=40)
    image = Image.new("L", (3307, 4677), 255)
    draw = ImageDraw.Draw(image)
    for line in range(70):
        draw.text((120, 120 + 64 * line), f"Ligne {line + 1} : {NAME}, compte rendu fictif, 06 12 34 56 78.", font=font)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=70)
    return buffer.getvalue()


def text_of(final: bytes) -> str:
    doc = pymupdf.open(stream=final, filetype="pdf")
    try:
        return "".join(page.get_text() for page in doc)
    finally:
        doc.close()


def pages_hash(final: bytes) -> str:
    doc = pymupdf.open(stream=final, filetype="pdf")
    try:
        digest = hashlib.sha256()
        for page in doc:
            digest.update(page.get_pixmap(matrix=pymupdf.Matrix(1, 1)).samples)
        return digest.hexdigest()[:16]
    finally:
        doc.close()


def image_page_clean(final: bytes, zones: list[dict[str, Any]]) -> tuple[bool, str]:
    """EXT-74 checks of a final PDF whose pages were all read as images: no
    text layer, the pixels under every zone (page units) black, and an OCR
    of each page no longer reading the name."""
    doc = pymupdf.open(stream=final, filetype="pdf")
    try:
        problems = []
        for index, page in enumerate(doc):
            if page.get_text():
                problems.append(f"page {index + 1} : couche de texte")
            pix = page.get_pixmap(matrix=pymupdf.Matrix(2, 2), colorspace=pymupdf.csGRAY)
            for zone in (z for z in zones if z["page"] == index):
                x0, y0, x1, y1 = (int(v * 2) for v in zone["rect"])
                values = [pix.pixel(x, y)[0] for x in range(x0 + 1, x1 - 1) for y in range(y0 + 1, y1 - 1)]
                if values and sum(v <= BLACK for v in values) / len(values) < BURNT_SHARE:
                    problems.append(f"page {index + 1} : zone non noircie")
            ocr = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), colorspace=pymupdf.csGRAY)
            image = Image.frombytes("L", (ocr.width, ocr.height), ocr.samples)
            read = pytesseract.image_to_string(image, lang="fra", config="--psm 6")
            if "Camille" in read or "Martin" in read:
                problems.append(f"page {index + 1} : nom lu par OCR")
        return not problems, ", ".join(problems) or f"{len(doc)} page(s) sans texte, zones noires, nom illisible"
    finally:
        doc.close()


def upload(
    token: str | None, data: bytes, name: str, origin: str | None = EXTENSION_ORIGIN, session: Any = None
) -> requests.Response:
    headers = {"Origin": origin} if origin is not None else {}
    if token is not None:
        headers["Authorization"] = f"Bearer {token}"
    client = session if session is not None else requests
    # Traefik's upload rate limit (5/min, burst 10): its 429 (plain text, the app's quota 429 is JSON) is
    # waited out and retried, as obfusk8_client does; the faster analyses of D-093 reach it within a flow.
    for _ in range(8):
        response: requests.Response = client.post(
            f"{BASE_URL}{DOCS}", files={"file": (name, data)}, headers=headers, allow_redirects=False, timeout=600
        )
        if response.status_code != 429 or response.headers.get("content-type", "").startswith("application/json"):
            break
        time.sleep(13)
    # Passe finale, lot 2: accepted at once (202, analysing), then the state asked as the extension does,
    # down to the review (200) or the refusal (its status and message, as the upload answered them before).
    deadline = time.monotonic() + 600
    while response.status_code in (200, 202) and time.monotonic() < deadline:
        try:
            state = response.json()
        except ValueError:
            return response
        if not (isinstance(state, dict) and state.get("state") == "analysing"):
            return response
        time.sleep(1)
        response = client.get(f"{BASE_URL}{DOCS}/{state['job_id']}", headers=headers, allow_redirects=False, timeout=60)
    return response


def flow_pdf(token: str) -> None:
    document = pdf([f"Patient : {NAME}", "Service fictif de consultation", "", f"Note : {MISSED}"])
    started = time.monotonic()
    response = upload(token, document, "essai-fictif.pdf")
    check(
        "PDF : dépôt avec le jeton",
        response.status_code == 200,
        f"HTTP {response.status_code}, {time.monotonic() - started:.1f} s",
    )
    review = response.json()
    job = review["job_id"]
    doc = pymupdf.open(stream=document, filetype="pdf")
    (name_hit,) = doc[0].search_for(NAME)
    (missed_hit,) = doc[0].search_for(MISSED)
    doc.close()

    def covered(hit: Any) -> bool:
        return any(pymupdf.Rect(z["rect"]).intersects(hit) for z in review["zones"])

    check("PDF : nom détecté", covered(name_hit), [z["entity_types"] for z in review["zones"]])
    check("PDF : valeur de la zone manuelle non détectée (faux négatif simulé)", not covered(missed_hit), MISSED)
    preview = oidc.api("GET", f"{DOCS}/{job}/pages/0", token)
    check(
        "PDF : aperçu de page",
        preview.status_code == 200 and preview.content[:4] == b"\x89PNG",
        f"HTTP {preview.status_code}",
    )
    hit = missed_hit
    zone = {"page": 0, "rect": [hit.x0 - 1, hit.y0 - 1, hit.x1 + 1, hit.y1 + 1]}
    done = oidc.api("POST", f"{DOCS}/{job}/finalize", token, json={"manual_zones": [zone]})
    body = done.json()
    check(
        "PDF : finalisation",
        done.status_code == 200 and body.get("manually_added") == 1,
        {k: body.get(k) for k in ("entities_found", "filename")},
    )
    shown = oidc.api("GET", f"{DOCS}/{job}/result/pages/0", token)
    check("PDF : aperçu du résultat", shown.status_code == 200, f"HTTP {shown.status_code}")
    result = oidc.api("GET", f"{DOCS}/{job}/result", token)
    final = result.content
    text = text_of(final) if result.status_code == 200 else ""
    check(
        "PDF : fichier final, nom et zone manuelle masqués",
        result.status_code == 200 and NAME not in text and "zzq" not in text and "Service fictif" in text,
        f"HTTP {result.status_code}, {result.headers.get('content-disposition')}",
    )
    again = oidc.api("GET", f"{DOCS}/{job}/result", token)
    check("PDF : effacé au premier téléchargement", again.status_code == 404, f"HTTP {again.status_code}")


def flow_docx(token: str) -> None:
    response = upload(token, docx(), "essai-fictif.docx")
    review = response.json()
    check(
        "DOCX : dépôt, image listée",
        response.status_code == 200 and len(review.get("images", [])) == 1,
        f"HTTP {response.status_code}",
    )
    image = oidc.api("GET", f"{DOCS}/{review['job_id']}/images/0", token)
    check("DOCX : image servie", image.status_code == 200 and image.content == png(), f"HTTP {image.status_code}")
    done = oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={"redacted_images": [0]})
    check(
        "DOCX : finalisation",
        done.status_code == 200 and done.json()["entities_found"].get("IMAGE") == 1,
        done.json().get("entities_found"),
    )
    final = oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token).content
    document = WordDocument(io.BytesIO(final))
    blobs = [rel.target_part.blob for rel in document.part.rels.values() if "image" in rel.reltype]
    text = "\n".join(p.text for p in document.paragraphs)
    check(
        "DOCX : fichier final, nom et image masqués",
        NAME not in text and png() not in blobs and bool(blobs),
        f"{len(blobs)} image(s)",
    )


def flow_scanned(token: str) -> None:
    for label, document, expected in (
        ("PDF numérisé", scanned_pdf(2), [0, 1]),
        ("PDF « avec recherche », calque décalé", searchable_pdf(40.0), [0]),
    ):
        response = upload(token, document, "scan-fictif.pdf")
        review = response.json() if response.status_code == 200 else {}
        check(
            f"{label} : pages lues par OCR et signalées",
            response.status_code == 200 and review.get("scanned_pages") == expected and len(review["zones"]) > 0,
            f"HTTP {response.status_code}, pages {review.get('scanned_pages')}, {len(review.get('zones', []))} zones",
        )
        if response.status_code != 200:
            continue
        oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={})
        result = oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token)
        ok, observed = image_page_clean(result.content, review["zones"]) if result.status_code == 200 else (False, "")
        check(f"{label} : fichier final", ok, observed or f"HTTP {result.status_code}")


def too_long(token: str, session: requests.Session) -> None:
    """EXT-75: 51 scanned pages (51 x 8 000 > 400 000, D-093; 14 x 4 500 >
    60 000 before, D-079), refused before any analysis by both accesses with
    the same message."""
    document = scanned_pdf(51)
    started = time.monotonic()
    api = upload(token, document, "long-fictif.pdf")
    elapsed = time.monotonic() - started
    detail = api.json().get("detail", "") if api.headers.get("content-type", "").startswith("application/json") else ""
    check(
        "Trop long : refusé par l'API à l'entrée",
        api.status_code == 400 and "trop long" in detail.lower(),
        f"HTTP {api.status_code}, {elapsed:.1f} s",
    )
    web = follow_analysis(
        session,
        session.post(
            f"{BASE_URL}/api/detect", files={"file": ("l.pdf", document)}, headers={"Origin": BASE_URL}, timeout=600
        ),
    )
    check(
        "Trop long : même refus par l'interface web",
        web.status_code == 400 and bool(detail) and detail.split(" :")[0] in web.text,
        f"HTTP {web.status_code}",
    )


def _ocr_words(image: Image.Image) -> list[dict[str, Any]]:
    """Words of an image with their confidence, read like the application
    (French, --psm 6), for page_reading."""
    data = pytesseract.image_to_data(image, lang="fra", config="--psm 6", output_type=pytesseract.Output.DICT)
    keys = ("left", "top", "width", "height", "block_num", "par_num", "line_num")
    return [
        {"text": data["text"][i], "conf": float(data["conf"][i]), **{k: data[k][i] for k in keys}}
        for i in range(len(data["text"]))
        if data["text"][i].strip()
    ]


def _orientation(image: Image.Image) -> int:
    small = image.resize((image.width // 2, image.height // 2))
    try:
        found = pytesseract.image_to_osd(
            small, config="--psm 0 -c min_characters_to_try=10", output_type=pytesseract.Output.DICT
        )
    except pytesseract.TesseractError:
        return 0
    return int(found.get("rotate", 0))


def _fold(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"[\W_]+", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def values_read_upright(final: bytes) -> list[str]:
    """The letter's values an OCR still reads in a final PDF, each page turned
    upright and deskewed first (a page left sideways must not pass by being
    unreadable to the check too)."""
    doc = pymupdf.open(stream=final, filetype="pdf")
    try:
        read = ""
        for page in doc:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), colorspace=pymupdf.csGRAY)
            gray = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            reading = page_reading.read_page(gray, _ocr_words, _orientation)
            read += _fold(" ".join(str(w["text"]) for w in reading.words))
        return [key for key, value in photos.SENSITIVE.items() if _fold(value) in read]
    finally:
        doc.close()


def values_read_in_image(final: bytes) -> list[str]:
    """The letter's values an OCR still reads in a final image, turned upright and deskewed first."""
    image = Image.open(io.BytesIO(final)).convert("L")
    reading = page_reading.read_page(image, _ocr_words, _orientation)
    read = _fold(" ".join(str(w["text"]) for w in reading.words))
    return [key for key, value in photos.SENSITIVE.items() if _fold(value) in read]


def _image_upload(shot: Any, fmt: str) -> bytes:
    if fmt == "JPEG":
        return photos.jpeg(photos.photograph(shot), shot)
    picture = photos.photograph(shot)
    picture = picture.rotate(90, expand=True) if shot.exif_sideways else picture
    buffer = io.BytesIO()
    picture.save(buffer, format="PNG")
    return buffer.getvalue()


def flow_image_photos(token: str, session: requests.Session) -> None:
    """D-072 (EXT-78): photos of the invented letter uploaded as images, through the chain."""
    for label, shot, fmt in (
        ("image JPEG couchée (EXIF 6)", photos.Shot("exif", exif_sideways=True, turn=1.5), "JPEG"),
        ("image JPEG à l'envers", photos.Shot("tete-en-bas", turn=180.0, resolution=(1500, 2000)), "JPEG"),
        ("image JPEG sous une ombre forte", photos.Shot("ombre-forte", light=0.8, turn=-2.0, seed=1), "JPEG"),
        ("image PNG couchée", photos.Shot("png-couche", exif_sideways=True, resolution=(1500, 2000)), "PNG"),
    ):
        name = "photo-fictive.jpg" if fmt == "JPEG" else "photo-fictive.png"
        started = time.monotonic()
        response = upload(token, _image_upload(shot, fmt), name)
        elapsed = time.monotonic() - started
        review = response.json() if response.status_code == 200 else {}
        check(
            f"{label} : lue, zones proposées",
            response.status_code == 200 and len(review.get("zones", [])) > 0,
            f"HTTP {response.status_code}, {elapsed:.1f} s, {len(review.get('zones', []))} zones",
        )
        if response.status_code != 200:
            continue
        oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={})
        result = oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token)
        left = values_read_in_image(result.content) if result.status_code == 200 else list(photos.SENSITIVE)
        check(f"{label} : image finale, aucune valeur relue (OCR orienté)", not left, left or "6 valeurs masquées")
    blurred = _image_upload(photos.Shot("illisible", blur=7.0, noise=0.3, quality=25, resolution=(900, 1200)), "JPEG")
    api = upload(token, blurred, "photo-floue-fictive.jpg")
    review = api.json() if api.status_code == 200 else {}
    check(
        "Image floue : acceptée par l'API, confirmation demandée (D-073)",
        api.status_code == 200 and review.get("unreadable_image") is True,
        f"HTTP {api.status_code}",
    )
    if api.status_code == 200:
        refused = oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={})
        detail = refused.json().get("detail", "")
        check(
            "Image floue : génération refusée sans la case, travail conservé",
            refused.status_code == 400
            and detail.startswith("Aucun texte lisible")
            and oidc.api("GET", f"{DOCS}/{review['job_id']}", token).status_code == 200,
            f"HTTP {refused.status_code}",
        )
        done = oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={"image_checked": True})
        body = done.json()
        check(
            "Image floue : générée après confirmation, comptée par zone",
            done.status_code == 200 and body["total_redactions"] == len(review["zones"]),
            f"HTTP {done.status_code}, {body.get('total_redactions')} pour {len(review['zones'])} zone(s)",
        )
        oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token)
    origin = {"Origin": BASE_URL}
    web = follow_analysis(
        session, session.post(f"{BASE_URL}/api/detect", files={"file": ("p.jpg", blurred)}, headers=origin, timeout=600)
    )
    web_job = re.search(r'name="job_id" value="([0-9a-f]{32})"', web.text)
    check(
        "Image floue : interface web, case de confirmation obligatoire",
        web.status_code == 200 and 'id="image_checked"' in web.text and "required" in web.text,
        f"HTTP {web.status_code}",
    )
    job_field = {"job_id": web_job.group(1) if web_job else "", "format": "json"}
    without = session.post(f"{BASE_URL}/api/finalize", data=job_field, headers=origin, timeout=600)
    confirmed = session.post(
        f"{BASE_URL}/api/finalize", data={**job_field, "image_checked": "1"}, headers=origin, timeout=600
    )
    check(
        "Image floue : interface web, refus sans la case puis génération avec",
        without.status_code == 400 and confirmed.status_code == 200,
        f"HTTP {without.status_code} puis {confirmed.status_code}",
    )
    sideways = _image_upload(photos.Shot("exif", exif_sideways=True, turn=1.5), "JPEG")
    web = follow_analysis(
        session,
        session.post(
            f"{BASE_URL}/api/detect", files={"file": ("p.jpg", sideways)}, headers={"Origin": BASE_URL}, timeout=600
        ),
    )
    check("Image JPEG couchée : acceptée par l'interface web", web.status_code == 200, f"HTTP {web.status_code}")


def flow_photos(token: str, session: requests.Session) -> None:
    """D-071: photos of an invented letter saved as PDFs, through the chain."""
    sheet = photos.letter_image()
    for label, shot in (
        (
            "photo couchée (EXIF ignoré)",
            photos.Shot("exif-ignore", exif_sideways=True, pdf_honours_exif=False, turn=1.5),
        ),
        ("photo à l'envers", photos.Shot("tete-en-bas", turn=180.0)),
        ("photo sous une ombre forte", photos.Shot("ombre-forte", light=0.8, turn=-2.0, seed=1)),
        ("photo tournée de 7 degrés", photos.Shot("tournee-7", turn=7.0)),
    ):
        started = time.monotonic()
        response = upload(token, photos.photo_pdf(shot, sheet), "photo-fictive.pdf")
        elapsed = time.monotonic() - started
        review = response.json() if response.status_code == 200 else {}
        check(
            f"{label} : lue par OCR, signalée",
            response.status_code == 200 and review.get("scanned_pages") == [0] and len(review["zones"]) > 0,
            f"HTTP {response.status_code}, {elapsed:.1f} s, {len(review.get('zones', []))} zones",
        )
        if response.status_code != 200:
            continue
        oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={})
        result = oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token)
        left = values_read_upright(result.content) if result.status_code == 200 else list(photos.SENSITIVE)
        check(f"{label} : fichier final, aucune valeur relue (OCR orienté)", not left, left or "6 valeurs masquées")
    unreadable = photos.photo_pdf(
        photos.Shot("illisible", blur=7.0, noise=0.3, quality=25, resolution=(900, 1200)), sheet
    )
    api = upload(token, unreadable, "photo-floue-fictive.pdf")
    detail = api.json().get("detail", "") if api.headers.get("content-type", "").startswith("application/json") else ""
    check(
        "Photo illisible : refusée par l'API en nommant la page",
        api.status_code == 400 and detail.startswith("Lecture insuffisante de la page 1"),
        f"HTTP {api.status_code}, {detail[:60]}",
    )
    web = follow_analysis(
        session,
        session.post(
            f"{BASE_URL}/api/detect", files={"file": ("p.pdf", unreadable)}, headers={"Origin": BASE_URL}, timeout=600
        ),
    )
    check(
        "Photo illisible : même refus par l'interface web",
        web.status_code == 400 and bool(detail) and detail.split(" :")[0] in web.text,
        f"HTTP {web.status_code}",
    )


def parity(token: str, session: requests.Session, other_session: requests.Session) -> None:
    """Same document, no change in review: web interface and API give the
    same final file (text and rendered pages)."""
    document = pdf(
        [f"Patient : {NAME}", "Rendez-vous le 12/03/2026 au 06 12 34 56 78", "camille.martin@exemple.invalid"]
    )
    origin = {"Origin": BASE_URL}
    web = follow_analysis(
        session,
        session.post(f"{BASE_URL}/api/detect", files={"file": ("p.pdf", document)}, headers=origin, timeout=600),
    )
    web_job = re.search(r'name="job_id" value="([0-9a-f]{32})"', web.text)
    finalized = session.post(
        f"{BASE_URL}/api/finalize", data={"job_id": web_job.group(1) if web_job else ""}, headers=origin, timeout=600
    )
    download_url = f"{BASE_URL}{finalized.json()['download_url']}"
    stranger = other_session.get(download_url, timeout=60, allow_redirects=False)
    check(
        "Interface web : résultat refusé à un autre compte (EXT-76)",
        stranger.status_code == 404,
        f"HTTP {stranger.status_code}",
    )
    web_final = session.get(download_url, timeout=60).content
    review = upload(token, document, "p.pdf").json()
    oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json={})
    api_final = oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token).content
    check(
        "Même résultat que l'interface web (texte et rendu des pages)",
        text_of(web_final) == text_of(api_final) and pages_hash(web_final) == pages_hash(api_final),
        f"web {pages_hash(web_final)}, API {pages_hash(api_final)}",
    )


# A value the real analyzer misses (like MISSED above), with an accent to fold: no cue, no listed given
# name, no column label. A detected occurrence would be masked by its zone whatever the term.
TERM = "repère zzq leurre"


def term_docx() -> bytes:
    document = WordDocument()
    document.add_paragraph(f"Référence : {TERM}, revue le 3 mars.")
    split = document.add_paragraph("Courrier adressé à ")
    split.add_run(TERM[:4])
    split.add_run(TERM[4:]).bold = True
    document.add_paragraph("Rappel : repère\u202fzzq leurre puis repere zzq leurre ; repère2 n'est pas le nom.")
    table = document.add_table(rows=1, cols=2)
    table.rows[0].cells[0].text, table.rows[0].cells[1].text = "Code", TERM
    document.sections[0].header.paragraphs[0].text = f"Dossier {TERM}"
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def docx_parts_text(final: bytes) -> str:
    """Every XML part of a DOCX, header included."""
    with zipfile.ZipFile(io.BytesIO(final)) as archive:
        return "\n".join(archive.read(n).decode("utf-8") for n in archive.namelist() if n.endswith(".xml"))


def remaining(text: str) -> int:
    """Occurrences of the term left in a final text (folded), the glued word excluded."""
    folded = unicodedata.normalize("NFKD", text.replace("\u202f", " ")).encode("ascii", "ignore").decode().lower()
    return len(re.findall(r"(?<![a-z0-9])repere zzq leurre(?![a-z0-9])", folded))


def flow_terms(token: str, session: requests.Session) -> None:
    """D-092 through the chain, web and extension: same occurrences, the unchecked one only left."""
    origin = {"Origin": BASE_URL}
    # The occurrence the reviewer unchecks lies in a block without detection: the real NER takes "repère
    # zzq" for a PERSON in some blocks (and propagates it), whose zone would mask it whatever the term.
    for kind, name, data, expected, free_block in (
        ("DOCX", "t.docx", term_docx(), 6, 2),
        ("CSV", "t.csv", f"code;note\n{TERM};vu avec repere zzq leurre\nrepère2;rien\n".encode(), 2, "1:0"),
    ):
        web = follow_analysis(
            session, session.post(f"{BASE_URL}/api/detect", files={"file": (name, data)}, headers=origin, timeout=600)
        )
        web_job = re.search(r'name="job_id" value="([0-9a-f]{32})"', web.text)
        job = web_job.group(1) if web_job else "0" * 32
        check(f"{kind} web : outil des termes sur la page", 'id="manual-terms"' in web.text, f"HTTP {web.status_code}")
        found = session.post(f"{BASE_URL}/api/terms/{job}", json={"term": TERM}, headers=origin, timeout=60)
        web_terms = found.json() if found.status_code == 200 else {}
        check(f"{kind} web : {expected} occurrences", web_terms.get("count") == expected, f"HTTP {found.status_code}")
        if kind == "DOCX":
            # The benchmark session carries the application's Origin: removed for this request.
            no_origin = session.post(
                f"{BASE_URL}/api/terms/{job}", json={"term": TERM}, headers={"Origin": None}, timeout=60
            )
            check("Termes web : sans Origin, refus 403", no_origin.status_code == 403, f"HTTP {no_origin.status_code}")
            huge = session.post(
                f"{BASE_URL}/api/terms/{job}", json={"term": "x" * 9000}, headers=origin, timeout=60
            )
            check(
                "Termes web : plafond de 8 Kio à l'entrée (Traefik)",
                huge.status_code == 413,
                f"HTTP {huge.status_code}",
            )
        kept = next((o["id"] for o in web_terms.get("occurrences", []) if o["block"] == free_block), "")
        finalized = session.post(
            f"{BASE_URL}/api/finalize",
            data={
                "job_id": job,
                "format": "json",
                "manual_term_ids": web_terms.get("term_id", ""),
                "excluded_term_occurrence_ids": kept,
            },
            headers=origin,
            timeout=600,
        )
        web_final = (
            session.get(f"{BASE_URL}{finalized.json()['download_url']}", timeout=60).content
            if finalized.status_code == 200
            else b""
        )
        web_text = docx_parts_text(web_final) if kind == "DOCX" and web_final else web_final.decode("utf-8-sig")
        check(
            f"{kind} web : fichier final, seule l'occurrence décochée reste",
            finalized.status_code == 200 and remaining(web_text) == 1 and "repère2" in web_text,
            f"HTTP {finalized.status_code}, reste {remaining(web_text)}",
        )
        review = upload(token, data, name).json()
        check(f"{kind} API : recherche proposée", review.get("term_search") is True, review.get("kind"))
        api_found = oidc.api("POST", f"{DOCS}/{review['job_id']}/terms", token, json={"term": TERM})
        api_terms = api_found.json() if api_found.status_code == 200 else {}
        check(
            f"{kind} API : mêmes occurrences que le web",
            api_terms.get("count") == web_terms.get("count")
            and [(o["block"], o["start"], o["end"]) for o in api_terms.get("occurrences", [])]
            == [(o["block"], o["start"], o["end"]) for o in web_terms.get("occurrences", [])],
            f"HTTP {api_found.status_code}",
        )
        first = next((o["id"] for o in api_terms.get("occurrences", []) if o["block"] == free_block), "")
        payload = {"manual_terms": [api_terms.get("term_id", "")], "excluded_term_occurrences": [first]}
        done = oidc.api("POST", f"{DOCS}/{review['job_id']}/finalize", token, json=payload)
        api_final = oidc.api("GET", f"{DOCS}/{review['job_id']}/result", token).content if done.ok else b""
        api_text = docx_parts_text(api_final) if kind == "DOCX" and api_final else api_final.decode("utf-8-sig")
        check(
            f"{kind} API : fichier final identique au web",
            done.status_code == 200 and remaining(api_text) == 1 and text_equal(kind, web_final, api_final),
            f"HTTP {done.status_code}, ajoutées {done.json().get('manually_added') if done.ok else '-'}",
        )


def text_equal(kind: str, web: bytes, api: bytes) -> bool:
    if kind == "CSV":
        return web == api
    strip = re.compile(r'w:rsid\w*="[^"]*"')
    return strip.sub("", docx_parts_text(web)) == strip.sub("", docx_parts_text(api))


def access(token: str, other_token: str, session: requests.Session) -> None:
    cookie = upload(None, pdf(["x"]), "x.pdf", session=session)
    check("Cookie de session refusé", cookie.status_code == 401, f"HTTP {cookie.status_code}")
    no_origin = upload(token, pdf(["x"]), "x.pdf", origin=None)
    check("POST sans Origin refusé", no_origin.status_code == 403, f"HTTP {no_origin.status_code}")
    review = upload(token, pdf([NAME]), "x.pdf").json()
    job = review["job_id"]
    for method, suffix in (("GET", ""), ("GET", "/pages/0"), ("DELETE", "")):
        other = oidc.api(method, f"{DOCS}/{job}{suffix}", other_token, headers={"Origin": EXTENSION_ORIGIN})
        check(f"Autre compte, {method} {suffix or '/'} : 404", other.status_code == 404, f"HTTP {other.status_code}")
    big = b'{"excluded": [' + b",".join([b'"aaaaaaaaaaaa"'] * 9000) + b"]}"
    capped = oidc.api("POST", f"{DOCS}/{job}/finalize", token, data=big, headers={"Content-Type": "application/json"})
    check("Plafond de corps de Traefik (128 Kio)", capped.status_code == 413, f"HTTP {capped.status_code}")
    gone = oidc.api("DELETE", f"{DOCS}/{job}", token, headers={"Origin": EXTENSION_ORIGIN})
    check("Annulation", gone.status_code == 200 and gone.json() == {"status": "cancelled"}, gone.text[:60])


def long_document(token: str, pages: int, kind: str) -> None:
    documents = {
        "scanned": (lambda: scanned_pdf(pages), "long.pdf", f"PDF numérisé de {pages} pages"),
        "text": (lambda: text_pdf(pages), "long.pdf", f"PDF texte de {pages} pages"),
        "image": (big_image, "grande.jpg", "image A4 à 400 dpi (OCR)"),
    }
    build, name, label = documents[kind]
    data = build()
    started = time.monotonic()
    response = upload(token, data, name)
    elapsed = time.monotonic() - started
    check(
        f"{label} à travers la chaîne",
        response.status_code in (200, 400),
        f"HTTP {response.status_code}, {elapsed:.1f} s, {len(data) // 1024} Kio envoyés",
    )
    if response.status_code == 200:
        review = response.json()
        print(f"    zones : {len(review['zones'])}")
        oidc.api("DELETE", f"{DOCS}/{review['job_id']}", token, headers={"Origin": EXTENSION_ORIGIN})
    elif response.headers.get("content-type", "").startswith("application/json"):
        print(f"    détail : {response.json().get('detail')}")


def concurrent(token: str, other_token: str, pages: int, other_pages: int) -> None:
    """perf/pdf-longs (D-093): while agent 1's long scanned PDF is analysed,
    agent 2 sends a one-page text PDF (or, with --other-pages N, an N-page
    scanned PDF: it needs the CPU of the app container too); prints how long agent 2 waited, whether its
    analysis was queued (MAX_CONCURRENT_ANALYSES=1) and agent 1's progress
    as the extension reads it (?progress=1)."""

    long_result: dict[str, Any] = {}

    def long_upload() -> None:
        started = time.monotonic()
        long_result["response"] = upload(token, scanned_pdf(pages), "long.pdf")
        long_result["seconds"] = time.monotonic() - started

    thread = threading.Thread(target=long_upload)
    thread.start()
    time.sleep(15)  # the long analysis is under way
    headers = {"Origin": EXTENSION_ORIGIN, "Authorization": f"Bearer {other_token}"}
    started = time.monotonic()
    answer = requests.post(
        f"{BASE_URL}{DOCS}",
        files={"file": ("court.pdf", scanned_pdf(other_pages) if other_pages else pdf([f"Patient : {NAME}"]))},
        headers=headers,
        timeout=60,
    )
    job_id = answer.json()["job_id"]
    queued = False
    while True:
        state = requests.get(f"{BASE_URL}{DOCS}/{job_id}?progress=1", headers=headers, timeout=60).json()
        if state.get("state") != "analysing":
            break
        queued = queued or state["progress"]["queued"]
        time.sleep(0.5)
    waited = time.monotonic() - started
    check("Document court d'un autre agent pendant un long document", "zones" in state, f"{waited:.1f} s, en file : {queued}")
    requests.delete(f"{BASE_URL}{DOCS}/{job_id}", headers=headers, timeout=60)
    thread.join()
    response = long_result["response"]
    check(f"PDF numérisé de {pages} pages", response.status_code == 200, f"{long_result['seconds']:.1f} s")
    if response.status_code == 200:
        oidc.api("DELETE", f"{DOCS}/{response.json()['job_id']}", token, headers={"Origin": EXTENSION_ORIGIN})


def full_scan(pages: int, limit_bytes: int) -> bytes:
    """A colour scan at 300 dpi with a paper texture, the heaviest document an
    agent uploads (about 1 MB a page): the largest quality whose file stays
    under limit_bytes (MAX_UPLOAD_MB)."""
    font = ImageFont.load_default(size=40)
    noise = Image.effect_noise((2480, 3508), 24).convert("L")
    paper = Image.merge("RGB", [noise.point(lambda v: 200 + v // 8)] * 2 + [noise.point(lambda v: 190 + v // 8)])
    for quality in (80, 76, 72, 68):
        doc = pymupdf.open()
        for number in range(pages):
            image = paper.copy()
            draw = ImageDraw.Draw(image)
            for line in range(40):
                text = f"Page {number + 1}, ligne {line + 1} : {NAME}, compte rendu fictif."
                draw.text((160, 160 + 80 * line), text, font=font, fill=(20, 20, 30))
            buffer = io.BytesIO()
            image.save(buffer, format="JPEG", quality=quality)
            doc.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=buffer.getvalue())
        data: bytes = doc.tobytes()
        doc.close()
        if len(data) <= limit_bytes:
            return data
    raise RuntimeError("scan over the upload cap")


class Tokens:
    """A fresh token of each account: the lab test client's tokens live 120 s."""

    def __init__(self, config: dict[str, Any], accounts: list[tuple[str, str, str]]) -> None:
        self.config, self.accounts = config, accounts
        self.cache: dict[int, tuple[float, str]] = {}
        self.lock = threading.Lock()

    def headers(self, account: int) -> dict[str, str]:
        with self.lock:
            when, token = self.cache.get(account, (0.0, ""))
            if time.monotonic() - when > 60:
                _, tokens = oidc.sign_in(self.config, *self.accounts[account][1:])
                when, token = time.monotonic(), tokens["access_token"]
                self.cache[account] = (when, token)
        return {"Origin": EXTENSION_ORIGIN, "Authorization": f"Bearer {token}"}


def worst_memory(tokens: Tokens, reviews: int, analyses: int, pages: int, limit_mb: int) -> None:
    """Pending documents' memory (decision of 2026-12-24): `reviews` scans of
    about limit_mb MB under review, their page previews, then `analyses` more
    analysed at once while the previews are asked again. The app container's
    peak is read on the host (cgroup memory.peak); the lab's MAX_PENDING_JOBS
    and MAX_PENDING_JOBS_PER_USER must allow reviews + analyses."""

    data = full_scan(pages, limit_mb * 1024 * 1024)
    print(f"    document : {pages} pages, {len(data) / 1024 / 1024:.1f} Mio")
    accounts = len(tokens.accounts)
    jobs: list[tuple[int, str]] = []
    jobs_lock = threading.Lock()

    def send(index: int) -> None:
        account = index % accounts
        answer = requests.post(
            f"{BASE_URL}{DOCS}", files={"file": ("scan.pdf", data)}, headers=tokens.headers(account), timeout=600
        )
        if answer.status_code != 202:
            check(f"document {index + 1} accepté", False, f"HTTP {answer.status_code} {answer.text[:200]}")
            return
        job_id = answer.json()["job_id"]
        while True:
            state = requests.get(f"{BASE_URL}{DOCS}/{job_id}", headers=tokens.headers(account), timeout=60)
            if state.status_code != 200 or state.json().get("state") != "analysing":
                break
            time.sleep(2)
        check(f"document {index + 1} en révision", state.status_code == 200, f"HTTP {state.status_code}")
        if state.status_code == 200:
            with jobs_lock:
                jobs.append((account, job_id))

    def previews() -> None:
        for account, job_id in list(jobs):
            for page in (0, pages - 1):
                url = f"{BASE_URL}{DOCS}/{job_id}/pages/{page}"
                shown = requests.get(url, headers=tokens.headers(account), timeout=120)
                if shown.status_code != 200:
                    check("aperçu", False, f"HTTP {shown.status_code}")

    started = time.monotonic()
    senders = [threading.Thread(target=send, args=(i,)) for i in range(reviews)]
    for thread in senders:
        thread.start()
    for thread in senders:
        thread.join()
    print(f"[phase] {len(jobs)} documents en révision, {time.monotonic() - started:.0f} s", flush=True)
    previews()
    print(f"[phase] aperçus vus, {time.monotonic() - started:.0f} s", flush=True)
    analysing = [threading.Thread(target=send, args=(reviews + i,)) for i in range(analyses)]
    for thread in analysing:
        thread.start()
    while any(thread.is_alive() for thread in analysing):
        previews()
    for thread in analysing:
        thread.join()
    print(f"[phase] {analyses} analyses de plus terminées, {time.monotonic() - started:.0f} s", flush=True)
    for account, job_id in jobs:
        requests.delete(f"{BASE_URL}{DOCS}/{job_id}", headers=tokens.headers(account), timeout=60)
    print(f"[phase] {len(jobs)} documents supprimés", flush=True)


def padded_pdf(megabytes: int) -> bytes:
    """A one-page text PDF of about `megabytes` MB (an incompressible attached
    file): large, yet analysed in a second."""
    doc = pymupdf.open()
    doc.new_page().insert_text((72, 72), f"Patient : {NAME}, compte rendu fictif.")
    doc.embfile_add("annexe.bin", os.urandom(megabytes * 1024 * 1024 - 64 * 1024))
    data: bytes = doc.tobytes()
    doc.close()
    return data


def at_the_cap(tokens: Tokens, megabytes: int) -> None:
    """MAX_PENDING_MB (decision of 2026-12-24), through the chain: documents of
    `megabytes` MB until the server refuses one; the refusal comes at the
    entrance (503, the clear message), and every review under way is intact."""
    data = padded_pdf(megabytes)
    accounts = len(tokens.accounts)
    reviews: list[tuple[int, str, int]] = []
    refused = None
    for index in range(40):
        account = index % accounts
        answer = upload(tokens.headers(account)["Authorization"][7:], data, "volumineux.pdf")
        if answer.status_code != 200:
            refused = answer
            break
        review = answer.json()
        reviews.append((account, review["job_id"], len(review["zones"])))
    check("Plafond atteint : refus", refused is not None and refused.status_code == 503, f"après {len(reviews)} documents")
    if refused is not None:
        detail = refused.json().get("detail", "")
        check("Plafond : message clair", "Réessayez dans quelques minutes" in detail, detail)
        check("Plafond : refusé à l'entrée, jamais analysé", "job_id" not in refused.json(), sorted(refused.json()))
    for account, job_id, zones in reviews:
        state = requests.get(f"{BASE_URL}{DOCS}/{job_id}", headers=tokens.headers(account), timeout=60)
        intact = state.status_code == 200 and len(state.json().get("zones", [])) == zones
        check("Plafond : révision en cours intacte", intact, f"HTTP {state.status_code}")
        requests.delete(f"{BASE_URL}{DOCS}/{job_id}", headers=tokens.headers(account), timeout=60)


def equity(tokens: Tokens, pages: int, other_pages: int) -> None:
    """Equity (decision of 2026-12-24), through the chain: agent 1 sends three
    scanned PDFs of `pages` pages, then agent 2 one of `other_pages`; their
    states are read as the extension does (?progress=1). Agent 1 never has
    two analyses running; agent 2's starts before agent 1's second one."""
    sent: list[tuple[int, str]] = []
    for account, count, size in ((0, 3, pages), (1, 1, other_pages)):
        for _ in range(count):
            answer = requests.post(
                f"{BASE_URL}{DOCS}",
                files={"file": ("scan.pdf", scanned_pdf(size))},
                headers=tokens.headers(account),
                timeout=120,
            )
            sent.append((account, answer.json()["job_id"]))
    started: dict[str, float] = {}
    running_most = 0
    begin = time.monotonic()
    while True:
        running = 0
        pending = 0
        for account, job_id in sent:
            state = requests.get(f"{BASE_URL}{DOCS}/{job_id}?progress=1", headers=tokens.headers(account), timeout=60)
            body = state.json()
            if body.get("state") != "analysing":
                started.setdefault(job_id, time.monotonic() - begin)
                continue
            pending += 1
            if not body["progress"]["queued"]:
                started.setdefault(job_id, time.monotonic() - begin)
                running += account == 0
        running_most = max(running_most, running)
        if not pending:
            break
        time.sleep(0.5)
    first = sorted(started[job_id] for account, job_id in sent if account == 0)
    other = started[sent[-1][1]]
    check("Équité : un seul document de l'agent 1 analysé à la fois", running_most <= 1, f"au plus {running_most}")
    check(
        "Équité : l'agent 2 commence avant le deuxième document de l'agent 1",
        other < first[1],
        f"agent 2 à {other:.1f} s, agent 1 à {', '.join(f'{t:.1f}' for t in first)} s",
    )
    for account, job_id in sent:
        requests.delete(f"{BASE_URL}{DOCS}/{job_id}", headers=tokens.headers(account), timeout=60)


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("mode", choices=["flow", "long", "terms", "concurrent", "memory", "equity", "cap"])
    parser.add_argument("--pages", type=int, default=20)
    parser.add_argument("--kind", choices=["scanned", "text", "image"], default="text")
    parser.add_argument("--other-pages", type=int, default=0, help="concurrent: the other agent's scanned pages")
    parser.add_argument("--reviews", type=int, default=20, help="memory: documents under review")
    parser.add_argument("--analyses", type=int, default=2, help="memory: analyses at once on top of them")
    parser.add_argument("--upload-mb", type=int, default=50, help="memory: MAX_UPLOAD_MB of the stack")
    parser.add_argument("--accounts", type=int, default=0, help="memory, equity: the first N accounts only (EXT-63)")
    parser.add_argument("--fragments", type=Path, help="file (mode 600) receiving the segments of every token used")
    args = parser.parse_args()
    accounts = read_accounts()
    print(f"Comptes : {accounts[0][0]}, {accounts[1][0]}")
    config = oidc.discovery()
    try:
        if args.accounts:
            accounts = accounts[: args.accounts]
        if args.mode in ("memory", "equity", "cap"):
            if args.mode == "memory":
                worst_memory(Tokens(config, accounts), args.reviews, args.analyses, args.pages, args.upload_mb)
            elif args.mode == "cap":
                at_the_cap(Tokens(config, accounts), args.upload_mb)
            else:
                equity(Tokens(config, accounts), args.pages, args.other_pages or 3)
            print(f"{len(FAILURES)} échec(s)")
            return 1 if FAILURES else 0
        _, tokens = oidc.sign_in(config, accounts[0][1], accounts[0][2])
        token = tokens["access_token"]
        if args.mode == "long":
            long_document(token, args.pages, args.kind)
        elif args.mode == "terms":
            flow_terms(token, login(accounts[0][1], accounts[0][2]))
        elif args.mode == "concurrent":
            _, other = oidc.sign_in(config, accounts[1][1], accounts[1][2])
            concurrent(token, other["access_token"], args.pages, args.other_pages)
        else:
            _, other = oidc.sign_in(config, accounts[1][1], accounts[1][2])
            session = login(accounts[0][1], accounts[0][2])
            other_session = login(accounts[1][1], accounts[1][2])
            access(token, other["access_token"], session)
            flow_pdf(token)
            flow_docx(token)
            flow_scanned(token)
            too_long(token, session)
            flow_photos(token, session)
            flow_image_photos(token, session)
            parity(token, session, other_session)
            flow_terms(token, session)
    finally:
        if args.fragments is not None:
            fd = os.open(args.fragments, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="ascii") as out:
                for used in oidc.USED_TOKENS:
                    for segment in used.split(".")[1:]:
                        if len(segment) >= 16:
                            out.write(segment[-40:] + "\n")
    print(f"{len(FAILURES)} échec(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

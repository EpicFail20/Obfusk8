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
Diagnostic of a PDF page read as an image (EXT-74, manual test of
2026-12-19), LAB ONLY: separates a reading problem (what the OCR reads, and
how sure it is) from a registration problem (where the zones land).

For each page of each PDF: the page decision (pdf_pages.scan_page), the
OCR's words with their confidence (the application's own rendering and
preparation), aggregated figures (words, mean confidence, share of words at
or above the confidence floor), then the application's own detection
(main._detect_pdf, real analyzer) and an overlay on the rendered page:
OCR word boxes in blue, detection zones in red, preview zones (display_rect,
on the preview rendering) in a second image. With --synthetic, the photos of
app/tests/synthetic_photos.py are generated first, and the values of the
invented letter are looked for in the OCR text and in the zones.

Runs in a throwaway container of the app image, against a throwaway
analyzer on a dedicated internal network (never the stack's), with tmpfs in
place of the working directory and of the audit log: nothing reaches the
stack's logs. Writes to OUT only. Synthetic documents only.

  docker network create --internal obfusk8-diag
  docker run -d --rm --name diag-analyzer --network obfusk8-diag --network-alias analyzer \\
    --memory 2g ghcr.io/epicfail20/obfusk8-presidio-analyzer:0.2.0-dev
  docker run --rm --network obfusk8-diag -e PRESIDIO_ANALYZER_URL=http://analyzer:3000 \\
    -v "$PWD/app/tests:/app/tests:ro" -v "$PWD/benchmarks:/bench:ro" -v "<out>:/out" [-v <pdfs>:/in:ro] \\
    -e PYTHONPATH=/app --tmpfs /data/tmp:uid=1000,gid=1000 --tmpfs /data/audit:uid=1000,gid=1000 \\
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev /bench/e2e/ocr_page_diagnostic.py \\
    [--synthetic] [/in/file.pdf ...]
"""

import json
import os
import re
import sys
import unicodedata
from pathlib import Path
from typing import Any

import pymupdf
import pytesseract
from PIL import ImageDraw

import main
import pdf_pages

OUT = Path(os.environ.get("DIAG_OUT", "/out"))
THEME = os.environ.get("DIAG_THEME", "")  # "" = no theme, else a theme of app/themes


def _fold(text: str) -> str:
    """Lower case, no accent, no space: to look for a value in an OCR text."""
    decomposed = unicodedata.normalize("NFD", text.lower())
    return re.sub(r"[\W_]+", "", "".join(c for c in decomposed if not unicodedata.combining(c)))


def ocr_words(page: Any) -> tuple[list[dict[str, Any]], float, Any]:
    """The OCR's words of a page, with confidence, as the application reads it
    (same rendering, same preparation, same Tesseract configuration)."""
    zoom = pdf_pages.ocr_zoom(page, main.MAX_IMAGE_PIXELS)
    image = pdf_pages.render_page(page, zoom, gray=True)
    prepared, scale = main._prepare_image_for_ocr(image, 1.0)
    data = pytesseract.image_to_data(
        prepared,
        lang=main.OCR_LANGUAGE,
        config=f"--psm {main.OCR_PSM}",
        output_type=pytesseract.Output.DICT,
        timeout=main.MAX_OCR_SECONDS,
    )
    words = [
        {
            "text": data["text"][i],
            "conf": float(data["conf"][i]),
            "box": [
                data["left"][i] / scale,
                data["top"][i] / scale,
                (data["left"][i] + data["width"][i]) / scale,
                (data["top"][i] + data["height"][i]) / scale,
            ],
        }
        for i in range(len(data["text"]))
        if data["text"][i].strip()
    ]
    return words, zoom, image


def figures(words: list[dict[str, Any]], floor: float) -> dict[str, Any]:
    confs = [w["conf"] for w in words if w["conf"] >= 0]
    return {
        "words": len(words),
        "mean_conf": round(sum(confs) / len(confs), 1) if confs else 0.0,
        "share_at_floor": round(sum(c >= floor for c in confs) / len(confs), 3) if confs else 0.0,
        "share_alpha_words": round(
            sum(bool(re.fullmatch(r"[^\W\d_]{2,}[.,;:]?", w["text"])) for w in words) / len(words), 3
        )
        if words
        else 0.0,
    }


def diagnose(path: Path, expected: dict[str, str] | None) -> list[dict[str, Any]]:
    raw = path.read_bytes()
    doc: Any = pymupdf.open(stream=raw, filetype="pdf")
    scans = [pdf_pages.scan_page(page) for page in doc]
    image_pages = frozenset(i for i, scan in enumerate(scans) if scan.image_page)
    theme = main.THEMES.get(THEME) if THEME else None
    detections, issues = main._detect_pdf(doc, theme=theme, image_pages=image_pages)
    report = []
    for index, page in enumerate(doc):
        entry: dict[str, Any] = {
            "file": path.name,
            "page": index + 1,
            "rotation": page.rotation,
            "rect": [round(v, 1) for v in page.rect],
            "image_page": scans[index].image_page,
        }
        zones = [d for d in detections if d["page"] == index]
        entry["zones"] = len(zones)
        entry["zone_types"] = sorted({d["entity_type"] for d in zones})
        if scans[index].image_page:
            words, zoom, _ = ocr_words(page)
            entry.update(figures(words, 60.0))
            text = " ".join(w["text"] for w in words)
            (OUT / f"{path.stem}-p{index + 1}-ocr.txt").write_text(
                "\n".join(f"{w['conf']:5.1f}  {w['text']}" for w in words), encoding="utf-8"
            )
            overlay = pdf_pages.render_page(page, zoom, gray=False)
            draw = ImageDraw.Draw(overlay)
            for w in words:
                draw.rectangle(w["box"], outline=(0, 90, 255), width=3)
            for d in zones:
                draw.rectangle([v * zoom for v in d["page_rect"]], outline=(255, 0, 0), width=6)
            overlay.thumbnail((1400, 1400))
            overlay.save(OUT / f"{path.stem}-p{index + 1}-overlay.png")
            preview = pdf_pages.render_page(page, main.PREVIEW_ZOOM, gray=False)
            draw = ImageDraw.Draw(preview)
            for d in zones:
                draw.rectangle(d["display_rect"], outline=(255, 0, 0), width=4)
            preview.thumbnail((1000, 1000))
            preview.save(OUT / f"{path.stem}-p{index + 1}-preview.png")
            # Zone sizes against the words' (registration: zones far smaller than words are suspect).
            heights = sorted(w["box"][3] - w["box"][1] for w in words)
            entry["median_word_height_px"] = round(heights[len(heights) // 2], 1) if heights else 0
            if expected is not None:
                folded = _fold(text)
                entry["values_read"] = {k: _fold(v) in folded for k, v in expected.items()}
        report.append(entry)
    entry_issues = {k: v for k, v in issues.items() if v}
    if entry_issues and report:
        report[0]["localization_issues"] = entry_issues
    return report


def main_() -> int:
    OUT.mkdir(parents=True, exist_ok=True)
    paths: list[tuple[Path, dict[str, str] | None]] = []
    args = sys.argv[1:]
    if "--synthetic" in args:
        args.remove("--synthetic")
        sys.path.insert(0, "/app")
        from tests import synthetic_photos as photos  # noqa: PLC0415 - /app on the path first

        sheet = photos.letter_image()
        for shot in photos.SHOTS:
            target = OUT / f"photo-{shot.name}.pdf"
            target.write_bytes(photos.photo_pdf(shot, sheet))
            paths.append((target, photos.SENSITIVE))
    paths += [(Path(arg), None) for arg in args]
    results = []
    for path, expected in paths:
        for entry in diagnose(path, expected):
            results.append(entry)
            print(json.dumps(entry, ensure_ascii=False))
    (OUT / "diagnostic.json").write_text(json.dumps(results, ensure_ascii=False, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main_())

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
Content check of a FINAL (redacted) document downloaded by the extension's
Documents tab (D-068, lot c): the masked values are no longer extractable,
the kept text still is; for a DOCX, the image is replaced; for a scanned PDF
(a file named *scan*.pdf, EXT-74, D-069), the pages carry no text layer and
an OCR of the result no longer reads the name. Synthetic files only
(tests/e2e/lab-documents.test.ts of the extension writes them).

Usage (throwaway container of the app image, which has PyMuPDF and python-docx):
  docker run --rm --network none -v ~/obfusk8-extension/build/e2e-out:/out:ro -v "$PWD:/repo:ro" \\
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev \\
    /repo/benchmarks/e2e/check_final_document.py /out/final.pdf /out/final.docx /out/final-scan.pdf
"""

import io
import sys
import zipfile
from pathlib import Path

import pymupdf
import pytesseract
from docx import Document as WordDocument
from PIL import Image

GONE = ("Camille Martin", "Camille", "zzq", "repere zzq leurre")
KEPT_PDF = ("Service fictif de consultation",)
KEPT_DOCX = ("Compte rendu fictif.",)
FAILURES: list[str] = []


def check(label: str, ok: bool, observed: object) -> None:
    print(f"[{'OK' if ok else 'ÉCHEC'}] {label} : {observed}")
    if not ok:
        FAILURES.append(label)


def check_pdf(path: Path) -> None:
    doc = pymupdf.open(path)
    try:
        text = "".join(page.get_text() for page in doc)
        metadata = {k: v for k, v in doc.metadata.items() if v and k != "format"}
    finally:
        doc.close()
    for value in GONE:
        check(f"PDF : « {value} » non extractible", value not in text, "absent" if value not in text else "PRÉSENT")
    for value in KEPT_PDF:
        check(f"PDF : « {value} » conservé", value in text, "présent" if value in text else "absent")
    check("PDF : métadonnées vidées", not metadata, metadata or "aucune")


def check_scanned_pdf(path: Path) -> None:
    doc = pymupdf.open(path)
    try:
        text = "".join(page.get_text() for page in doc)
        read = ""
        for page in doc:
            pix = page.get_pixmap(matrix=pymupdf.Matrix(300 / 72, 300 / 72), colorspace=pymupdf.csGRAY)
            image = Image.frombytes("L", (pix.width, pix.height), pix.samples)
            read += pytesseract.image_to_string(image, lang="fra", config="--psm 6")
    finally:
        doc.close()
    check("PDF numérisé : aucune couche de texte", text == "", "aucune" if not text else "PRÉSENTE")
    check("PDF numérisé : texte d'accompagnement toujours lisible (OCR)", "Service fictif" in read, "lu")
    for value in GONE[:2]:
        gone = value not in read
        check(f"PDF numérisé : « {value} » illisible (OCR)", gone, "absent" if gone else "PRÉSENT")


def check_docx(path: Path) -> None:
    raw = path.read_bytes()
    document = WordDocument(io.BytesIO(raw))
    text = "\n".join(p.text for p in document.paragraphs)
    for value in GONE[:2]:
        check(f"DOCX : « {value} » absent", value not in text, "absent" if value not in text else "PRÉSENT")
    for value in KEPT_DOCX:
        check(f"DOCX : « {value} » conservé", value in text, "présent" if value in text else "absent")
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        media = [name for name in archive.namelist() if name.startswith("word/media/")]
        blobs = [archive.read(name) for name in media]
    # The synthetic image is a uniform grey PNG (0x40, synthetic-files.ts); masked, it becomes black.
    extrema = [Image.open(io.BytesIO(blob)).convert("RGB").getextrema() for blob in blobs]
    black = bool(extrema) and all(e == ((0, 0), (0, 0), (0, 0)) for e in extrema)
    check("DOCX : image remplacée par un carré noir", black, extrema)


def main() -> int:
    for argument in sys.argv[1:]:
        path = Path(argument)
        if path.suffix == ".pdf" and "scan" in path.stem:
            check_scanned_pdf(path)
        elif path.suffix == ".pdf":
            check_pdf(path)
        elif path.suffix == ".docx":
            check_docx(path)
    print(f"{len(FAILURES)} échec(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

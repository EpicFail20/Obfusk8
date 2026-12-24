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
Renders the REAL review pages of the web interface (the HTML and JavaScript
main.py serves) for web_review_page.mjs, which runs them in Chromium:
  - review-docx.html: a DOCX with a detected name, a value the detection
    missed and a chart, with the term tool (ENABLE_MANUAL_TERMS, D-092);
  - review-pdf.html: a PDF page with a detected name (zones, drawn zones).
The analyzer is replaced by a function that finds "Camille Martin" only.
Synthetic values only.

Run in a throwaway container of the app image (see web_review_page.sh):
  python benchmarks/e2e/render_review_pages.py OUTDIR
"""

import io
import re
import sys
from pathlib import Path
from typing import Any, cast

import docx
import pymupdf

import main
from tests import docx_samples
from tests.doc_headers import doc_headers

NAME = "Camille Martin"
JOB = {"docx": "d" * 32, "pdf": "e" * 32}


class _Request:
    """What the document flow reads of a request: its headers (identity, origin)."""

    def __init__(self, headers: dict[str, str]) -> None:
        self.headers = headers


def _analyze(text: str, theme: Any = None, **kwargs: Any) -> list[dict[str, Any]]:
    return [
        {"entity_type": "PERSON", "start": m.start(), "end": m.end(), "score": 0.85} for m in re.finditer(NAME, text)
    ]


def _docx() -> bytes:
    document: Any = docx.Document()
    document.add_paragraph(f"Patient {NAME}, référence Kélorn Vexit.")
    document.add_paragraph(f"Rappel : KÉLORN VEXIT, vu par {NAME} (Kélorn Vexit).")
    docx_samples.add_chart(document, "Suivi Kélorn Vexit", ["A", "B"], [1, 2])
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def _pdf() -> bytes:
    doc: Any = pymupdf.open()  # type: ignore[no-untyped-call]
    doc.new_page().insert_text((72, 100), f"Patient {NAME}, dossier fictif.", fontsize=12)
    raw: bytes = doc.tobytes()
    doc.close()
    return raw


def main_() -> None:
    out = Path(sys.argv[1])
    main.ENABLE_MANUAL_TERMS = True
    main._analyze_text = _analyze  # type: ignore[assignment]
    request = cast(Any, _Request(doc_headers("id-fictif-alice")))
    for kind, raw in (("docx", _docx()), ("pdf", _pdf())):
        response = main._detect_document_sync(request, raw, f"f.{kind}", "", job_id=JOB[kind], render=True)
        (out / f"review-{kind}.html").write_bytes(bytes(response.body))
    print("pages rendues :", ", ".join(sorted(p.name for p in out.glob("review-*.html"))))


if __name__ == "__main__":
    main_()

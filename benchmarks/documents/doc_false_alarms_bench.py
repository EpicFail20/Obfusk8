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
False alarms of the DOCUMENT flow on long ordinary documents (D-091): how
many zones the reviewer has to uncheck per page, THROUGH THE FULL CHAIN.

The document holds NO sensitive value by construction: the trap prompts of
the EXT-46 corpus (given names that are also common words: "rose", "pierre",
"marie"...) and the secret benchmark's texts without secret (prose and code
that look like credentials). Every zone offered for review is therefore a
false alarm. 88 texts, 8 per page: a PDF of 11 pages and the same text as a
DOCX. Only counts and entity types are written, never the text.

Run it in a throwaway client container of the app image, like
doc_zones_snapshot.py (DOC_PACE seconds before each upload; jobs cancelled).
Prints one JSON line per format.
"""

import io
import json
import os
import sys
import time
from collections import Counter
from pathlib import Path

import docx
import pymupdf as fitz

HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent), str(HERE.parent / "quality")]
from build_ext46_corpus import build as ext46_corpus  # noqa: E402
from doc_zones_snapshot import FONT, pixel_zones, text_zones  # noqa: E402

from obfusk8_client import BASE_URL, cancel_job, follow_analysis, login  # noqa: E402

PACE = float(os.environ.get("DOC_PACE", "13"))
PER_PAGE = 8


def texts() -> list[str]:
    traps = [d["text"] for d in ext46_corpus() if d["kind"] == "piege"]
    plain = [json.loads(line)["text"] for line in (HERE.parent / "secret_detection" / "fp_corpus.jsonl").open()]
    return traps + plain


def make_pdf(items: list[str]) -> tuple[bytes, int]:
    doc = fitz.open()
    for start in range(0, len(items), PER_PAGE):
        page = doc.new_page()
        page.insert_font(fontname="dejavu", fontfile=FONT)
        page.insert_textbox(
            fitz.Rect(50, 50, page.rect.width - 50, page.rect.height - 50),
            "\n\n".join(items[start : start + PER_PAGE]),
            fontname="dejavu",
            fontsize=9,
        )
    pages = len(doc)
    return doc.tobytes(garbage=3, deflate=True), pages


def make_docx(items: list[str]) -> bytes:
    document = docx.Document()
    for item in items:
        document.add_paragraph(item)
    out = io.BytesIO()
    document.save(out)
    return out.getvalue()


def main() -> None:
    items = texts()
    pdf, pages = make_pdf(items)
    session = login()
    for name, data, parse in (("long.pdf", pdf, pixel_zones), ("long.docx", make_docx(items), text_zones)):
        time.sleep(PACE)
        response = follow_analysis(
            session,
            session.post(
                f"{BASE_URL}/api/detect", files={"file": (name, data)}, headers={"Origin": BASE_URL}, timeout=600
            ),
        )
        zones = parse(response.text) if response.status_code == 200 else []
        types = Counter(t for zone in zones for t in zone["types"].split(", ") if t)
        print(
            json.dumps(
                {
                    "format": name.rsplit(".", 1)[1],
                    "http": response.status_code,
                    "textes": len(items),
                    "pages_pdf": pages,
                    "fausses_alertes": len(zones),
                    "par_page": round(len(zones) / pages, 2),
                    "types": dict(types),
                },
                ensure_ascii=False,
            )
        )
        time.sleep(PACE)
        cancel_job(session, response.text)


if __name__ == "__main__":
    main()

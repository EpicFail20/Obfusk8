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
Memory not given back (decision of 2026-12-24): the app process kept 618 MB
after every document was deleted. The cause: MuPDF's store of decoded images,
filled by the previews of the document thread and never hit again (every
preview reopens its document). It is emptied after each piece of work.
"""

import asyncio
import gc
import io

import pymupdf
from PIL import Image

import main

PAGES = 6


def _scan() -> bytes:
    """A colour scan at 300 dpi: every page decodes to 26 MB."""
    noise = Image.effect_noise((2480, 3508), 24).convert("RGB")
    doc = pymupdf.open()
    for _ in range(PAGES):
        buffer = io.BytesIO()
        noise.save(buffer, format="JPEG", quality=80)
        doc.new_page(width=595, height=842).insert_image(pymupdf.Rect(0, 0, 595, 842), stream=buffer.getvalue())
    data: bytes = doc.tobytes()
    doc.close()
    return data


def _rss_mb() -> float:
    gc.collect()
    with open("/proc/self/status", encoding="ascii") as status:
        return next(int(line.split()[1]) for line in status if line.startswith("VmRSS")) / 1024


def _preview(raw: bytes, page: int) -> bytes:
    doc = pymupdf.open(stream=raw, filetype="pdf")
    try:
        png: bytes = doc[page].get_pixmap(matrix=pymupdf.Matrix(main.PREVIEW_ZOOM, main.PREVIEW_ZOOM)).tobytes("png")
        return png
    finally:
        doc.close()


def test_les_apercus_ne_gardent_pas_les_images_decodees() -> None:
    raw = _scan()

    async def previews() -> None:
        for page in range(PAGES):
            await main._run_document_work(_preview, raw, page)

    asyncio.run(previews())  # the first round warms up the allocator
    before = _rss_mb()
    for _ in range(3):
        asyncio.run(previews())
    assert _rss_mb() - before < 40, "decoded pages kept after the previews (6 pages of 26 MB)"

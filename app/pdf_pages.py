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
PDF pages read as images (EXT-74, D-069) and the cost of a PDF (EXT-75).

EXT-74: a PDF was analyzed through its extracted text only. A scanned page
(an image, no text) gave no detection at all, silently, and a "searchable"
scan (an invisible text layer, written by the scanner's own OCR, over the
image) was analyzed through a layer nobody sees and nobody checked. Decision
D-069, page by page:

- a page **without exploitable text**, or **mostly covered by images**, is an
  image page: rendered at PDF_OCR_DPI, read by the existing OCR
  (main._run_ocr), analyzed by the same function as any text; at
  finalization its zones are burnt into the pixels of that rendering and the
  page is rebuilt as that single image, without any text layer, annotation or
  link (`rasterize_page`);
- the other pages keep the text path; the images they carry (stamps,
  patient labels) are not read: they are counted and shown to the reviewer.

The page decision is made once, at detection, and stored in the job:
finalization applies it as is (a page is never rendered without its
treatment).

EXT-75: one document occupies the single document thread for its whole
analysis. Its cost is estimated before any analysis, in characters: the
characters of the text pages plus PDF_OCR_PAGE_COST_CHARS per image page;
main refuses a PDF whose cost exceeds MAX_PDF_ANALYSIS_CHARS.
"""

import io
import math
from dataclasses import dataclass
from typing import Any

import pymupdf
from PIL import Image, ImageDraw

# Resolution of an image page, for the OCR and for the rebuilt page: the
# usual resolution of a scanner. Measured (2026-12-19, app image, 1 CPU): an
# A4 page of 30 lines rendered in 0.08 s and read in 2.0 s by Tesseract, all
# 30 occurrences of the name found.
PDF_OCR_DPI = 300

# Below this many letters and digits, a page has no exploitable text: a scan
# carries none, or only a scanner's stamp ("Page 1/3", a fax header, about 15
# characters). A real text page carries hundreds.
PDF_MIN_TEXT_CHARS = 20

# Share of the page area covered by images beyond which the page is read as
# an image, even when it carries text: a "searchable" scan (the image fills
# the page, the scanner's text layer is invisible) or a page that is mostly a
# photo or a scanned insert. Its text layer cannot be checked against what
# the reader sees; the pixels can.
PDF_IMAGE_PAGE_COVERAGE = 0.5

# Quality of the JPEG of a rebuilt page: a scan is a photograph. A zone is
# drawn in pure black before the encoding, so the encoding never brings back
# what it covered (measured: the darkest-zone check of the tests).
_REBUILT_PAGE_JPEG_QUALITY = 85

# Pixels burnt beyond each zone, on every side, at the rendering's
# resolution (one pixel at 300 dpi: 0.24 pt). A zone the reviewer sees must
# be wholly black in the result at any rendering scale: the JPEG and the
# resampling of the rebuilt page grey its edge by about a pixel. Observed on
# the documents API bench (2026-12-19, D-071): a zone whose edge fell exactly
# on the burnt area's edge kept an edge row of gray 52 to 57 when rendered at
# 2x (95.2 % black instead of 98 %).
_BURN_MARGIN_PX = 1


@dataclass(frozen=True)
class PageScan:
    """What the detection needs to know of a page before reading it."""

    text_chars: int  # characters of its extracted text (cost, EXT-75)
    image_page: bool  # read as an image (EXT-74)
    images: int  # image placements on the page (signalled on a text page)
    image_share: float = 0.0  # share of the page covered by images, at most 1 (cost of their reading, lot 3)


# Passe finale, lot 3 (D-045 point 28): an image placed in a text page whose
# displayed region is smaller than this in either direction (page units: 20 pt,
# 7 mm) is a bullet, an icon or a rule: not read, still signalled to the
# reviewer. A patient label or a stamp is far larger.
MIN_READ_IMAGE_PT = 20.0


def image_regions(page: Any) -> tuple[list[Any], int]:
    """The regions where a text page DISPLAYS its images (placement, crop and
    rotation applied: what the reader sees), clipped to the page, and the
    number of placements too small to be read (MIN_READ_IMAGE_PT)."""
    regions = []
    small = 0
    for info in page.get_image_info():
        box = pymupdf.Rect(info["bbox"]) & page.rect  # type: ignore[no-untyped-call]
        if box.is_empty:
            continue
        if box.width < MIN_READ_IMAGE_PT or box.height < MIN_READ_IMAGE_PT:
            small += 1
            continue
        regions.append(box)
    return regions, small


def render_regions(page: Any, zoom: float, regions: list[Any]) -> tuple[Image.Image, list[Image.Image]]:
    """The page rendered in grayscale at `zoom` with ONLY `regions` visible
    (the rest white): the OCR reads the images, never the text layer, and its
    word boxes stay in the page's pixels. Also returns each region's crop
    (to tell a blank image from an unreadable one)."""
    full = render_page(page, zoom, gray=True)
    canvas = Image.new("L", full.size, 255)
    crops = []
    for region in regions:
        box = pixel_box([region.x0, region.y0, region.x1, region.y1], zoom, full.width, full.height)
        if box is None:
            continue
        crop = full.crop(box)
        canvas.paste(crop, box[:2])
        crops.append(crop)
    return canvas, crops


def _exploitable_chars(text: str) -> int:
    # U+FFFD and NUL are what PyMuPDF extracts for glyphs without a Unicode
    # mapping (EXT-35): they are no readable text.
    return sum(1 for char in text if char.isalnum())


def scan_page(page: Any) -> PageScan:
    """Classifies a page (EXT-74): image page or text page, and its images.
    Reads only the text layer and the image placements, never decodes pixels."""
    text: str = page.get_text()
    area = page.rect.get_area()
    infos: list[dict[str, Any]] = page.get_image_info()
    covered = 0.0
    for info in infos:
        box = pymupdf.Rect(info["bbox"]) & page.rect  # type: ignore[no-untyped-call]
        if not box.is_empty:
            # Overlapping images are counted twice: the error can only send
            # a page to the image path, the safer one.
            covered += box.get_area()
    image_page = _exploitable_chars(text) < PDF_MIN_TEXT_CHARS or (
        area > 0 and covered / area >= PDF_IMAGE_PAGE_COVERAGE
    )
    share = min(1.0, covered / area) if area > 0 else 0.0
    return PageScan(text_chars=len(text), image_page=image_page, images=len(infos), image_share=share)


def analysis_cost(scans: list[PageScan], ocr_page_cost: int) -> int:
    """Estimated cost of a PDF's analysis, in characters (EXT-75): the text of
    its text pages, plus `ocr_page_cost` per image page; since lot 3 the images
    of a text page are read too: their share of the page's OCR cost."""
    return sum(
        ocr_page_cost if scan.image_page else scan.text_chars + round(ocr_page_cost * scan.image_share)
        for scan in scans
    )


def ocr_zoom(page: Any, max_pixels: int) -> float:
    """Rendering zoom of an image page: PDF_OCR_DPI, reduced so that the
    rendering never exceeds `max_pixels` (MAX_IMAGE_PIXELS, an A3 page at
    300 dpi stays far below it)."""
    zoom = PDF_OCR_DPI / 72
    area = page.rect.get_area()
    if area > 0 and area * zoom * zoom > max_pixels:
        zoom = math.sqrt(max_pixels / area)
    return zoom


def render_page(page: Any, zoom: float, gray: bool) -> Image.Image:
    """The page as the reader sees it (rotation included), as a PIL image."""
    colorspace = pymupdf.csGRAY if gray else pymupdf.csRGB
    matrix = pymupdf.Matrix(zoom, zoom)  # type: ignore[no-untyped-call]
    pix = page.get_pixmap(matrix=matrix, colorspace=colorspace, alpha=False)
    return Image.frombytes("L" if gray else "RGB", (pix.width, pix.height), pix.samples)


def pixel_box(rect: list[float], zoom: float, width: int, height: int) -> tuple[int, int, int, int] | None:
    """A rectangle in page units as a pixel box of a rendering at `zoom`,
    rounded outward (never smaller than what it must cover), clipped to the
    image; None when nothing of it lies on the image."""
    x0 = max(0, math.floor(rect[0] * zoom))
    y0 = max(0, math.floor(rect[1] * zoom))
    x1 = min(width, math.ceil(rect[2] * zoom))
    y1 = min(height, math.ceil(rect[3] * zoom))
    if x1 <= x0 or y1 <= y0:
        return None
    return x0, y0, x1, y1


def rasterize_page(page: Any, rect_groups: list[list[list[float]]], zoom: float) -> list[int]:
    """Rebuilds an image page (EXT-74): renders it at `zoom`, burns the
    rectangles of every group (page units) into the pixels in black, wipes
    everything the page held (text, images, vector graphics, annotations,
    form fields, links) and puts back the rendering as its only content.
    Returns, per group, the number of rectangles burnt (a rectangle off the
    page burns nothing). The page keeps its visible size and orientation."""
    image = render_page(page, zoom, gray=False)
    draw = ImageDraw.Draw(image)
    burnt = []
    for rects in rect_groups:
        count = 0
        for rect in rects:
            box = pixel_box(rect, zoom, image.width, image.height)
            if box is None:
                continue
            # PIL's rectangle includes its right and bottom edges (clipped by PIL to the image).
            margin = _BURN_MARGIN_PX
            draw.rectangle((box[0] - margin, box[1] - margin, box[2] - 1 + margin, box[3] - 1 + margin), fill=(0, 0, 0))
            count += 1
        burnt.append(count)
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=_REBUILT_PAGE_JPEG_QUALITY)

    visible = pymupdf.Rect(0, 0, page.rect.width, page.rect.height)  # type: ignore[no-untyped-call]
    for widget in list(page.widgets()):
        page.delete_widget(widget)
    while page.first_annot is not None:
        page.delete_annot(page.first_annot)
    for link in page.get_links():
        page.delete_link(link)
    page.add_redact_annot(page.rect)
    # The redaction constants exist at run time but not in PyMuPDF's stubs.
    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_REMOVE,  # type: ignore[attr-defined]
        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_TOUCHED,  # type: ignore[attr-defined]
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,  # type: ignore[attr-defined]
    )
    # The rendering already shows the page turned: the rebuilt page is
    # upright, with the visible size.
    page.set_rotation(0)
    page.set_mediabox(visible)
    page.insert_image(page.rect, stream=buffer.getvalue())
    return burnt


def page_list(indexes: list[int]) -> str:
    """Page numbers as the reader counts them (from 1), consecutive numbers
    joined into a range by an en dash, ranges separated by commas."""
    numbers = sorted({index + 1 for index in indexes})
    parts: list[str] = []
    start = previous = numbers[0] if numbers else 0
    for number in [*numbers[1:], None]:
        if number is not None and number == previous + 1:
            previous = number
            continue
        parts.append(str(start) if start == previous else f"{start}\u2013{previous}")
        if number is not None:
            start = previous = number
    return ", ".join(parts) if numbers else ""

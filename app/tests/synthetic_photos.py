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
Synthetic photos of an invented letter, saved as PDFs (manual test of
2026-12-19, EXT-74): a letter printed then photographed with a phone. The
earlier test photo (a sheet pasted flat on a dark table) was far easier than
a real one; these add what a phone adds: a coloured and textured table, the
sheet turned and seen in perspective, uneven light, blur, sensor noise, JPEG,
and the EXIF orientation of a phone that stores its pixels sideways.

Pillow and PyMuPDF only (both in the app image): no numpy, no OpenCV.
Fictitious values only, built here (the card number's check digit is
computed, never written as a literal).

Used by app/tests/test_pdf_photos.py and benchmarks/e2e/ocr_page_diagnostic.py.
"""

import io
import math
import random
import zlib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pymupdf
from PIL import Image, ImageChops, ImageDraw, ImageFilter, ImageFont

FONT_DIR = Path("/usr/share/fonts/truetype/dejavu")

NAME = "Zélie Fictivon"
STREET = "12 rue des Glycines"
CITY = "35000 Rennes"
LETTER_DATE = "3 mars 2026"
BIRTH_DATE = "14/07/1961"
APPOINTMENT_DATE = "17 avril 2026"
DOCTOR = "Armand Testelin"


def luhn_complete(digits: str) -> str:
    """`digits` followed by its Luhn check digit (computed: never a literal card number)."""
    total = 0
    for i, char in enumerate(reversed(digits)):
        value = int(char) * (2 if i % 2 == 0 else 1)
        total += value - 9 if value > 9 else value
    return digits + str((10 - total % 10) % 10)


def card_number() -> str:
    raw = luhn_complete("497010123456789")
    return " ".join(raw[i : i + 4] for i in range(0, 16, 4))


CARD = card_number()

# The values the letter carries and the final file must no longer show.
SENSITIVE = {
    "PERSON": NAME,
    "STREET": STREET,
    "CITY": CITY,
    "BIRTH_DATE": BIRTH_DATE,
    "APPOINTMENT_DATE": APPOINTMENT_DATE,
    "CARD": CARD,
}


def letter_lines() -> list[tuple[str, bool]]:
    """(line, bold) of the invented letter."""
    return [
        ("Centre hospitalier fictif des Essais", True),
        ("Service de cardiologie", False),
        ("", False),
        (f"Rennes, le {LETTER_DATE}", False),
        ("", False),
        (f"Madame {NAME}", True),
        (STREET, False),
        (CITY, False),
        ("", False),
        (f"Objet : votre rendez-vous du {APPOINTMENT_DATE}", True),
        ("", False),
        ("Madame,", False),
        ("Nous vous confirmons votre rendez-vous de consultation", False),
        (f"le {APPOINTMENT_DATE} à 10 h 30, au premier étage.", False),
        (f"Patiente née le {BIRTH_DATE}, dossier fictif 2026-00417.", False),
        ("Merci de vous munir de votre carte de mutuelle", False),
        (f"numéro {CARD} et de vos derniers examens.", False),
        ("", False),
        ("Veuillez agréer, Madame, nos salutations distinguées.", False),
        ("", False),
        (f"Docteur {DOCTOR}", False),
    ]


def letter_image(dpi: int = 200) -> Image.Image:
    """The printed letter: an A4 sheet at `dpi`, 12-point serif text."""
    width, height = round(8.27 * dpi), round(11.69 * dpi)
    sheet = Image.new("RGB", (width, height), (252, 252, 250))
    draw = ImageDraw.Draw(sheet)
    size = round(12 * dpi / 72)
    regular = ImageFont.truetype(str(FONT_DIR / "DejaVuSerif.ttf"), size)
    bold = ImageFont.truetype(str(FONT_DIR / "DejaVuSerif-Bold.ttf"), size)
    margin, y = round(dpi * 0.9), round(dpi * 0.9)
    for line, is_bold in letter_lines():
        draw.text((margin, y), line, font=bold if is_bold else regular, fill=(25, 25, 30))
        y += round(size * 1.7)
    return sheet


def _solve(matrix: list[list[float]], vector: list[float]) -> list[float]:
    """Gaussian elimination with partial pivoting (8x8: the perspective coefficients)."""
    n = len(vector)
    rows = [[*row, value] for row, value in zip(matrix, vector, strict=True)]
    for col in range(n):
        pivot = max(range(col, n), key=lambda r: abs(rows[r][col]))
        rows[col], rows[pivot] = rows[pivot], rows[col]
        for r in range(n):
            if r != col:
                factor = rows[r][col] / rows[col][col]
                rows[r] = [a - factor * b for a, b in zip(rows[r], rows[col], strict=True)]
    return [rows[i][n] / rows[i][i] for i in range(n)]


def perspective_coefficients(target: list[tuple[float, float]], source: list[tuple[float, float]]) -> list[float]:
    """Coefficients of Image.transform(PERSPECTIVE) sending each `target`
    corner (output pixels) to its `source` corner (input pixels)."""
    matrix: list[list[float]] = []
    vector: list[float] = []
    for (x, y), (u, v) in zip(target, source, strict=True):
        matrix.append([x, y, 1, 0, 0, 0, -u * x, -u * y])
        matrix.append([0, 0, 0, x, y, 1, -v * x, -v * y])
        vector += [u, v]
    return _solve(matrix, vector)


@dataclass(frozen=True)
class Shot:
    """How the phone took the photo."""

    name: str
    turn: float = 0.0  # degrees, counter-clockwise, the sheet on the table
    keystone: float = 0.0  # share of the top edge lost to the perspective
    table: tuple[int, int, int] = (150, 110, 70)  # wood
    light: float = 0.0  # 0 = even; 0.5 = the far corner at half the light
    blur: float = 0.8
    noise: float = 0.06
    quality: int = 82
    exif_sideways: bool = False  # pixels stored turned, EXIF orientation 6
    pdf_honours_exif: bool = True  # the converter turns the page back (/Rotate)
    a4_page: bool = True  # printed to an A4 page with margins, else page = photo
    resolution: tuple[int, int] = (3000, 4000)
    seed: int = 0  # draw of the sensor noise (several draws of one shot)
    extra: dict[str, Any] = field(default_factory=dict)


SHOTS = [
    Shot("droite"),
    Shot("tournee-7", turn=7.0),
    Shot("perspective", keystone=0.12, turn=-3.0),
    Shot("fond-colore", table=(40, 90, 160), turn=2.0, keystone=0.05),
    Shot("ombre", light=0.55, turn=-2.0),
    Shot("exif-respecte", exif_sideways=True, pdf_honours_exif=True, turn=1.5),
    Shot("exif-ignore", exif_sideways=True, pdf_honours_exif=False, turn=1.5),
    Shot("page-photo", a4_page=False, turn=4.0, keystone=0.06),
    Shot("illisible", blur=7.0, noise=0.3, quality=25, resolution=(900, 1200), turn=5.0),
]


def _table(size: tuple[int, int], color: tuple[int, int, int]) -> Image.Image:
    """A table top: the colour with grain stripes."""
    table = Image.new("RGB", size, color)
    draw = ImageDraw.Draw(table)
    for i in range(0, size[1], 9):
        shade = 18 if (i // 9) % 3 == 0 else -10
        draw.line([(0, i), (size[0], i + 40)], fill=tuple(max(0, min(255, c + shade)) for c in color), width=4)
    return table.filter(ImageFilter.GaussianBlur(3))


def _noise(size: tuple[int, int], key: str) -> Image.Image:
    """Sensor noise, the same for the same key: a seeded tile of gaussian
    gray levels repeated over the photo (Image.effect_noise cannot be seeded:
    the result depended on the photos made before in the same process)."""
    tile_size = 257  # odd: the repetition does not line up with the text's lines
    draw = random.Random(zlib.crc32(key.encode()))  # noqa: S311 # nosec B311
    tile = Image.frombytes(
        "L",
        (tile_size, tile_size),
        bytes(max(0, min(255, round(draw.gauss(128, 40)))) for _ in range(tile_size * tile_size)),
    )
    noise = Image.new("L", size)
    for x in range(0, size[0], tile_size):
        for y in range(0, size[1], tile_size):
            noise.paste(tile, (x, y))
    return noise


def photograph(shot: Shot, sheet: Image.Image | None = None) -> Image.Image:
    """The photo as the phone saw it (upright, before any EXIF storage)."""
    width, height = shot.resolution
    sheet = sheet if sheet is not None else letter_image()
    # The sheet fills about 80 % of the frame's height, as a hand-held shot.
    scale = 0.8 * height / sheet.height
    sw, sh = sheet.width * scale, sheet.height * scale
    cx, cy = width / 2, height / 2
    inset = shot.keystone * sw / 2
    corners = [(-sw / 2 + inset, -sh / 2), (sw / 2 - inset, -sh / 2), (sw / 2, sh / 2), (-sw / 2, sh / 2)]
    angle = math.radians(shot.turn)
    turned = [
        (cx + x * math.cos(angle) + y * math.sin(angle), cy - x * math.sin(angle) + y * math.cos(angle))
        for x, y in corners
    ]
    source = [
        (0.0, 0.0),
        (float(sheet.width), 0.0),
        (float(sheet.width), float(sheet.height)),
        (0.0, float(sheet.height)),
    ]
    coefficients = perspective_coefficients(turned, source)
    warped = sheet.transform((width, height), Image.Transform.PERSPECTIVE, coefficients, Image.Resampling.BICUBIC)
    mask = Image.new("L", sheet.size, 255).transform(
        (width, height), Image.Transform.PERSPECTIVE, coefficients, Image.Resampling.BILINEAR
    )
    photo = _table((width, height), shot.table)
    photo.paste(warped, (0, 0), mask)
    if shot.light > 0:
        gradient = Image.linear_gradient("L").rotate(35, expand=False).resize((width, height))
        low = round(255 * (1 - shot.light))
        gradient = gradient.point(lambda v: 255 - (255 - low) * v // 255)
        photo = ImageChops.multiply(photo, Image.merge("RGB", [gradient] * 3))
    if shot.noise > 0:
        noise = _noise((width, height), f"{shot.name}/{shot.seed}").convert("RGB")
        photo = Image.blend(photo, noise, shot.noise)
    if shot.blur > 0:
        photo = photo.filter(ImageFilter.GaussianBlur(shot.blur))
    return photo


def jpeg(photo: Image.Image, shot: Shot) -> bytes:
    """The JPEG the phone writes: sideways pixels with EXIF orientation 6 when
    `exif_sideways` (the viewer turns them back 90 degrees clockwise)."""
    buffer = io.BytesIO()
    if shot.exif_sideways:
        exif = Image.Exif()
        exif[0x0112] = 6
        photo.rotate(90, expand=True).save(buffer, format="JPEG", quality=shot.quality, exif=exif)
    else:
        photo.save(buffer, format="JPEG", quality=shot.quality)
    return buffer.getvalue()


A4 = (595.0, 842.0)


def photo_pdf(shot: Shot, sheet: Image.Image | None = None) -> bytes:
    """The photo "saved as PDF": printed to an A4 page with margins (the image
    fitted and centred), or a page of the photo's own size. A converter that
    honours the EXIF orientation keeps the sideways pixels and turns the page
    (/Rotate 90); one that ignores it shows the letter sideways."""
    data = jpeg(photograph(shot, sheet), shot)
    stored = Image.open(io.BytesIO(data)).size
    turned = shot.exif_sideways and shot.pdf_honours_exif
    doc: Any = pymupdf.open()
    if shot.a4_page:
        # Page laid out as the reader will see it; a turned page is built
        # sideways and turned back by /Rotate.
        page_w, page_h = (A4[1], A4[0]) if turned else A4
        margin = 28.0
        fit = min((page_w - 2 * margin) / stored[0], (page_h - 2 * margin) / stored[1])
        w, h = stored[0] * fit, stored[1] * fit
        page = doc.new_page(width=page_w, height=page_h)
        x0, y0 = (page_w - w) / 2, (page_h - h) / 2
        page.insert_image(pymupdf.Rect(x0, y0, x0 + w, y0 + h), stream=data)
    else:
        page = doc.new_page(width=stored[0] * 0.24, height=stored[1] * 0.24)
        page.insert_image(page.rect, stream=data)
    if turned:
        page.set_rotation(90)
    out: bytes = doc.tobytes()
    doc.close()
    return out

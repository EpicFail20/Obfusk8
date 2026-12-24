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
Reading of a PDF page rendered as an image, made safe for photos (manual
test of 2026-12-19, EXT-74, D-071).

A letter photographed with a phone and saved as a PDF was read as noise: the
review showed tiny zones scattered over the page, some on nothing, and the
name, address, dates and card number went out in clear, without any warning.
Diagnosed on synthetic photos (benchmarks/e2e/ocr_page_diagnostic.py): the
zones land where the OCR's words are (no registration error); the OCR reads
noise when the letter is sideways or upside down in the page (a phone
stores its pixels turned and a converter that ignores the EXIF orientation
leaves them so: 227 "words", mean confidence 40, no value read), reads some
values wrongly when the sheet is turned (7 degrees: the street lost), and
reads nothing at all when the photo is blurred, without any refusal.

Measured on synthetic photos and scans (D-071, two draws of sensor noise),
what is kept here:

- the first reading is the plain grayscale one (as before); orientation and
  deskew are candidates, kept only when their mean confidence is higher, so
  that no step can make a page that read well read worse;
- orientation: only when the first reading is insufficient, Tesseract's
  orientation detection proposes a quarter turn. Never applied blindly: on a
  blurred page it proposed 180 degrees and the turned reading lost all six
  values the plain one had;
- deskew: the angle of the lines of words the OCR read (insensitive to the
  table's grain, which fooled a projection profile), corrected from
  DESKEW_MIN_DEGREES;
- a second, independent reading of the same geometry, after an adaptive
  threshold, ALWAYS, and the words of both readings analyzed (their union).
  Confidence measures what is read, not what is missing: under a strong
  shadow the plain reading skipped the dark side of the sheet and still
  passed the thresholds (81.3 and 86 %, the card number lost); the
  thresholded reading read it. Neither replaces the other: the threshold
  alone LOST values on blur and noise (blur 4: name and card lost);
  measured, the union lost no value where either reading of the right
  geometry read it. An illumination correction in grayscale (division by
  the blurred background) read worse than both: not kept;
- refusal: a page whose better reading is under OCR_MIN_MEAN_CONFIDENCE or
  OCR_MIN_RECOGNIZED_SHARE is refused by the caller, unless it is blank.

Residual risk (stated, not measured away): a value misread the same way by
both readings (a digit of a card number) passes the thresholds; the reviewer
is warned that a scanned page is read by OCR and must be checked.

Every word box is brought back to the pixels of the rendering the caller
gave, rounded outward: the zones, the preview and the burning are unchanged.
"""

import math
import statistics
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from PIL import Image, ImageChops, ImageFilter, ImageStat

# A word, as main._run_ocr returns it: text, left, top, width, height,
# block_num, par_num, line_num, conf (Tesseract's confidence, 0 to 100).
Word = dict[str, Any]

# Refusal thresholds (D-071), measured on 25 synthetic pages: every page
# whose six sensitive values were all read had a mean confidence of 80.9 or
# more and 82 % or more of its words at OCR_WORD_CONFIDENCE or more; every
# page that lost a value was under 78 and 79 % (or read no word at all). The
# thresholds sit between, on the side of refusing: a refused page costs a new
# photo, a page read wrongly leaks in silence (CLAUDE.md §0.1).
OCR_MIN_MEAN_CONFIDENCE = 80.0
OCR_WORD_CONFIDENCE = 60.0
OCR_MIN_RECOGNIZED_SHARE = 0.80

# Deskew from this angle of the lines of words. Measured: from 1.9 degrees on
# a correction raised the confidence; under 1.5 it never did, and each
# correction costs a second reading (about 1.5 s for an A4 page). Beyond
# DESKEW_MAX_DEGREES the estimate is not a page's skew (a perspective, a
# table of figures): not followed.
DESKEW_MIN_DEGREES = 1.5
DESKEW_MAX_DEGREES = 20.0
# Lines of words needed to estimate the skew, words a line needs, and
# characters a word needs (a lone letter or a speck is no part of a line).
_SKEW_MIN_LINES = 3
_SKEW_MIN_WORDS = 3
_SKEW_MIN_WORD_CHARS = 2

# Adaptive threshold: a pixel is ink when it is darker than the mean of its
# neighbourhood by more than _THRESHOLD_OFFSET levels. Radius for a 300 dpi
# rendering: about a line of 12-point text (50 px), so that a letter's
# inside does not count as background.
_THRESHOLD_RADIUS = 20
_THRESHOLD_OFFSET = 12

# A blank page (a blank back of a scanned sheet) is no unreadable page. Its
# rendering is almost uniform: standard deviation of the gray levels under
# this value, and no word read. Measured: a blank page saved as JPEG 3.0,
# the emptiest synthetic page with text (seven short lines) 18.3, every
# photo over 49 (the table around the sheet).
BLANK_MAX_STDDEV = 8.0

Ocr = Callable[[Image.Image], list[Word]]
Orientation = Callable[[Image.Image], int]


@dataclass(frozen=True)
class Reading:
    """The kept reading of a page: words in the caller's pixels, its figures,
    and the steps tried (for the logs: names and angles, never text)."""

    words: list[Word]
    mean_confidence: float
    recognized_share: float
    steps: tuple[str, ...]

    @property
    def sufficient(self) -> bool:
        return self.mean_confidence >= OCR_MIN_MEAN_CONFIDENCE and self.recognized_share >= OCR_MIN_RECOGNIZED_SHARE


def figures(words: list[Word]) -> tuple[float, float]:
    """Mean confidence of the words, and share at OCR_WORD_CONFIDENCE or more.
    No word: (0, 0), an insufficient reading."""
    confidences = [float(word["conf"]) for word in words if float(word["conf"]) >= 0]
    if not confidences:
        return 0.0, 0.0
    recognized = sum(1 for value in confidences if value >= OCR_WORD_CONFIDENCE)
    return statistics.fmean(confidences), recognized / len(confidences)


def line_skew(words: list[Word]) -> float:
    """Median slope of the lines of words, in degrees (positive: the lines go
    down to the right). 0 when too few lines to tell."""
    lines: dict[tuple[int, int, int], list[Word]] = {}
    for word in words:
        if float(word["conf"]) >= OCR_WORD_CONFIDENCE and len(str(word["text"]).strip()) >= _SKEW_MIN_WORD_CHARS:
            lines.setdefault((word["block_num"], word["par_num"], word["line_num"]), []).append(word)
    angles = []
    for line in lines.values():
        if len(line) < _SKEW_MIN_WORDS:
            continue
        xs = [word["left"] + word["width"] / 2 for word in line]
        ys = [word["top"] + word["height"] for word in line]  # baseline side
        mean_x, mean_y = statistics.fmean(xs), statistics.fmean(ys)
        spread = sum((x - mean_x) ** 2 for x in xs)
        if spread > 0:
            slope = sum((x - mean_x) * (y - mean_y) for x, y in zip(xs, ys, strict=True)) / spread
            angles.append(math.degrees(math.atan(slope)))
    return statistics.median(angles) if len(angles) >= _SKEW_MIN_LINES else 0.0


def adaptive_threshold(gray: Image.Image) -> Image.Image:
    """Black ink on white: a pixel darker than its neighbourhood's mean by more
    than _THRESHOLD_OFFSET. Evens out a shadow across the sheet."""
    darker = ImageChops.subtract(gray.filter(ImageFilter.BoxBlur(_THRESHOLD_RADIUS)), gray)
    return darker.point(lambda value: 0 if value > _THRESHOLD_OFFSET else 255)


def is_blank(gray: Image.Image) -> bool:
    return float(ImageStat.Stat(gray).stddev[0]) < BLANK_MAX_STDDEV


AffineMatrix = tuple[float, float, float, float, float, float]


def rotation_matrix(size: tuple[int, int], angle: float) -> AffineMatrix:
    """The matrix Pillow's Image.rotate(angle, expand=True) uses: it sends a
    point of the ROTATED image back to the original image (same computation
    as Pillow's, quarter turns included; checked by the tests)."""
    width, height = size
    radians = -math.radians(angle % 360.0)
    a, b = round(math.cos(radians), 15), round(math.sin(radians), 15)
    d, e = round(-math.sin(radians), 15), round(math.cos(radians), 15)
    cx, cy = width / 2.0, height / 2.0
    c = a * -cx + b * -cy + cx
    f = d * -cx + e * -cy + cy
    xs, ys = [], []
    for x, y in ((0, 0), (width, 0), (width, height), (0, height)):
        xs.append(a * x + b * y + c)
        ys.append(d * x + e * y + f)
    new_width = math.ceil(max(xs)) - math.floor(min(xs))
    new_height = math.ceil(max(ys)) - math.floor(min(ys))
    tx, ty = -(new_width - width) / 2.0, -(new_height - height) / 2.0
    return a, b, a * tx + b * ty + c, d, e, d * tx + e * ty + f


def rotate(image: Image.Image, angle: float) -> Image.Image:
    """The image turned `angle` degrees counter-clockwise, grown to hold it
    whole, the corners filled in white (paper)."""
    return image.rotate(angle, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=255)


def map_words(words: list[Word], matrices: list[AffineMatrix], size: tuple[int, int]) -> list[Word]:
    """Word boxes of a turned image brought back to the original one: each
    corner through the matrices (last rotation first), the box made of the
    extreme corners, rounded outward, clipped to the original image. A box
    of a slanted word grows a little: never smaller than the word."""
    out = []
    for word in words:
        left, top = word["left"], word["top"]
        right, bottom = left + word["width"], top + word["height"]
        points = [(left, top), (right, top), (right, bottom), (left, bottom)]
        for a, b, c, d, e, f in reversed(matrices):
            points = [(a * x + b * y + c, d * x + e * y + f) for x, y in points]
        x0 = max(0, math.floor(min(x for x, _ in points)))
        y0 = max(0, math.floor(min(y for _, y in points)))
        x1 = min(size[0], math.ceil(max(x for x, _ in points)))
        y1 = min(size[1], math.ceil(max(y for _, y in points)))
        if x1 <= x0 or y1 <= y0:
            continue  # wholly in a corner added by the rotation: nothing of the page
        out.append({**word, "left": x0, "top": y0, "width": x1 - x0, "height": y1 - y0})
    return out


@dataclass
class _Candidate:
    image: Image.Image  # the image as read (turned), before any threshold
    matrices: list[AffineMatrix]
    words: list[Word]
    mean: float
    share: float


# Block numbers of the second reading start here: its lines never merge with
# the first reading's in the rebuilt text (main._build_ocr_text).
_SECOND_READING_BLOCKS = 100_000


def read_page(gray: Image.Image, ocr: Ocr, orientation: Orientation) -> Reading:
    """Reads a page's rendering (grayscale) as measured (module docstring):
    plain reading, orientation when it is insufficient, deskew, then a second
    reading of the kept geometry after an adaptive threshold. Returns the
    words of both readings, in `gray`'s pixels, and the figures of the better
    one."""
    steps: list[str] = []

    def candidate(image: Image.Image, matrices: list[AffineMatrix], thresholded: bool = False) -> _Candidate:
        words = ocr(adaptive_threshold(image) if thresholded else image)
        mean, share = figures(words)
        return _Candidate(image, matrices, words, mean, share)

    best = candidate(gray, [])
    if not Reading(best.words, best.mean, best.share, ()).sufficient:
        turn = orientation(gray)
        if turn in (90, 180, 270):
            # Tesseract's "rotate": degrees clockwise that put the page
            # upright; Pillow turns counter-clockwise.
            turned = candidate(rotate(gray, -turn), [rotation_matrix(gray.size, -turn)])
            kept = turned.mean > best.mean
            steps.append(f"orientation {turn}{'' if kept else ' rejected'}")
            best = turned if kept else best
    skew = line_skew(best.words)
    if DESKEW_MIN_DEGREES <= abs(skew) <= DESKEW_MAX_DEGREES:
        straight = candidate(rotate(best.image, skew), [*best.matrices, rotation_matrix(best.image.size, skew)])
        kept = straight.mean > best.mean
        steps.append(f"deskew {skew:.1f}{'' if kept else ' rejected'}")
        best = straight if kept else best
    second = candidate(best.image, best.matrices, thresholded=True)
    if second.mean > best.mean:
        steps.append("threshold reads better")
    second_words = [{**word, "block_num": _SECOND_READING_BLOCKS + int(word["block_num"])} for word in second.words]
    words = best.words + second_words
    if best.matrices:
        words = map_words(words, best.matrices, gray.size)
    better = max((best, second), key=lambda c: (c.mean, c.share))
    return Reading(words, better.mean, better.share, tuple(steps))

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
Synthetic PDFs for the manual test of D-069 (docs/archives/comptes-rendus/phase-documents-report.md
§6): a scanned PDF, a photo saved as a PDF, a "searchable" PDF whose
invisible text layer is moved away from the pixels, and a PDF too long to be
analyzed in time. Fictitious values only ("Camille Martin"), built here.
D-071: photos of an invented letter (app/tests/synthetic_photos.py, values
"Zélie Fictivon", her address, dates and card number): sideways in the page,
under a strong shadow, and unreadable (refused).

Usage (throwaway container of the app image, which has PyMuPDF and Pillow):
  mkdir -p ~/obfusk8-test-manuel && docker run --rm --network none -u "$(id -u)" \\
    -v ~/obfusk8-test-manuel:/out -v "$PWD:/repo:ro" -w /repo --entrypoint python \\
    ghcr.io/epicfail20/obfusk8-app:0.2.0-dev benchmarks/e2e/make_manual_test_files.py /out
"""

import io
import sys
from pathlib import Path

import pymupdf
from PIL import Image, ImageFilter

sys.path.insert(0, str(Path(__file__).resolve().parent))
from e2e_documents_api import NAME, photos, scanned_pdf, searchable_pdf


def photo_pdf() -> bytes:
    """A photo of a sheet on a dark table, slightly blurred, saved as a PDF
    whose page has the photo's proportions."""
    page_image = Image.open(
        io.BytesIO(pymupdf.open(stream=scanned_pdf(1), filetype="pdf")[0].get_pixmap().tobytes("png"))
    )
    photo = Image.new("RGB", (1600, 1200), (90, 80, 70))
    photo.paste(page_image.convert("RGB").resize((760, 1075)), (420, 60))
    noise = Image.effect_noise((1600, 1200), 12).convert("RGB")
    photo = Image.blend(photo, noise, 0.08).filter(ImageFilter.GaussianBlur(0.8))
    buffer = io.BytesIO()
    photo.save(buffer, format="JPEG", quality=80)
    doc = pymupdf.open()
    page = doc.new_page(width=800, height=600)
    page.insert_image(page.rect, stream=buffer.getvalue())
    data: bytes = doc.tobytes()
    doc.close()
    return data


def main() -> int:
    out = Path(sys.argv[1] if len(sys.argv) > 1 else ".")
    files = {
        "1-numerise-2-pages.pdf": scanned_pdf(2),
        "2-photo-enregistree-en-pdf.pdf": photo_pdf(),
        "3-avec-recherche-calque-decale.pdf": searchable_pdf(40.0),
        # 14 scanned pages: 14 x 4 500 > 60 000 (MAX_PDF_ANALYSIS_CHARS, D-079).
        "4-trop-long-14-pages-numerisees.pdf": scanned_pdf(14),
        "5-photo-lettre-couchee.pdf": photos.photo_pdf(
            photos.Shot("exif-ignore", exif_sideways=True, pdf_honours_exif=False, turn=1.5)
        ),
        "6-photo-lettre-ombre-forte.pdf": photos.photo_pdf(photos.Shot("ombre-forte", light=0.8, turn=-2.0, seed=1)),
        "7-photo-illisible.pdf": photos.photo_pdf(
            photos.Shot("illisible", blur=7.0, noise=0.3, quality=25, resolution=(900, 1200))
        ),
    }
    for name, data in files.items():
        (out / name).write_bytes(data)
        print(f"{name} : {len(data) // 1024} Kio")
    print(f"Nom fictif présent dans les fichiers 1 à 4 : {NAME}")
    print(f"Valeurs fictives des photos 5 à 7 : {', '.join(photos.SENSITIVE.values())}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

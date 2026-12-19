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
Synthetic PDFs for the manual test of D-069 (docs/phase-documents-report.md
§6): a scanned PDF, a photo saved as a PDF, a "searchable" PDF whose
invisible text layer is moved away from the pixels, and a PDF too long to be
analyzed in time. Fictitious values only ("Camille Martin"), built here.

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
from e2e_documents_api import NAME, scanned_pdf, searchable_pdf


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
        # 11 scanned pages: 11 x 4 500 > 45 000 (MAX_PDF_ANALYSIS_CHARS).
        "4-trop-long-11-pages-numerisees.pdf": scanned_pdf(11),
    }
    for name, data in files.items():
        (out / name).write_bytes(data)
        print(f"{name} : {len(data) // 1024} Kio")
    print(f"Nom fictif présent dans chaque fichier : {NAME}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

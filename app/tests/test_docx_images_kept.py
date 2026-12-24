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
EXT-94: a picture that the document displays stays in the final DOCX, wherever
it sits (inline, anchored, table, headers and footers, old VML picture):
kept as is when not masked, a black square when masked. Only a picture that
nothing displays (a relation without any drawing, like the extension's
synthetic DOCX) is removed, since D-082 (commit 04e5d14), and it is no longer
offered for review.
"""

import io
import uuid
import zipfile
from collections.abc import Callable
from typing import Any

import pymupdf
import pytest
from docx import Document
from docx.oxml import parse_xml
from docx.shared import Inches

import main

RED = (255, 0, 0)
BLACK = (0, 0, 0)
WP = "http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
VML = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:v="urn:schemas-microsoft-com:vml" '
    'xmlns:r="http://schemas.openxmlformats.org/officeDocument/2006/relationships" '
    'xmlns:o="urn:schemas-microsoft-com:office:office"'
)


def _png() -> bytes:
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
    pix.set_rect(pix.irect, RED)
    return pix.tobytes("png")


def _body(document: Any) -> None:
    document.add_picture(io.BytesIO(_png()), width=Inches(1))


def _table(document: Any) -> None:
    cell = document.add_table(1, 1).cell(0, 0)
    cell.paragraphs[0].add_run().add_picture(io.BytesIO(_png()), width=Inches(1))


def _header(document: Any) -> None:
    document.sections[0].header.paragraphs[0].add_run().add_picture(io.BytesIO(_png()), width=Inches(1))


def _first_page_header(document: Any) -> None:
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.first_page_header.paragraphs[0].add_run().add_picture(io.BytesIO(_png()), width=Inches(1))


def _even_footer(document: Any) -> None:
    document.settings.odd_and_even_pages_header_footer = True
    run = document.sections[0].even_page_footer.paragraphs[0].add_run()
    run.add_picture(io.BytesIO(_png()), width=Inches(1))


def _anchored(document: Any) -> None:
    """The inline drawing turned into a floating one (wp:anchor), as Word writes it."""
    inline = document.add_paragraph().add_run().add_picture(io.BytesIO(_png()), width=Inches(1))._inline
    anchor = parse_xml(
        f'<wp:anchor xmlns:wp="{WP}" distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="1" '
        'behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1"><wp:simplePos x="0" y="0"/>'
        '<wp:positionH relativeFrom="column"><wp:posOffset>0</wp:posOffset></wp:positionH>'
        '<wp:positionV relativeFrom="paragraph"><wp:posOffset>0</wp:posOffset></wp:positionV></wp:anchor>'
    )
    for child in list(inline):
        if child.tag == f"{{{WP}}}docPr":
            anchor.append(parse_xml(f'<wp:wrapSquare xmlns:wp="{WP}" wrapText="bothSides"/>'))
        anchor.append(child)
    inline.getparent().replace(inline, anchor)


def _vml(document: Any) -> None:
    rid, _ = document.part.get_or_add_image(io.BytesIO(_png()))
    picture = f'<w:pict><v:shape style="width:72pt;height:72pt"><v:imagedata r:id="{rid}"/></v:shape></w:pict>'
    document.add_paragraph()._p.append(parse_xml(f"<w:r {VML}>{picture}</w:r>"))


def _vml_relid(document: Any) -> None:
    """Old Word files name the picture of a VML shape by o:relid, not r:id."""
    rid, _ = document.part.get_or_add_image(io.BytesIO(_png()))
    picture = f'<w:pict><v:shape style="width:72pt;height:72pt"><v:imagedata o:relid="{rid}"/></v:shape></w:pict>'
    document.add_paragraph()._p.append(parse_xml(f"<w:r {VML}>{picture}</w:r>"))


PLACES: dict[str, Callable[[Any], None]] = {
    "en ligne": _body,
    "tableau": _table,
    "en-tête": _header,
    "en-tête de première page": _first_page_header,
    "pied de page pair": _even_footer,
    "ancrée": _anchored,
    "image VML": _vml,
    "image VML o:relid": _vml_relid,
}


def _docx(place: Callable[[Any], None]) -> bytes:
    document = Document()
    document.add_paragraph("Compte rendu fictif.")
    place(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _final_media(raw: bytes, masked: bool) -> list[tuple[int, int, int]]:
    """The colours of the final file's pictures, after the review offered them."""
    parts = main._collect_docx_image_parts(Document(io.BytesIO(raw)))
    assert len(parts) == 1, "the displayed picture is not offered for review"
    chosen = {str(parts[0].partname)} if masked else set()
    job = {"raw_docx": raw, "detections": [], "theme": ""}
    _, path, _ = main._finalize_docx_job(job, uuid.uuid4().hex, set(), chosen)
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
        names = [n for n in archive.namelist() if n.startswith("word/media/")]
        return [pymupdf.Pixmap(archive.read(n)).pixel(0, 0)[:3] for n in names]


@pytest.mark.parametrize("place", PLACES)
def test_image_affichee_conservee_si_non_masquee(place: str) -> None:
    assert _final_media(_docx(PLACES[place]), masked=False) == [RED]


@pytest.mark.parametrize("place", PLACES)
def test_image_affichee_masquee_en_carre_noir(place: str) -> None:
    assert _final_media(_docx(PLACES[place]), masked=True) == [BLACK]


def _orphan(document: Any) -> None:
    """A picture related to the document but drawn nowhere (the extension's synthetic DOCX), of
    another colour: python-docx would reuse the relation of an identical picture."""
    pix = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
    pix.set_rect(pix.irect, (0, 0, 255))
    document.part.get_or_add_image(io.BytesIO(pix.tobytes("png")))


def test_image_non_affichee_ni_proposee_ni_gardee_et_signalee() -> None:
    raw = _docx(_orphan)
    document = Document(io.BytesIO(raw))
    assert main._collect_docx_image_parts(document) == []
    assert main._undisplayed_docx_images(document) == 1
    data = main._docx_review_data([], [], [], document, [])
    assert data["images"] == [] and data["hidden_images"] == 1
    page = main._build_docx_images_review_section(document, main._undisplayed_docx_images(document))
    assert main.STRINGS["docx_hidden_images_note"].format(count=1) in page
    job = {"raw_docx": raw, "detections": [], "theme": ""}
    _, path, _ = main._finalize_docx_job(job, uuid.uuid4().hex, set(), set())
    with zipfile.ZipFile(io.BytesIO(path.read_bytes())) as archive:
        assert not [n for n in archive.namelist() if n.startswith("word/media/")]


def test_image_affichee_et_orpheline_ensemble() -> None:
    def both(document: Any) -> None:
        _body(document)
        _orphan(document)

    document = Document(io.BytesIO(_docx(both)))
    assert len(main._collect_docx_image_parts(document)) == 1
    assert main._undisplayed_docx_images(document) == 1
    assert main._docx_review_data([], [], [], document, [])["hidden_images"] == 1


@pytest.mark.parametrize("place", PLACES)
def test_aucune_image_affichee_signalee_comme_cachee(place: str) -> None:
    document = Document(io.BytesIO(_docx(PLACES[place])))
    assert main._undisplayed_docx_images(document) == 0
    section = main._build_docx_images_review_section(document, main._undisplayed_docx_images(document))
    assert main.STRINGS["docx_hidden_images_note"].split("{")[0] not in section

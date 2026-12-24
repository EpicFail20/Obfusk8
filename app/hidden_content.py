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
Hidden content of the FINAL documents (passe finale, EXT-81 to EXT-84, D-082):
what the reviewer could not see must not leave with the file. Observed on
2026-12-21 with a canary word in every place a PDF or a DOCX can hide one:
attachments, notes, bookmarks, form values (even when masked by the
reviewer), document properties, embedded objects, cropped images... were all
still in the "anonymized" file.

Principle: ALLOW LISTS (what a page needs to be displayed is kept, any other
key or relation goes), never a list of known leaks.
 - PDF: annotations and fields become ordinary page content (bake), so that
   the redactions reach them; a page that still hides something (layer
   switched off, invisible or covered text, text off the page, cropped image)
   is rebuilt as an image: only what it shows remains.
 - DOCX: wrappers that python-docx does not look into are unwrapped before
   the detection AND the finalization; at the finalization, the relations,
   properties and attributes that carry no visible content are removed.
"""

from __future__ import annotations

import io
import re
import zlib
from collections.abc import Iterator
from typing import Any, cast

import pymupdf
from docx.document import Document as WordDocument
from docx.opc.part import Part, XmlPart
from docx.oxml import parse_xml
from docx.oxml.ns import qn
from docx.text.paragraph import Paragraph
from lxml import etree  # type: ignore[import-untyped]
from PIL import Image

# --------------------------------------------------------------------- PDF

_CATALOG_KEYS = frozenset({"Type", "Pages", "Version", "Lang"})
_PAGE_KEYS = frozenset(
    {"Type", "Parent", "MediaBox", "CropBox", "Rotate", "UserUnit", "Contents", "Resources", "Group"}
)
_INVISIBLE_RENDER_MODE = 3
# Rounding of the producers, in points: under it, an image is not "cropped".
_CROP_TOLERANCE_PT = 1.5
# Share of a text span under an opaque shape from which it counts as covered.
_COVERED_SHARE = 0.8
# EXT-85 (D-091): text the reader cannot see although it is drawn — in the
# colour of the background, or nearly (very light grey on white). Contrast
# ratio (WCAG formula) between the lightest and the darkest pixel of a span,
# in a rendering of the page: white on white is 1.0, #F2F2F2 on white 1.12,
# #CCCCCC on white (a light but readable watermark) 1.6, black on white 21.
_FAINT_CONTRAST = 1.5
_FAINT_ZOOM = 2.0
_ACTUAL_TEXT = re.compile(rb"/(?:ActualText|Alt|E)\s*(?:\((?:\\.|[^\\()])*\)|<[0-9A-Fa-f\s]*>)", re.DOTALL)


def bake_pdf(doc: Any) -> None:
    """Annotations and form fields become page content: a redaction does not
    reach a field's value (observed: masked by the reviewer, still in the
    file). Same appearance, same positions as the preview."""
    doc.bake(annots=True, widgets=True)


def _share_inside(inner: Any, outer: Any) -> float:
    common = pymupdf.Rect(inner) & outer  # type: ignore[no-untyped-call]
    area = inner.width * inner.height
    return float(common.width * common.height / area) if area > 0 and not common.is_empty else 0.0


def _luminance(value: int) -> float:
    channel = value / 255
    return channel / 12.92 if channel <= 0.04045 else ((channel + 0.055) / 1.055) ** 2.4  # noqa: PLR2004 - sRGB


def _faint_text(page: Any, spans: list[dict[str, Any]]) -> bool:
    """A span with visible characters whose rendered box has (almost) no
    contrast: its text is drawn in the colour of what is under it."""
    visible = [s for s in spans if any(chr(c[0]).strip() for c in s["chars"])]
    if not visible:
        return False
    zoom = pymupdf.Matrix(_FAINT_ZOOM, _FAINT_ZOOM)  # type: ignore[no-untyped-call]
    pixmap = page.get_pixmap(matrix=zoom, colorspace=pymupdf.csGRAY, alpha=False)
    image = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples)
    for span in visible:
        box = (pymupdf.Rect(span["bbox"]) & page.rect) * zoom  # type: ignore[no-untyped-call]
        if box.is_empty or box.width < 1 or box.height < 1:
            continue
        extrema = image.crop((int(box.x0), int(box.y0), int(box.x1) + 1, int(box.y1) + 1)).getextrema()
        darkest, lightest = cast(tuple[int, int], extrema)  # one band ("L"): (min, max)
        if (_luminance(lightest) + 0.05) / (_luminance(darkest) + 0.05) < _FAINT_CONTRAST:
            return True
    return False


def _hides_text(page: Any) -> bool:
    spans = page.get_texttrace()
    if any(s["type"] == _INVISIBLE_RENDER_MODE or s["opacity"] == 0 for s in spans):
        return True
    covers = [
        (d["seqno"], pymupdf.Rect(d["rect"]))  # type: ignore[no-untyped-call]
        for d in page.get_drawings()
        if d.get("fill") is not None and d.get("fill_opacity") == 1 and all(i[0] == "re" for i in d["items"])
    ]
    covers += [
        (n, pymupdf.Rect(box))  # type: ignore[no-untyped-call]
        for n, (kind, box) in enumerate(page.get_bboxlog())
        if kind == "fill-image"
    ]
    for span in spans:
        box = pymupdf.Rect(span["bbox"])  # type: ignore[no-untyped-call]
        if _share_inside(box, page.rect) == 0 and any(chr(c[0]).strip() for c in span["chars"]):
            return True
        if any(seq > span["seqno"] and _share_inside(box, rect) >= _COVERED_SHARE for seq, rect in covers):
            return True
    return _faint_text(page, spans)


def _crops_image(page: Any) -> bool:
    t = _CROP_TOLERANCE_PT
    boxes = [pymupdf.Rect(i["bbox"]) for i in page.get_image_info()]  # type: ignore[no-untyped-call]
    if not boxes:
        return False
    frames = [page.rect] + [
        pymupdf.Rect(d["scissor"])  # type: ignore[no-untyped-call]
        for d in page.get_drawings(extended=True)
        if d["type"] == "clip"
    ]
    for box in boxes:
        for frame in frames:
            grown = pymupdf.Rect(frame.x0 - t, frame.y0 - t, frame.x1 + t, frame.y1 + t)  # type: ignore[no-untyped-call]
            if not (box & frame).is_empty and not grown.contains(box):  # type: ignore[no-untyped-call]
                return True
    return False


def _optional_content(doc: Any, page: Any) -> bool:
    if page.get_oc_items():
        return True
    xrefs = [x[0] for x in page.get_xobjects()] + [i[0] for i in page.get_images(full=True)]
    return any(doc.xref_get_key(x, "OC")[0] != "null" for x in xrefs)


def pdf_pages_hiding_content(doc: Any) -> set[int]:
    """The pages holding something their display does not show."""
    layer_off = any(not ocg["on"] for ocg in doc.get_ocgs().values())
    return {
        number
        for number, page in enumerate(doc)
        if (layer_off and _optional_content(doc, page)) or _hides_text(page) or _crops_image(page)
    }


def strip_jpeg(data: bytes) -> bytes:
    """The JPEG without EXIF, XMP, IPTC and comments, its pixels untouched
    (no new compression). JFIF, ICC and Adobe segments are kept: colours."""
    if data[:2] != b"\xff\xd8":
        return data
    out, pos = bytearray(b"\xff\xd8"), 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:  # noqa: PLR2004 - marker prefix
        marker = data[pos + 1]
        if marker == 0xDA:  # noqa: PLR2004 - start of scan: the rest is pixels
            break
        end = pos + 2 + int.from_bytes(data[pos + 2 : pos + 4], "big")
        if marker in (0xE0, 0xE2, 0xEE) or not (0xE0 <= marker <= 0xEF or marker == 0xFE):  # noqa: PLR2004
            out += data[pos:end]
        pos = end
    return bytes(out + data[pos:])


_JP2_SIGNATURE = b"\x00\x00\x00\x0cjP  \r\n\x87\n"
_J2K_START = b"\xff\x4f\xff\x51"  # SOC, SIZ: a raw codestream
# Boxes a JP2 file needs to be displayed (ISO/IEC 15444-1, annex I); any other
# top-level box (XML, UUID, UUID info, intellectual property...) goes.
_JP2_KEPT_BOXES = frozenset({b"jP  ", b"ftyp", b"jp2h", b"jp2c"})


def strip_j2k(data: bytes) -> bytes:
    """A JPEG 2000 codestream without the comments (COM, 0xFF64) of its main
    header; every other marker segment kept, the tiles untouched."""
    if not data.startswith(_J2K_START):
        return data
    out, pos = bytearray(data[:2]), 2
    while pos + 4 <= len(data) and data[pos] == 0xFF:  # noqa: PLR2004 - marker prefix
        marker = data[pos + 1]
        if marker == 0x90:  # noqa: PLR2004 - start of tile: the rest is image data
            break
        end = pos + 2 + int.from_bytes(data[pos + 2 : pos + 4], "big")
        if marker != 0x64:  # noqa: PLR2004 - COM
            out += data[pos:end]
        pos = end
    return bytes(out + data[pos:])


def strip_jp2(data: bytes) -> bytes:
    """A JP2 file with only the boxes its display needs (EXT-85, D-091), its
    codestream without comments; a raw codestream without comments."""
    if data.startswith(_J2K_START):
        return strip_j2k(data)
    if not data.startswith(_JP2_SIGNATURE):
        return data
    out, pos = bytearray(), 0
    while pos + 8 <= len(data):
        length, kind, header = int.from_bytes(data[pos : pos + 4], "big"), data[pos + 4 : pos + 8], 8
        if length == 1:
            length, header = int.from_bytes(data[pos + 8 : pos + 16], "big"), 16
        end = len(data) if length == 0 else pos + length
        if kind == b"jp2c":
            body = strip_j2k(data[pos + header : end])
            out += (8 + len(body)).to_bytes(4, "big") + kind + body
        elif kind in _JP2_KEPT_BOXES:
            out += data[pos:end]
        pos = end
    return bytes(out)


def _strip_pdf_jpx(doc: Any, xref: int) -> None:
    """A JPXDecode image of a PDF: its metadata boxes and comments removed (EXT-85)."""
    if re.findall(r"/(\w+)", doc.xref_get_key(xref, "Filter")[1]) != ["JPXDecode"]:
        return
    raw = doc.xref_stream_raw(xref)
    clean = strip_jp2(raw)
    if clean != raw:
        doc.update_stream(xref, clean, new=1, compress=0)
        doc.xref_set_key(xref, "Filter", "/JPXDecode")


def _strip_pdf_jpeg(doc: Any, xref: int) -> None:
    names = re.findall(r"/(\w+)", doc.xref_get_key(xref, "Filter")[1])
    raw = doc.xref_stream_raw(xref)
    if names == ["FlateDecode", "DCTDecode"]:
        raw = zlib.decompress(raw)
    elif names != ["DCTDecode"]:
        return
    clean = strip_jpeg(raw)
    if clean == raw:
        return
    parms = doc.xref_get_key(xref, "DecodeParms")
    doc.update_stream(xref, clean, new=1, compress=0)
    doc.xref_set_key(xref, "Filter", "/DCTDecode")
    if parms[0] != "null" and len(names) > 1:
        doc.xref_set_key(xref, "DecodeParms", "null")


def strip_pdf(doc: Any) -> None:
    """After the redactions, before saving with garbage=4 (which purges what
    is no longer referenced): keeps of the catalog and of the pages only what
    their display needs."""
    for ocg in doc.get_ocgs():
        doc.xref_set_key(ocg, "Name", "()")  # a layer's name; every layer left is displayed
    catalog = doc.pdf_catalog()
    for key in set(doc.xref_get_keys(catalog)) - _CATALOG_KEYS:
        doc.xref_set_key(catalog, key, "null")
    for page in doc:
        for key in set(doc.xref_get_keys(page.xref)) - _PAGE_KEYS:
            doc.xref_set_key(page.xref, key, "null")
    for xref in range(1, doc.xref_length()):
        for key in set(doc.xref_get_keys(xref)) & {"Metadata", "PieceInfo", "LastModified", "ActualText", "Alt"}:
            doc.xref_set_key(xref, key, "null")
        if not doc.xref_is_stream(xref):
            continue
        subtype = doc.xref_get_key(xref, "Subtype")[1]
        if subtype == "/Image":
            _strip_pdf_jpeg(doc, xref)
            _strip_pdf_jpx(doc, xref)
        elif subtype in ("/Form", "null"):
            stream = doc.xref_stream(xref)
            if stream and b"BDC" in stream and (clean := _ACTUAL_TEXT.sub(b"", stream)) != stream:
                doc.update_stream(xref, clean)


# -------------------------------------------------------------------- DOCX

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
# Old Word files name a VML shape's picture by o:relid instead of r:id (EXT-94).
_O_RELID = "{urn:schemas-microsoft-com:office:office}relid"
_MC = "{http://schemas.openxmlformats.org/markup-compatibility/2006}"
_VML = "{urn:schemas-microsoft-com:vml}"
_OFFICE = "{urn:schemas-microsoft-com:office:office}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
_WRAPPERS = tuple(_W + n for n in ("smartTag", "customXml", "dir", "bdo", "sdtContent"))
# Fields whose code holds no data and whose result Word recomputes (page numbers, table of contents).
_SAFE_FIELD = re.compile(r"\s*(?:PAGE|NUMPAGES|SECTIONPAGES|SECTION|SEQ|TOC|PAGEREF|REF\s+_)\b[^@]*$", re.IGNORECASE)
# Relations a displayed document needs (last segment of their type); any other is dropped.
_KEPT_RELATIONS = frozenset(
    [
        "styles",
        "numbering",
        "settings",
        "fontTable",
        "theme",
        "header",
        "footer",
        "footnotes",
        "endnotes",
        "image",
        "chart",
        "chartEx",
        "chartUserShapes",
        "chartStyle",
        "chartColorStyle",
        "diagramData",
        "diagramLayout",
        "diagramQuickStyle",
        "diagramColors",
        "diagramDrawing",
        "officeDocument",
        "core-properties",
    ]
)
_SRC_RECT_UNIT = 100_000


def _unwrap(element: Any) -> None:
    parent = element.getparent()
    if parent is None:
        return
    index = parent.index(element)
    for child in list(element):
        parent.insert(index, child)
        index += 1
    parent.remove(element)


def _remove(element: Any) -> None:
    parent = element.getparent()
    if parent is not None:
        parent.remove(element)


def _flatten_fields(root: Any) -> None:
    """Field codes (mail addresses, file paths, merged data) removed, their
    displayed result kept as text; page numbers and contents stay fields."""
    for simple in list(root.iter(_W + "fldSimple")):
        if not _SAFE_FIELD.match(simple.get(_W + "instr", "")):
            _unwrap(simple)
    stack: list[tuple[list[Any], list[str]]] = []
    for element in list(root.iter(_W + "fldChar", _W + "instrText")):
        kind = element.get(_W + "fldCharType")
        if kind == "begin":
            stack.append(([], []))
        if not stack:
            _remove(element)
            continue
        stack[-1][0].append(element)
        if element.tag == _W + "instrText":
            stack[-1][1].append(element.text or "")
        if kind == "end":
            elements, code = stack.pop()
            if not _SAFE_FIELD.match("".join(code)):
                for item in elements:
                    _remove(item)
    for elements, _code in stack:
        for item in elements:
            _remove(item)


def hidden_style_ids(document: WordDocument) -> frozenset[str]:
    """Styles that hide their text (w:vanish), inherited ones included."""
    own: dict[str, bool | None] = {}
    parent: dict[str, str] = {}
    for style in document.styles.element.iter(_W + "style"):
        name = style.get(_W + "styleId", "")
        properties = style.find(_W + "rPr")
        own[name] = _vanish(properties)
        based = style.find(_W + "basedOn")
        if based is not None:
            parent[name] = based.get(_W + "val", "")
    hidden = set()
    for name in own:
        current, steps = name, 0
        while own.get(current) is None and current in parent and steps < len(own):
            current, steps = parent[current], steps + 1
        if own.get(current):
            hidden.add(name)
    return frozenset(hidden)


def _vanish(properties: Any) -> bool | None:
    mark = properties.find(_W + "vanish") if properties is not None else None
    return None if mark is None else mark.get(_W + "val", "true") not in ("0", "false", "off")


def _remove_hidden_runs(root: Any, hidden_styles: frozenset[str]) -> None:
    """Text formatted as hidden: Word does not display it, the review page
    showed it as ordinary text and the final file kept it hidden."""
    for run in list(root.iter(_W + "r")):
        properties = run.find(_W + "rPr")
        state = _vanish(properties)
        if state is None and hidden_styles:
            style = properties.find(_W + "rStyle") if properties is not None else None
            paragraph = next(run.iterancestors(_W + "p"), None)
            inherited = paragraph.find(f"{_W}pPr/{_W}pStyle") if paragraph is not None else None
            state = any(s is not None and s.get(_W + "val") in hidden_styles for s in (style, inherited))
        if state:
            _remove(run)


def flatten_docx_root(root: Any, hidden_styles: frozenset[str] = frozenset()) -> None:
    """Before the detection and before the finalization, identically: the
    text held by content controls, smart tags and fields becomes ordinary
    runs (python-docx does not look into those wrappers: visible text was
    neither analyzed nor shown to the reviewer)."""
    for choice in list(root.iter(_MC + "AlternateContent")):
        # The same drawing twice, for old readers: one copy, reviewed once.
        if choice.find(_MC + "Choice") is not None:
            for fallback in choice.findall(_MC + "Fallback"):
                choice.remove(fallback)
    for tag in ("sdtPr", "sdtEndPr", "smartTagPr", "customXmlPr"):
        for element in list(root.iter(_W + tag)):
            _remove(element)
    for element in list(root.iter(*_WRAPPERS)):
        _unwrap(element)
    for element in list(root.iter(_W + "sdt")):
        _unwrap(element)
    _remove_hidden_runs(root, hidden_styles)
    _flatten_fields(root)


def header_footer_parts(document: WordDocument) -> list[tuple[str, Any]]:
    """Every header and footer part (first page, even pages included), in a
    stable order; sections only give the default ones."""
    found = {
        rel.target_part.partname: (rel.reltype.rsplit("/", 1)[1], rel.target_part)
        for rel in document.part.rels.values()
        if not rel.is_external and rel.reltype.rsplit("/", 1)[1] in ("header", "footer")
    }
    return [found[name] for name in sorted(found)]


def unread_paragraphs(root: Any, seen: set[Any], part: Any) -> Iterator[Paragraph]:
    """The paragraphs of `root` python-docx did not list (text boxes,
    tables of a header, deeper tables), in document order."""
    for element in list(root.iter(qn("w:p"))):
        if element not in seen:
            seen.add(element)
            yield Paragraph(element, part)


def strip_tiff(blob: bytes) -> bytes:
    """A TIFF as a new file holding only the page a document displays (the
    first) and its pixels: no tag beyond what the image needs (description,
    author, software, dates, EXIF, XMP, IPTC...), no other page (EXT-85,
    D-091). Lossless (LZW); a palette image becomes RGB(A)."""
    with Image.open(io.BytesIO(blob)) as image:
        image.seek(0)
        frame = image.convert("RGBA" if "transparency" in image.info else "RGB") if image.mode == "P" else image.copy()
    clean = Image.frombytes(frame.mode, frame.size, frame.tobytes())
    out = io.BytesIO()
    clean.save(out, format="TIFF", compression="tiff_lzw")
    return out.getvalue()


def _strip_image(blob: bytes) -> bytes:
    if blob[:2] == b"\xff\xd8":
        return strip_jpeg(blob)
    if blob[:4] in (b"II*\x00", b"MM\x00*"):
        return strip_tiff(blob)
    if blob.startswith((_JP2_SIGNATURE, _J2K_START)):
        return strip_jp2(blob)
    if blob[:8] != b"\x89PNG\r\n\x1a\n":
        return blob
    out, pos = bytearray(blob[:8]), 8
    while pos + 8 <= len(blob):
        end = pos + 12 + int.from_bytes(blob[pos : pos + 4], "big")
        if blob[pos + 4 : pos + 8] not in (b"tEXt", b"zTXt", b"iTXt", b"eXIf", b"tIME"):
            out += blob[pos:end]
        pos = end
    return bytes(out)


def _crop_images(part: Any, root: Any) -> None:
    """A cropped picture keeps only its displayed part (PNG, JPEG)."""
    for rect in list(root.iter(_A + "srcRect")):
        fill = rect.getparent()
        blip = fill.find(_A + "blip") if fill is not None else None
        rid = blip.get(_R + "embed") if blip is not None else None
        sides = [max(0, int(rect.get(k, "0"))) / _SRC_RECT_UNIT for k in "ltrb"]
        if rid not in part.rels or not any(sides):
            continue
        with Image.open(io.BytesIO(part.rels[rid].target_part.blob)) as image:
            if image.format not in ("PNG", "JPEG"):
                continue
            left, top, right, bottom = sides
            box = (
                int(image.width * left),
                int(image.height * top),
                max(int(image.width * left) + 1, round(image.width * (1 - right))),
                max(int(image.height * top) + 1, round(image.height * (1 - bottom))),
            )
            buffer = io.BytesIO()
            image.crop(box).save(buffer, format=image.format, **({"quality": 95} if image.format == "JPEG" else {}))
        buffer.seek(0)
        if blip is not None:
            blip.set(_R + "embed", part.get_or_add_image(buffer)[0])
        _remove(rect)


def _strip_attributes(root: Any) -> None:
    for element in list(root.iter()):
        if not isinstance(element.tag, str):
            _remove(element) if element.getparent() is not None else None  # an XML comment
            continue
        name = etree.QName(element).localname
        if (
            name.endswith("PrChange")
            or name in ("docVars", "mailMerge", "rsids", "tblCaption", "tblDescription")
            or element.get(_W + "author") is not None
        ):
            _remove(element)
        elif name in ("docPr", "cNvPr"):
            element.set("name", "")
            for key in ("descr", "title"):
                element.attrib.pop(key, None)
        elif element.tag.startswith(_VML):
            for key in ("alt", "title", _OFFICE + "title", "href"):
                element.attrib.pop(key, None)
    dropped = {
        b.get(_W + "id") for b in root.iter(_W + "bookmarkStart") if not (b.get(_W + "name") or "").startswith("_")
    }
    for element in list(root.iter(_W + "bookmarkStart", _W + "bookmarkEnd")):
        if element.get(_W + "id") in dropped:
            _remove(element)


def _drop_references(root: Any, rids: set[str]) -> None:
    for element in list(root.iter()):
        for key, value in list(element.attrib.items()):
            if not key.startswith(_R) or value not in rids:
                continue
            if element.tag == _A + "blip":
                del element.attrib[key]
            else:
                _remove(element)


def _part_root(part: Any) -> Any:
    root = part.element if isinstance(part, XmlPart) else None
    if root is None and str(part.partname).endswith(".xml"):
        root = parse_xml(part.blob)
    return root


def undisplayed_image_ids(part: Any) -> set[str]:
    """The image relations of a part that no element of the part uses: Word
    draws them nowhere, and strip_docx drops them from the final file (D-082,
    EXT-94). A part that is not XML keeps all of its relations."""
    root = _part_root(part)
    return set() if root is None else _unused_images(part, root)


def _unused_images(part: Any, root: Any) -> set[str]:
    used = {value for e in root.iter() for key, value in e.attrib.items() if key.startswith(_R) or key == _O_RELID}
    return {rid for rid, rel in part.rels.items() if rel.reltype.endswith("/image") and rid not in used}


def _strip_part(part: Any) -> None:
    root = _part_root(part)
    gone = {
        rid for rid, rel in part.rels.items() if rel.is_external or rel.reltype.rsplit("/", 1)[1] not in _KEPT_RELATIONS
    }
    if root is not None:
        _crop_images(part, root)
        _drop_references(root, gone)
        _strip_attributes(root)
        gone |= _unused_images(part, root)  # after the references dropped above
        if not isinstance(part, XmlPart):
            part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)
    for rid in gone:
        del part.rels[rid]


def strip_docx(document: WordDocument) -> None:
    """Last step before saving. python-docx writes only the parts still
    reachable through the relations: a dropped relation drops its part."""
    package = document.part.package
    properties = document.core_properties._element
    for child in list(properties):
        properties.remove(child)
    for rid in [r for r, rel in package.rels.items() if rel.reltype.rsplit("/", 1)[1] not in _KEPT_RELATIONS]:
        del package.rels[rid]
    done: set[int] = set()
    todo: list[Part] = [document.part]
    while todo:
        part = todo.pop()
        if id(part) in done:
            continue
        done.add(id(part))
        if str(part.partname).startswith("/word/media/"):
            part._blob = _strip_image(part.blob)
            continue
        _strip_part(part)
        todo += [rel.target_part for rel in part.rels.values() if not rel.is_external]

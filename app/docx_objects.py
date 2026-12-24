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
Charts, SmartArt and other graphic objects of a DOCX (EXT-83, D-084, human
decision of 2026-12-21). They display text that cannot be redacted in part:
REMOVED BY DEFAULT; the reviewer may keep one, after reading its text, which
goes through the detection like the rest. Keeping an object where something
was detected takes an explicit confirmation, checked again by the server.

A kept chart loses its embedded workbook, its links and its formulas (sheet
names): only what it displays remains.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from typing import Any

import hidden_content
from docx.document import Document as WordDocument
from docx.oxml import parse_xml
from lxml import etree  # type: ignore[import-untyped]

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
_A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
# Drawings reviewed otherwise: pictures (image list), shapes and text boxes (their paragraphs are blocks).
_REVIEWED_URIS = ("/picture", "wordprocessingShape", "wordprocessingGroup", "wordprocessingCanvas")
_OBJECT_RELATIONS = frozenset(
    [
        "chart",
        "chartEx",
        "diagramData",
        "diagramLayout",
        "diagramQuickStyle",
        "diagramColors",
        "diagramDrawing",
    ]
)
# Parts of an object that hold displayed text (the others hold its styles).
_TEXT_RELATIONS = frozenset(["chart", "chartEx", "chartUserShapes", "diagramData", "diagramDrawing"])
_NOT_DISPLAYED = frozenset(["f", "formatCode"])
_NEUTRAL_FORMULA = "Sheet1!$A$1"


@dataclass(frozen=True)
class DocxObject:
    index: int
    kind: str  # "chart", "smartart" or "other"
    location: str  # block label: body, header, footer, footnote, endnote
    page: int | None  # estimated: a DOCX holds no page, only the breaks of its last display
    text: str
    frame: Any
    part: Any
    relations: frozenset[str]


def _kind(uri: str) -> str:
    if "chart" in uri:
        return "chart"
    return "smartart" if "diagram" in uri else "other"


def _suffix(relation: Any) -> str:
    return str(relation.reltype).rsplit("/", 1)[1]


def _roots(document: WordDocument, note_parts: Mapping[str, Any]) -> list[tuple[str, Any, Any]]:
    roots: list[tuple[str, Any, Any]] = [("body", document.part, document.element)]
    roots += [(label, part, part.element) for label, part in hidden_content.header_footer_parts(document)]
    return roots + [(label, part, root) for label, (part, root) in sorted(note_parts.items())]


def _relations_of(data: Any, part: Any) -> frozenset[str]:
    """Relations of the drawing, and the rendering of a SmartArt, which its
    data part names in an extension."""
    rids = {v for e in data.iter() for k, v in e.attrib.items() if k.startswith(_R) and v in part.rels}
    for rid in list(rids):
        relation = part.rels[rid]
        if not relation.is_external and _suffix(relation) == "diagramData":
            for element in parse_xml(relation.target_part.blob).iter("{*}dataModelExt"):
                if element.get("relId") in part.rels:
                    rids.add(element.get("relId"))
    return frozenset(rids)


def _displayed_lines(root: Any) -> Iterable[str]:
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if element.tag == _A + "p":
            yield "".join(t.text or "" for t in element.iter(_A + "t"))
        elif (
            element.tag != _A + "t"
            and etree.QName(element).localname not in _NOT_DISPLAYED
            and element.text
            and element.text.strip()
        ):
            yield element.text


def _text(data: Any, part: Any, rids: Iterable[str]) -> str:
    lines = list(_displayed_lines(data))
    for rid in sorted(rids):
        relation = part.rels[rid]
        if relation.is_external or _suffix(relation) not in _TEXT_RELATIONS:
            continue
        target = relation.target_part
        lines += _displayed_lines(parse_xml(target.blob))
        for inner in target.rels.values():
            if not inner.is_external and _suffix(inner) in _TEXT_RELATIONS:
                lines += _displayed_lines(parse_xml(inner.target_part.blob))
    # A SmartArt says everything twice (data and rendering).
    return "\n".join(dict.fromkeys(line.strip() for line in lines if line.strip()))


def _page_of(frame: Any, root: Any) -> int:
    breaks = list(root.iter(_W + "lastRenderedPageBreak"))
    if not breaks:
        breaks = [b for b in root.iter(_W + "br") if b.get(_W + "type") == "page"]
    marked = set(breaks)
    page = 1
    for element in root.iter():
        if element is frame:
            break
        page += element in marked
    return page


def list_objects(document: WordDocument, note_parts: Mapping[str, Any]) -> list[DocxObject]:
    """Same order at the detection and at the finalization (after
    main._iter_docx_paragraphs, which flattens the document both times)."""
    found: list[DocxObject] = []
    for location, part, root in _roots(document, note_parts):
        for data in list(root.iter(_A + "graphicData")):
            uri = data.get("uri", "")
            if uri.endswith(_REVIEWED_URIS):
                continue
            frame = data
            while frame.getparent() is not None and etree.QName(frame).localname not in ("drawing", "graphicFrame"):
                frame = frame.getparent()
            rids = _relations_of(data, part)
            found.append(
                DocxObject(
                    index=len(found),
                    kind=_kind(uri),
                    location=location,
                    page=_page_of(frame, root) if location == "body" else None,
                    text=_text(data, part, rids),
                    frame=frame,
                    part=part,
                    relations=rids,
                )
            )
    return found


def image_parts(document: WordDocument, note_parts: Mapping[str, Any]) -> list[Any]:
    """The pictures inside the objects: reviewed like the document's own."""
    parts: dict[str, Any] = {}
    for item in list_objects(document, note_parts):
        for rid in sorted(item.relations):
            relation = item.part.rels[rid]
            if relation.is_external:
                continue
            for inner in relation.target_part.rels.values():
                if not inner.is_external and _suffix(inner) == "image":
                    parts[str(inner.target_part.partname)] = inner.target_part
    return list(parts.values())


def _keep_display_only(part: Any) -> None:
    root = parse_xml(part.blob)
    for element in list(root.iter("{*}extLst", "{*}pivotSource", "{*}printSettings", "{*}pivotFmts")):
        # The extension of a SmartArt names its rendering; those of a chart hold hidden series and ranges.
        if next(element.iter("{*}dataModelExt"), None) is None and element.getparent() is not None:
            element.getparent().remove(element)
    for formula in root.iter("{*}f"):
        formula.text = _NEUTRAL_FORMULA
    for element in root.iter("{*}prSet"):
        element.attrib.pop("phldrT", None)
    part._blob = etree.tostring(root, xml_declaration=True, encoding="UTF-8", standalone=True)


def apply_choices(document: WordDocument, note_parts: Mapping[str, Any], kept: set[int]) -> list[DocxObject]:
    """Removes every object the reviewer did not keep, with its parts;
    reduces the kept ones to their display. Returns the removed ones."""
    objects = list_objects(document, note_parts)
    needed: dict[int, set[str]] = {}
    removed = [item for item in objects if item.index not in kept]
    for item in objects:
        needed.setdefault(id(item.part), set())
        if item.index in kept:
            needed[id(item.part)] |= item.relations
            for rid in item.relations:
                relation = item.part.rels[rid]
                if not relation.is_external and _suffix(relation) in _TEXT_RELATIONS:
                    _keep_display_only(relation.target_part)
        elif item.frame.getparent() is not None:
            item.frame.getparent().remove(item.frame)
    for _, part, _root in _roots(document, note_parts):
        keep = needed.get(id(part), set())
        for rid in [r for r, rel in part.rels.items() if _suffix(rel) in _OBJECT_RELATIONS and r not in keep]:
            del part.rels[rid]
    return removed

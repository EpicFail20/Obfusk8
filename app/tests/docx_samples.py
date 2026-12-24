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
Synthetic DOCX with the objects python-docx cannot create: a chart with its
embedded workbook, a SmartArt with its rendering (D-084). Valid enough to be
opened by Word and LibreOffice: also used by tools/manual_docx.py.
"""

import io
import zipfile
from typing import Any

from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml

_OFFICE = "http://schemas.openxmlformats.org/officeDocument/2006"
_REL = f"{_OFFICE}/relationships"
_DRAWING = "http://schemas.openxmlformats.org/drawingml/2006"
_NS = f'xmlns:a="{_DRAWING}/main" xmlns:r="{_REL}"'
_TYPES = "application/vnd.openxmlformats-officedocument"


def workbook(names: list[str], values: list[int], hidden: str) -> bytes:
    """A minimal workbook; `hidden` is in a column the chart does not show."""

    def cell(ref: str, value: object) -> str:
        if isinstance(value, int):
            return f'<c r="{ref}"><v>{value}</v></c>'
        return f'<c r="{ref}" t="inlineStr"><is><t>{value}</t></is></c>'

    rows = [("Service", "Effectif", hidden), *((n, v, hidden) for n, v in zip(names, values, strict=True))]
    sheet = "".join(
        f'<row r="{i}">' + "".join(cell(f"{c}{i}", v) for c, v in zip("ABC", row, strict=True)) + "</row>"
        for i, row in enumerate(rows, 1)
    )
    main = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
    package = "http://schemas.openxmlformats.org/package/2006"
    files = {
        "[Content_Types].xml": f'<Types xmlns="{package}/content-types">'
        '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
        f'<Override PartName="/xl/workbook.xml" ContentType="{_TYPES}.spreadsheetml.sheet.main+xml"/>'
        f'<Override PartName="/xl/worksheets/sheet1.xml" ContentType="{_TYPES}.spreadsheetml.worksheet+xml"/></Types>',
        "_rels/.rels": f'<Relationships xmlns="{package}/relationships"><Relationship Id="rId1" '
        f'Type="{_REL}/officeDocument" Target="xl/workbook.xml"/></Relationships>',
        "xl/workbook.xml": f'<workbook xmlns="{main}" xmlns:r="{_REL}"><sheets><sheet name="{hidden}" sheetId="1" '
        'r:id="rId1"/></sheets></workbook>',
        "xl/_rels/workbook.xml.rels": f'<Relationships xmlns="{package}/relationships"><Relationship Id="rId1" '
        f'Type="{_REL}/worksheet" Target="worksheets/sheet1.xml"/></Relationships>',
        "xl/worksheets/sheet1.xml": f'<worksheet xmlns="{main}"><sheetData>{sheet}</sheetData></worksheet>',
    }
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>' + content)
    return buffer.getvalue()


def _part(document: Any, name: str, content_type: str, blob: bytes) -> Any:
    return Part(PackURI(name), content_type, blob, document.part.package)


def _inline(uri: str, content: str, number: int, cx: int = 4572000, cy: int = 2743200) -> str:
    return (
        '<w:drawing xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
        f'xmlns:wp="{_DRAWING}/wordprocessingDrawing" {_NS}><wp:inline distT="0" distB="0" distL="0" distR="0">'
        f'<wp:extent cx="{cx}" cy="{cy}"/><wp:docPr id="{100 + number}" name="Objet {number}"/>'
        f'<wp:cNvGraphicFramePr/><a:graphic><a:graphicData uri="{uri}">{content}</a:graphicData></a:graphic>'
        "</wp:inline></w:drawing>"
    )


def add_chart(
    document: Any, title: str, names: list[str], values: list[int], hidden: str = "ZZCLASSEUR", number: int = 1
) -> None:
    """A bar chart in a new paragraph; `hidden` in its workbook, its sheet
    name (formulas) and an external link."""

    def cache(kind: str, items: list[Any]) -> str:
        points = "".join(f'<c:pt idx="{i}"><c:v>{v}</c:v></c:pt>' for i, v in enumerate(items))
        code = "<c:formatCode>General</c:formatCode>" if kind == "num" else ""
        return (
            f"<c:{kind}Ref><c:f>{hidden}!$A$2:$A${len(items) + 1}</c:f><c:{kind}Cache>{code}"
            f'<c:ptCount val="{len(items)}"/>{points}</c:{kind}Cache></c:{kind}Ref>'
        )

    xml = (
        '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
        f'<c:chartSpace xmlns:c="{_DRAWING}/chart" {_NS}><c:chart><c:title><c:tx><c:rich><a:bodyPr/><a:p>'
        f'<a:r><a:rPr lang="fr-FR"/><a:t>{title}</a:t></a:r></a:p></c:rich></c:tx><c:overlay val="0"/></c:title>'
        '<c:autoTitleDeleted val="0"/><c:plotArea><c:layout/><c:barChart><c:barDir val="col"/>'
        '<c:grouping val="clustered"/><c:varyColors val="0"/><c:ser><c:idx val="0"/><c:order val="0"/>'
        f"<c:tx>{cache('str', ['Effectif'])}</c:tx><c:cat>{cache('str', names)}</c:cat>"
        f'<c:val>{cache("num", values)}</c:val></c:ser><c:axId val="1001"/><c:axId val="1002"/></c:barChart>'
        '<c:catAx><c:axId val="1001"/><c:scaling><c:orientation val="minMax"/></c:scaling><c:delete val="0"/>'
        '<c:axPos val="b"/><c:crossAx val="1002"/></c:catAx><c:valAx><c:axId val="1002"/><c:scaling>'
        '<c:orientation val="minMax"/></c:scaling><c:delete val="0"/><c:axPos val="l"/><c:crossAx val="1001"/>'
        '</c:valAx></c:plotArea><c:legend><c:legendPos val="r"/></c:legend><c:plotVisOnly val="1"/></c:chart>'
        '<c:externalData r:id="rId1"><c:autoUpdate val="0"/></c:externalData></c:chartSpace>'
    )
    chart = _part(document, f"/word/charts/chart{number}.xml", f"{_TYPES}.drawingml.chart+xml", xml.encode())
    book = _part(
        document,
        f"/word/embeddings/Classeur{number}.xlsx",
        f"{_TYPES}.spreadsheetml.sheet",
        workbook(names, values, hidden),
    )
    assert chart.relate_to(book, f"{_REL}/package") == "rId1"
    chart.relate_to(f"file:///C:/{hidden}/source.xlsx", f"{_REL}/oleObject", is_external=True)
    rid = document.part.relate_to(chart, f"{_REL}/chart")
    run = document.add_paragraph().add_run()
    run._r.append(
        parse_xml(_inline(f"{_DRAWING}/chart", f'<c:chart xmlns:c="{_DRAWING}/chart" r:id="{rid}"/>', number))
    )


def add_smartart(document: Any, texts: list[str], number: int = 2) -> None:
    """A SmartArt (basic block list): data, layout, style, colours, rendering."""
    dgm = f'xmlns:dgm="{_DRAWING}/diagram" {_NS}'
    drawing_type = "http://schemas.microsoft.com/office/2007/relationships/diagramDrawing"
    layout_id = "urn:microsoft.com/office/officeart/2005/8/layout/default"
    style_id = "urn:microsoft.com/office/officeart/2005/8/quickstyle/simple1"
    color_id = "urn:microsoft.com/office/officeart/2005/8/colors/accent1_2"
    dsp = 'xmlns:dsp="http://schemas.microsoft.com/office/drawing/2008/diagram"'
    size, gap = 1400000, 100000
    shapes = "".join(
        f'<dsp:sp modelId="{{0000000{i}-0000-4000-8000-0000000000AA}}"><dsp:nvSpPr><dsp:cNvPr id="0" name=""/>'
        f'<dsp:cNvSpPr/></dsp:nvSpPr><dsp:spPr><a:xfrm><a:off x="{i * (size + gap)}" y="300000"/>'
        f'<a:ext cx="{size}" cy="900000"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:solidFill>'
        '<a:schemeClr val="accent1"/></a:solidFill></dsp:spPr><dsp:style><a:lnRef idx="2"><a:scrgbClr r="0" g="0" '
        'b="0"/></a:lnRef><a:fillRef idx="1"><a:scrgbClr r="0" g="0" b="0"/></a:fillRef><a:effectRef idx="0">'
        '<a:scrgbClr r="0" g="0" b="0"/></a:effectRef><a:fontRef idx="minor"><a:schemeClr val="lt1"/></a:fontRef>'
        '</dsp:style><dsp:txBody><a:bodyPr anchor="ctr"/><a:lstStyle/><a:p><a:pPr algn="ctr"/><a:r>'
        f'<a:rPr lang="fr-FR" sz="1200"/><a:t>{text}</a:t></a:r></a:p></dsp:txBody><dsp:txXfrm>'
        f'<a:off x="{i * (size + gap)}" y="300000"/><a:ext cx="{size}" cy="900000"/></dsp:txXfrm></dsp:sp>'
        for i, text in enumerate(texts, 0)
    )
    rendering = (
        f'<dsp:drawing {dsp} {dgm}><dsp:spTree><dsp:nvGrpSpPr><dsp:cNvPr id="0" name=""/><dsp:cNvGrpSpPr/>'
        f"</dsp:nvGrpSpPr><dsp:grpSpPr/>{shapes}</dsp:spTree></dsp:drawing>"
    )
    node = "{{1000000{}-0000-4000-8000-000000000001}}".format
    points = f'<dgm:pt modelId="{node(0)}" type="doc"><dgm:prSet loTypeId="{layout_id}" loCatId="list" ' + (
        f'qsTypeId="{style_id}" qsCatId="simple" csTypeId="{color_id}" csCatId="accent1" phldr="0"/><dgm:spPr/>'
        "<dgm:t><a:bodyPr/><a:lstStyle/><a:p><a:endParaRPr/></a:p></dgm:t></dgm:pt>"
    )
    links = ""
    for i, text in enumerate(texts, 1):
        points += (
            f'<dgm:pt modelId="{node(i)}"><dgm:prSet/><dgm:spPr/><dgm:t><a:bodyPr/><a:lstStyle/><a:p><a:r>'
            f'<a:rPr lang="fr-FR"/><a:t>{text}</a:t></a:r></a:p></dgm:t></dgm:pt>'
        )
        links += (
            f'<dgm:cxn modelId="{{2000000{i}-0000-4000-8000-000000000002}}" srcId="{node(0)}" destId="{node(i)}" '
            f'srcOrd="{i - 1}" destOrd="0"/>'
        )
    layout = (
        f'<dgm:layoutDef {dgm} uniqueId="{layout_id}"><dgm:title val=""/><dgm:desc val=""/><dgm:catLst>'
        '<dgm:cat type="list" pri="400"/></dgm:catLst><dgm:layoutNode name="diagram"><dgm:alg type="snake"/>'
        '<dgm:shape><dgm:adjLst/></dgm:shape><dgm:presOf/><dgm:forEach name="n" axis="ch" ptType="node">'
        '<dgm:layoutNode name="node"><dgm:alg type="tx"/><dgm:shape type="rect"><dgm:adjLst/></dgm:shape>'
        '<dgm:presOf axis="desOrSelf" ptType="node"/></dgm:layoutNode></dgm:forEach></dgm:layoutNode></dgm:layoutDef>'
    )
    style = (
        f'<dgm:styleDef {dgm} uniqueId="{style_id}"><dgm:title val=""/><dgm:desc val=""/><dgm:catLst>'
        '<dgm:cat type="simple" pri="10100"/></dgm:catLst><dgm:styleLbl name="node1"><dgm:scene3d>'
        '<a:camera prst="orthographicFront"/><a:lightRig rig="threePt" dir="t"/></dgm:scene3d><dgm:sp3d/>'
        '<dgm:txPr/><dgm:style><a:lnRef idx="2"><a:scrgbClr r="0" g="0" b="0"/></a:lnRef><a:fillRef idx="1">'
        '<a:scrgbClr r="0" g="0" b="0"/></a:fillRef><a:effectRef idx="0"><a:scrgbClr r="0" g="0" b="0"/>'
        '</a:effectRef><a:fontRef idx="minor"><a:schemeClr val="lt1"/></a:fontRef></dgm:style></dgm:styleLbl>'
        "</dgm:styleDef>"
    )
    colors = (
        f'<dgm:colorsDef {dgm} uniqueId="{color_id}"><dgm:title val=""/><dgm:desc val=""/><dgm:catLst>'
        '<dgm:cat type="accent1" pri="11200"/></dgm:catLst><dgm:styleLbl name="node1"><dgm:fillClrLst '
        'meth="repeat"><a:schemeClr val="accent1"/></dgm:fillClrLst><dgm:linClrLst meth="repeat">'
        '<a:schemeClr val="lt1"/></dgm:linClrLst><dgm:effectClrLst/><dgm:txLinClrLst/><dgm:txFillClrLst/>'
        "<dgm:txEffectClrLst/></dgm:styleLbl></dgm:colorsDef>"
    )

    def relate(name: str, kind: str, xml: str, reltype: str) -> str:
        part = _part(document, f"/word/diagrams/{name}{number}.xml", kind, xml.encode())
        return str(document.part.relate_to(part, reltype))

    drawn = relate("drawing", "application/vnd.ms-office.drawingml.diagramDrawing+xml", rendering, drawing_type)
    data = (
        f"<dgm:dataModel {dgm}><dgm:ptLst>{points}</dgm:ptLst><dgm:cxnLst>{links}</dgm:cxnLst><dgm:bg/><dgm:whole/>"
        f'<dgm:extLst><a:ext uri="http://schemas.microsoft.com/office/drawing/2008/diagram"><dsp:dataModelExt {dsp} '
        f'relId="{drawn}" minVer="http://schemas.openxmlformats.org/drawingml/2006/diagram"/></a:ext></dgm:extLst>'
        "</dgm:dataModel>"
    )
    base = f"{_TYPES}.drawingml.diagram"
    rids = {
        "dm": relate("data", f"{base}Data+xml", data, f"{_REL}/diagramData"),
        "lo": relate("layout", f"{base}Layout+xml", layout, f"{_REL}/diagramLayout"),
        "qs": relate("quickStyle", f"{base}Style+xml", style, f"{_REL}/diagramQuickStyle"),
        "cs": relate("colors", f"{base}Colors+xml", colors, f"{_REL}/diagramColors"),
    }
    attributes = " ".join(f'r:{key}="{rid}"' for key, rid in rids.items())
    content = f'<dgm:relIds xmlns:dgm="{_DRAWING}/diagram" {attributes}/>'
    run = document.add_paragraph().add_run()
    run._r.append(parse_xml(_inline(f"{_DRAWING}/diagram", content, number, cx=4500000, cy=1500000)))

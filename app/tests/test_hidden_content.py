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
D-082 (EXT-81 to EXT-84): nothing the reviewer could not see leaves with the
final file. A canary word (ZZ...) in every place a PDF or a DOCX can hide
one, searched in every object and part of the finalized file; and the
ordinary pages keep their text. Synthetic documents only.
"""

import io
import re
import uuid
import zipfile
from collections.abc import Callable
from typing import Any

import hidden_content
import pymupdf
import pytest
from docx import Document
from docx.opc.packuri import PackURI
from docx.opc.part import Part
from docx.oxml import parse_xml
from docx.shared import Inches
from lxml import etree
from PIL import Image

import main

VISIBLE = "Compte rendu ordinaire"
W = 'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"'
R = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"


def _jpeg(split: bool = False) -> bytes:
    image = Image.new("RGB", (400, 200), (200, 30, 30))
    if split:
        image.paste((30, 30, 200), (200, 0, 400, 200))
    exif = Image.Exif()
    exif[0x010E] = "ZZEXIF"
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", exif=exif, comment=b"ZZCOMMENTAIRE")
    return buffer.getvalue()


def _finalize_pdf(raw: bytes, detections: list[dict[str, Any]] | None = None) -> bytes:
    job = {"raw_pdf": raw, "detections": detections or [], "clusters": {}, "theme": ""}
    _, path, _ = main._finalize_pdf_job(job, uuid.uuid4().hex, set(), [])
    return path.read_bytes()


def _everything(raw: bytes) -> str:
    """Every object, every stream, every text (layers on, off the page too)."""
    doc = pymupdf.open(stream=raw, filetype="pdf")
    parts = [raw]
    for xref in range(1, doc.xref_length()):
        parts.append(doc.xref_object(xref).encode())
        if doc.xref_is_stream(xref):
            parts += [doc.xref_stream(xref) or b"", doc.xref_stream_raw(xref) or b""]
    if doc.get_ocgs():
        doc.set_layer(-1, on=list(doc.get_ocgs()))
    for page in doc:
        page.set_cropbox(page.mediabox)
        parts.append(page.get_text(clip=pymupdf.INFINITE_RECT()).encode())
    return b"\n".join(parts).decode("latin-1")


def _pdf(add: Callable[[Any, Any], None]) -> bytes:
    doc = pymupdf.open()
    page = doc.new_page()
    page.insert_text((72, 72), VISIBLE)
    add(doc, page)
    return bytes(doc.tobytes())


def _field(doc: Any, page: Any) -> None:
    widget = pymupdf.Widget()
    widget.field_name, widget.field_value = "ZZCHAMP", "Valeur"
    widget.field_type, widget.rect = pymupdf.PDF_WIDGET_TYPE_TEXT, pymupdf.Rect(72, 200, 300, 220)
    page.add_widget(widget)


def _note(doc: Any, page: Any) -> None:
    note = page.add_text_annot((300, 100), "ZZNOTE")
    note.set_info(title="ZZAUTEUR", content="ZZNOTE")
    note.update()


def _catalog(key: str, value: str) -> Callable[[Any, Any], None]:
    return lambda doc, page: doc.xref_set_key(doc.pdf_catalog(), key, value)


def _actual_text(doc: Any, page: Any) -> None:
    page.clean_contents()
    xref = page.get_contents()[0]
    doc.update_stream(xref, b"/Span <</ActualText (ZZACTUEL)>> BDC\n" + doc.xref_stream(xref) + b"\nEMC\n")


# What a page does not show and that needs no image: its text stays text.
METADATA: dict[str, Callable[[Any, Any], None]] = {
    "piece-jointe": lambda doc, page: doc.embfile_add("ZZNOM.txt", b"ZZPJ", desc="ZZDESC"),
    "annotation-fichier": lambda doc, page: page.add_file_annot((400, 300), b"ZZPJ", "ZZNOM.txt"),
    "note": _note,
    "nom-de-champ": _field,
    "signet": lambda doc, page: doc.set_toc([[1, "ZZSIGNET", 1]]),
    "lien": lambda doc, page: page.insert_link(
        {"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 60, 200, 80), "uri": "mailto:ZZLIEN@example.invalid"}
    ),
    "script": _catalog("OpenAction", "<</S/JavaScript/JS(ZZJS)>>"),
    "donnees-application": _catalog("PieceInfo", "<</X<</Private(ZZPRIVE)>>>>"),
    "etiquettes-de-page": _catalog("PageLabels", "<</Nums[0<</P(ZZETIQUETTE)>>]>>"),
    "structure": _catalog("StructTreeRoot", "<</K<</S/P/Alt(ZZALT)/ActualText(ZZACTUEL)>>>>"),
    "texte-de-remplacement": _actual_text,
    "metadonnees-image": lambda doc, page: page.insert_image((72, 400, 272, 500), stream=_jpeg()),
    "nom-de-calque-visible": lambda doc, page: page.insert_text((72, 300), "Calque", oc=doc.add_ocg("ZZCALQUE")),
}


@pytest.mark.parametrize("case", METADATA)
def test_pdf_donnee_cachee_retiree_et_texte_conserve(case: str) -> None:
    raw = _pdf(METADATA[case])
    assert "ZZ" in _everything(raw), "the canary is really in the source"
    final = _finalize_pdf(raw)
    assert re.findall("ZZ[A-Y][A-Z]+", _everything(final)) == []
    assert VISIBLE in pymupdf.open(stream=final, filetype="pdf")[0].get_text(), "the page stays text"


def _off_page(doc: Any, page: Any) -> None:
    page.insert_text((72, 830), "ZZHORSPAGE")
    page.set_cropbox(pymupdf.Rect(0, 0, 595, 800))


def _covered(doc: Any, page: Any) -> None:
    page.insert_text((72, 300), "ZZRECOUVERT")
    page.draw_rect((60, 285, 250, 310), color=(0, 0, 0), fill=(0, 0, 0))


HIDDEN: dict[str, Callable[[Any, Any], None]] = {
    "calque-masque": lambda doc, page: page.insert_text((72, 300), "ZZMASQUE", oc=doc.add_ocg("ZZCALQUE", on=False)),
    "texte-invisible": lambda doc, page: page.insert_text((72, 300), "ZZINVISIBLE", render_mode=3),
    "texte-hors-page": _off_page,
    "texte-sous-un-rectangle": _covered,
}


@pytest.mark.parametrize("case", HIDDEN)
def test_pdf_page_qui_cache_du_contenu_reconstruite(case: str) -> None:
    raw = _pdf(HIDDEN[case])
    assert "ZZ" in _everything(raw)
    final = _finalize_pdf(raw)
    assert re.findall("ZZ[A-Y][A-Z]+", _everything(final)) == []
    page = pymupdf.open(stream=final, filetype="pdf")[0]
    assert page.get_text().strip() == "" and len(page.get_images()) == 1, "rebuilt as an image"


def _has_blue(raw: bytes) -> bool:
    doc = pymupdf.open(stream=raw, filetype="pdf")
    for page in doc:
        for image in page.get_images():
            pixels = Image.open(io.BytesIO(doc.extract_image(image[0])["image"])).convert("RGB")
            pixels.thumbnail((200, 200))
            if any(b > 150 and r < 90 for r, _, b in list(pixels.getdata())):
                return True
    return False


def test_ext81_partie_cachee_d_une_image_recadree() -> None:
    source = pymupdf.open()
    source.new_page(width=400, height=200).insert_image((0, 0, 400, 200), stream=_jpeg(split=True))
    raw = _pdf(
        lambda doc, page: page.show_pdf_page(
            pymupdf.Rect(72, 100, 272, 300), source, 0, clip=pymupdf.Rect(0, 0, 190, 190)
        )
    )
    assert _has_blue(raw), "the hidden half is in the source"
    assert not _has_blue(_finalize_pdf(raw))


@pytest.mark.parametrize("kind", ["champ", "texte-libre"])
def test_pdf_valeur_masquee_dans_un_champ_ou_une_annotation(kind: str) -> None:
    def add(doc: Any, page: Any) -> None:
        if kind == "texte-libre":
            page.add_freetext_annot((72, 200, 300, 220), "ZZVALEUR").update()
            return
        _field(doc, page)
        widget = next(page.widgets())
        widget.field_value = "ZZVALEUR"
        widget.update()

    raw = _pdf(add)
    (rect,) = pymupdf.open(stream=raw, filetype="pdf")[0].search_for("ZZVALEUR")
    zone = {"id": "a", "page": 0, "entity_type": "PERSON", "page_rect": list(rect), "display_rect": list(rect)}
    assert "ZZVALEUR" not in _everything(_finalize_pdf(raw, [zone]))


def test_pdf_ordinaire_ni_reconstruit_ni_modifie() -> None:
    def add(doc: Any, page: Any) -> None:
        page.draw_rect((60, 285, 250, 310), fill=(0.8, 0.8, 0.8))  # a table header: the text is over it
        page.insert_text((72, 300), "En-tete de tableau")
        page.insert_image((72, 400, 272, 500), stream=_jpeg())

    raw = _pdf(add)
    before = pymupdf.open(stream=raw, filetype="pdf")[0]
    after = pymupdf.open(stream=_finalize_pdf(raw), filetype="pdf")[0]
    assert after.get_text() == before.get_text()
    assert after.get_pixmap().samples == before.get_pixmap().samples


def test_jpeg_pixels_identiques() -> None:
    clean = hidden_content.strip_jpeg(_jpeg(split=True))
    assert b"ZZ" not in clean
    assert Image.open(io.BytesIO(clean)).tobytes() == Image.open(io.BytesIO(_jpeg(split=True))).tobytes()


# -------------------------------------------------------------------- DOCX


def _docx(xml: str = "", change: Callable[[Any], None] | None = None) -> bytes:
    document = Document()
    document.add_paragraph(VISIBLE)
    if xml:
        document.element.body.insert(0, parse_xml(xml))
    if change:
        change(document)
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def _with_part(name: str, content: str, reltype: str, root: bool = False) -> bytes:
    """The document with one more part and its relation."""
    source, out = zipfile.ZipFile(io.BytesIO(_docx())), io.BytesIO()
    rels = "_rels/.rels" if root else "word/_rels/document.xml.rels"
    relation = f'<Relationship Id="rX1" Type="{reltype}" Target="/{name}"/></Relationships>'
    override = f'<Override PartName="/{name}" ContentType="application/octet-stream"/></Types>'
    with zipfile.ZipFile(out, "w") as target:
        for item in source.namelist():
            data = source.read(item).decode("utf-8") if item.endswith((".xml", ".rels")) else None
            if item == rels and data:
                data = data.replace("</Relationships>", relation)
            if item == "[Content_Types].xml" and data:
                data = data.replace("</Types>", override)
            target.writestr(item, source.read(item) if data is None else data)
        target.writestr(name, content)
    return out.getvalue()


def _finalize_docx(raw: bytes, detections: list[dict[str, Any]] | None = None) -> bytes:
    job = {"raw_docx": raw, "detections": detections or [], "theme": ""}
    _, path, _ = main._finalize_docx_job(job, uuid.uuid4().hex, set(), set())
    return path.read_bytes()


def _parts(raw: bytes) -> str:
    archive = zipfile.ZipFile(io.BytesIO(raw))
    return "\n".join(name + archive.read(name).decode("latin-1") for name in archive.namelist())


def _analyzed(raw: bytes) -> list[str]:
    blocks, _ = main._iter_docx_paragraphs(Document(io.BytesIO(raw)))
    return ["".join(run.text for run in block[1].runs) for block in blocks]


def _p(inner: str) -> str:
    return f'<w:p {W} xmlns:v="urn:schemas-microsoft-com:vml">{inner}</w:p>'


def _run(text: str) -> str:
    return f"<w:r><w:t>{text}</w:t></w:r>"


def _note(kind: str) -> str:
    return f'<w:{kind}s {W}><w:{kind} w:id="2"><w:p>{_run("ZZVISIBLE")}</w:p></w:{kind}></w:{kind}s>'


def _first_header(document: Any) -> None:
    section = document.sections[0]
    section.different_first_page_header_footer = True
    section.first_page_header.paragraphs[0].text = "ZZVISIBLE"


def _even_footer(document: Any) -> None:
    document.settings.odd_and_even_pages_header_footer = True
    document.sections[0].even_page_footer.paragraphs[0].text = "ZZVISIBLE"


def _header_table(document: Any) -> None:
    document.sections[0].header.add_table(1, 1, Inches(2)).cell(0, 0).text = "ZZVISIBLE"


def _other_section(document: Any) -> None:
    footer = document.add_section().footer
    footer.is_linked_to_previous = False
    footer.paragraphs[0].text = "ZZVISIBLE"


DISPLAYED = {
    "pied-d-une-autre-section": _docx(change=_other_section),
    "note-de-bas-de-page": _with_part("word/footnotes.xml", _note("footnote"), f"{R}/footnotes"),
    "note-de-fin": _with_part("word/endnotes.xml", _note("endnote"), f"{R}/endnotes"),
    "zone-de-texte": _docx(
        _p(
            f"<w:r><w:pict><v:shape><v:textbox><w:txbxContent><w:p>{_run('ZZVISIBLE')}</w:p></w:txbxContent>"
            "</v:textbox></v:shape></w:pict></w:r>"
        )
    ),
    "controle-de-contenu-bloc": _docx(
        f"<w:sdt {W}><w:sdtContent><w:p>{_run('ZZVISIBLE')}</w:p></w:sdtContent></w:sdt>"
    ),
    "controle-de-contenu-ligne": _docx(_p(f"<w:sdt><w:sdtContent>{_run('ZZVISIBLE')}</w:sdtContent></w:sdt>")),
    "balise-active": _docx(_p(f'<w:smartTag w:element="x">{_run("ZZVISIBLE")}</w:smartTag>')),
    "resultat-de-champ": _docx(_p(f'<w:fldSimple w:instr="AUTHOR">{_run("ZZVISIBLE")}</w:fldSimple>')),
    "en-tete-premiere-page": _docx(change=_first_header),
    "pied-pages-paires": _docx(change=_even_footer),
    "tableau-d-en-tete": _docx(change=_header_table),
}


@pytest.mark.parametrize("case", DISPLAYED)
def test_ext82_docx_texte_affiche_analyse_une_fois_puis_masque(case: str) -> None:
    raw = DISPLAYED[case]
    texts = _analyzed(raw)
    assert texts.count("ZZVISIBLE") == 1
    zone = {"id": "a", "block_id": texts.index("ZZVISIBLE"), "start": 0, "end": 9, "entity_type": "PERSON"}
    final = _finalize_docx(raw, [zone])
    assert "ZZVISIBLE" not in _parts(final)
    assert VISIBLE in _parts(final) and Document(io.BytesIO(final)).paragraphs


def _picture(document: Any) -> None:
    properties = document.add_picture(io.BytesIO(_jpeg()), width=Inches(2))._inline.docPr
    for key in ("descr", "title", "name"):
        properties.set(key, "ZZIMAGE")


def _properties(document: Any) -> None:
    for key in ("title", "author", "identifier", "content_status", "version", "keywords"):
        setattr(document.core_properties, key, "ZZPROPRIETE")


def _settings(document: Any) -> None:
    document.settings.element.append(
        parse_xml(f'<w:docVars {W}><w:docVar w:name="ZZNOM" w:val="ZZVALEUR"/></w:docVars>')
    )


def _hidden_style(document: Any) -> None:
    base = document.styles.add_style("Cache", 1)
    base.font.hidden = True
    document.styles.add_style("Derive", 1).base_style = base
    document.add_paragraph("ZZSTYLE", style="Derive")


def _comment(document: Any) -> None:
    document.add_comment(document.paragraphs[0].runs, text="ZZCOMMENTAIRE", author="ZZAUTEUR", initials="ZZ")


def _embedded_font(document: Any) -> None:
    package = document.part.package
    (table,) = [rel.target_part for rel in document.part.rels.values() if rel.reltype.endswith("/fontTable")]
    font = Part(
        PackURI("/word/fonts/font1.odttf"),
        "application/vnd.openxmlformats-officedocument.obfuscatedFont",
        b"ZZPOLICE",
        package,
    )
    rid = table.relate_to(font, f"{R}/font")
    root = parse_xml(table.blob)
    root[0].append(parse_xml(f'<w:embedRegular {W} xmlns:r="{R}" r:id="{rid}"/>'))
    table._blob = etree.tostring(root)


UNSEEN = {
    "code-de-champ": _docx(
        _p(
            '<w:r><w:fldChar w:fldCharType="begin"/></w:r><w:r><w:instrText>HYPERLINK mailto:ZZCOUR</w:instrText></w:r>'
            '<w:r><w:instrText>RIEL</w:instrText></w:r><w:r><w:fldChar w:fldCharType="separate"/></w:r>'
            f'{_run("lien")}<w:r><w:fldChar w:fldCharType="end"/></w:r>'
        )
    ),
    "auteur-de-revision": _docx(
        _p(f'<w:pPr><w:pPrChange w:id="1" w:author="ZZAUTEUR"><w:pPr/></w:pPrChange></w:pPr>{_run("y")}')
    ),
    "signet": _docx(_p('<w:bookmarkStart w:id="5" w:name="ZZSIGNET"/><w:bookmarkEnd w:id="5"/>')),
    "titre-de-controle": _docx(
        f'<w:sdt {W}><w:sdtPr><w:alias w:val="ZZTITRE"/></w:sdtPr><w:sdtContent><w:p/></w:sdtContent></w:sdt>'
    ),
    "image": _docx(change=_picture),
    "proprietes": _docx(change=_properties),
    "suppression-suivie": _docx(
        _p('<w:del w:id="7" w:author="x"><w:r><w:delText>ZZSUPPRIME</w:delText></w:r></w:del>')
    ),
    "deplacement-suivi": _docx(_p(f'<w:moveFrom w:id="8" w:author="x">{_run("ZZDEPLACE")}</w:moveFrom>')),
    "ligne-de-tableau-supprimee": _docx(
        f'<w:tbl {W}><w:tr><w:trPr><w:del w:id="9" w:author="x"/></w:trPr><w:tc><w:p>{_run("ZZLIGNE")}</w:p></w:tc>'
        f"</w:tr><w:tr><w:tc><w:p>{_run('reste')}</w:p></w:tc></w:tr></w:tbl>"
    ),
    "texte-masque": _docx(_p("<w:r><w:rPr><w:vanish/></w:rPr><w:t>ZZMASQUE</w:t></w:r>")),
    "texte-masque-par-un-style": _docx(change=_hidden_style),
    "commentaire": _docx(change=_comment),
    "image-vml": _docx(_p('<w:r><w:pict><v:shape alt="ZZALT" title="ZZTITRE"/></w:pict></w:r>')),
    "polices-incorporees": _docx(change=_embedded_font),
    "variables": _docx(change=_settings),
    "proprietes-personnalisees": _with_part("docProps/custom.xml", "<a>ZZPERSO</a>", f"{R}/custom-properties", True),
    "personnes": _with_part("word/people.xml", "<a>ZZPERSONNE</a>", f"{R}/people"),
    "xml-personnalise": _with_part("customXml/item9.xml", "<a>ZZXML</a>", f"{R}/customXml"),
    "objet-incorpore": _with_part("word/embeddings/ole1.bin", "ZZOLE", f"{R}/oleObject"),
    "classeur-incorpore": _with_part("word/embeddings/a.xlsx", "ZZCLASSEUR", f"{R}/package"),
    "glossaire": _with_part("word/glossary/document.xml", "<a>ZZGLOSSAIRE</a>", f"{R}/glossaryDocument"),
}


@pytest.mark.parametrize("case", UNSEEN)
def test_docx_donnee_invisible_retiree(case: str) -> None:
    raw = UNSEEN[case]
    assert "ZZ" in _parts(raw)
    final = _finalize_docx(raw)
    assert re.findall("ZZ[A-Y][A-Z]+", _parts(final)) == []
    assert VISIBLE in "\n".join(p.text for p in Document(io.BytesIO(final)).paragraphs)


def test_docx_image_recadree_reduite_a_sa_partie_affichee() -> None:
    def change(document: Any) -> None:
        shape = document.add_picture(io.BytesIO(_jpeg(split=True)), width=Inches(2))
        fill = shape._inline.graphic.graphicData.pic.blipFill
        fill.insert(
            1, parse_xml('<a:srcRect xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main" r="55000"/>')
        )

    archive = zipfile.ZipFile(io.BytesIO(_finalize_docx(_docx(change=change))))
    (name,) = [n for n in archive.namelist() if n.startswith("word/media/")]
    image = Image.open(io.BytesIO(archive.read(name))).convert("RGB")
    assert image.width == 180 and all(b < 90 for _, _, b in list(image.getdata()))


def test_docx_numero_de_page_et_image_conserves() -> None:
    page = _p(f'<w:fldSimple w:instr=" PAGE ">{_run("1")}</w:fldSimple>')
    final = _parts(_finalize_docx(_docx(page, _picture)))
    assert 'w:instr=" PAGE "' in final and "word/media/image1" in final

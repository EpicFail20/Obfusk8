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
DOCX for the manual check in Word and LibreOffice (D-082, D-084): one source
per case of app/tests/test_hidden_content.py and test_docx_objects.py, with
the FINAL file the application makes of it. Synthetic data only.

Usage (throwaway container of the app image, no network):
  docker run --rm --network none --tmpfs /data/tmp:uid=1000,gid=1000 --tmpfs /data/audit:uid=1000,gid=1000 \\
    -v "$PWD/app:/app:ro" -v "$PWD/tools:/tools:ro" -v ~/obfusk8-test-manuel/docx:/out -v <dev tools>:/devtools:ro \\
    -e PYTHONPATH=/devtools:/app --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev /tools/manual_docx.py
"""

import io
import uuid
from pathlib import Path

import docx_objects
from docx import Document
from tests import docx_samples
from tests import test_hidden_content as cases

import main

OUT = Path("/out")
NAME = "Zébulon Canari"


def finalize(raw: bytes, words: tuple[str, ...], kept: set[int]) -> bytes:
    """The final file, every occurrence of `words` in an analyzed block masked."""
    blocks, _ = main._iter_docx_paragraphs(Document(io.BytesIO(raw)))
    detections = []
    for block_id, (_, paragraph, _) in enumerate(blocks):
        text = "".join(run.text for run in paragraph.runs)
        for word in words:
            start = text.find(word)
            if start >= 0:
                detections.append(
                    {
                        "id": uuid.uuid4().hex[:12],
                        "block_id": block_id,
                        "start": start,
                        "end": start + len(word),
                        "entity_type": "PERSON",
                    }
                )
    job = {"raw_docx": raw, "detections": detections, "theme": ""}
    _, path, _ = main._finalize_docx_job(job, uuid.uuid4().hex, set(), set(), kept)
    return path.read_bytes()


def with_objects() -> bytes:
    document = Document()
    document.add_heading("Compte rendu fictif avec objets", 1)
    document.add_paragraph(f"Rédigé par {NAME}, service fictif.")
    docx_samples.add_chart(document, "Effectifs par service", ["Accueil", "Pharmacie", "Radiologie"], [12, 7, 9])
    document.add_page_break()
    docx_samples.add_smartart(document, ["Direction", "Accueil", "Pharmacie"])
    document.add_paragraph("Fin du document.")
    buffer = io.BytesIO()
    document.save(buffer)
    return buffer.getvalue()


def write(name: str, raw: bytes, final: bytes) -> None:
    (OUT / "sources" / f"{name}.docx").write_bytes(raw)
    (OUT / f"{name}.docx").write_bytes(final)


def run() -> None:
    (OUT / "sources").mkdir(parents=True, exist_ok=True)
    count = 0
    for case, raw in {**cases.DISPLAYED, **cases.UNSEEN}.items():
        write(case, raw, finalize(raw, ("ZZVISIBLE",), set()))
        count += 1
    raw = with_objects()
    if [o.kind for o in docx_objects.list_objects(Document(io.BytesIO(raw)), {})] != ["chart", "smartart"]:
        raise SystemExit("the sample objects are not recognized")
    for name, kept in (("objets-retires", set[int]()), ("graphique-conserve", {0}), ("smartart-conserve", {1})):
        write(name, raw, finalize(raw, (NAME,), kept))
        count += 1
    print(f"{count} documents finaux")


if __name__ == "__main__":
    run()

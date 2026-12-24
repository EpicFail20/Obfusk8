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
tools/holdout/convert.py (D-038, human decision of 2026-12-20): bracketed
values to the holdout corpus format, positions in code points, nothing of the
content printed. Synthetic sentences only.
"""

import importlib.util
import json
import os
import stat
from pathlib import Path
from types import ModuleType

import pytest

CANARY = "Zébulon"


def _tool() -> ModuleType:
    path = Path(os.environ.get("OBFUSK8_REPO", "")) / "tools" / "holdout" / "convert.py"
    assert path.is_file(), "OBFUSK8_REPO must point to the repository (see app/run-tests.sh)"
    spec = importlib.util.spec_from_file_location("holdout_convert_under_test", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_values_types_and_code_point_positions() -> None:
    text, entities = _tool().parse_line(f"[{CANARY}] appelle le [06 12 34 56 78|PHONE] à [Brest|LOCATION] \\[note\\]")
    assert text == f"{CANARY} appelle le 06 12 34 56 78 à Brest [note]"
    assert [(text[e["start"] : e["end"]], e["type"]) for e in entities] == [
        (CANARY, "PERSON"),
        ("06 12 34 56 78", "PHONE"),
        ("Brest", "LOCATION"),
    ]


@pytest.mark.parametrize(
    "line",
    [
        "[ouvert sans fin",
        "fermé] sans début",
        "[[imbriqué]]",
        "[x|TYPE_INCONNU]",
        "[] vide",
        "aucune valeur",
        "[ espace ]",
    ],
)
def test_invalid_lines_refused_without_their_content(line: str) -> None:
    tool = _tool()
    with pytest.raises(tool.LineError) as error:
        tool.parse_line(line)
    assert line.strip("[] ") not in str(error.value) or line.strip("[] ") == ""


def test_output_mode_600_nothing_of_the_content_printed(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    source = tmp_path / "phrases.txt"
    source.write_text(
        f"# commentaire\n\n[{CANARY}] arrive.\nRappeler [{CANARY}] au [0612345678|PHONE].\n", encoding="utf-8"
    )
    output = tmp_path / "holdout.jsonl"
    tool = _tool()
    assert tool.main([str(source), "--output", str(output)]) == 0
    printed = capsys.readouterr().out
    assert CANARY not in printed and "0612345678" not in printed
    assert "2 phrase(s), 3 valeur(s)" in printed and "pas probante" in printed
    assert stat.S_IMODE(output.stat().st_mode) == 0o600
    records = [json.loads(line) for line in output.read_text(encoding="utf-8").splitlines()]
    assert {"id", "lang", "category", "variant", "text", "entities"} <= set(records[0])
    with pytest.raises(SystemExit, match="--replace"):
        tool.main([str(source), "--output", str(output)])


def test_an_invalid_line_is_reported_by_its_number_only(tmp_path: Path) -> None:
    source = tmp_path / "phrases.txt"
    source.write_text(f"[{CANARY}] va bien.\n[{CANARY} sans fin\n", encoding="utf-8")
    with pytest.raises(SystemExit) as error:
        _tool().convert(source)
    assert str(error.value).startswith("line 2:") and CANARY not in str(error.value)

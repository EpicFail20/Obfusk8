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
D-090: no broken documentation link anywhere in the repository, code and
tests included (tools/check-doc-links.py, also runnable on the host). Moving
a document without updating what points to it fails here.

The repository is mounted read-only by app/run-tests.sh (OBFUSK8_REPO).
"""

import importlib.util
import os
from pathlib import Path
from types import ModuleType


def _checker(root: Path) -> ModuleType:
    spec = importlib.util.spec_from_file_location("check_doc_links", root / "tools" / "check-doc-links.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _repo() -> Path:
    root = Path(os.environ.get("OBFUSK8_REPO", ""))
    assert (root / "app" / "main.py").is_file(), "OBFUSK8_REPO must point to the repository (see app/run-tests.sh)"
    return root


def test_aucun_lien_de_documentation_casse() -> None:
    root = _repo()
    assert _checker(root).check(root) == []


def test_detecteur_trouve_lien_mention_et_ancre_casses(tmp_path: Path) -> None:
    checker = _checker(_repo())
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "guide.md").write_text("# Guide\n\n## Étape 1\n", encoding="utf-8")
    (tmp_path / "README.md").write_text(
        "[ok](docs/guide.md#étape-1) [ancre](docs/guide.md#absente) [absent](docs/absent.md)\n",
        encoding="utf-8",
    )
    (tmp_path / "code.py").write_text("# see docs/guide.md and docs/moved.md\n", encoding="utf-8")
    errors = checker.check(tmp_path)
    assert errors == [
        "README.md:1: ancre absente : docs/guide.md#absente",
        "README.md:1: lien cassé : docs/absent.md",
        "code.py:1: mention d'un fichier absent : docs/moved.md",
    ]

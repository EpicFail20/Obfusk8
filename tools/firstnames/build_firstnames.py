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
Derives app/name_hints_firstnames.txt (EXT-46, D-064) from the INSEE
"Fichier des prénoms", national file, edition published on 2026-07-16
(births in France 1900-2025), Licence Ouverte / Open Licence 2.0 (Etalab).

Pinned: the archive must have the SHA-256 below, or nothing is written.
Kept: the given names (lower case) whose total of births over all years is
at least MIN_BIRTHS, one per line, sorted. Nothing else: no count, no sex,
no year. The INSEE groups rare names under "_PRENOMS_RARES" (statistical
secrecy): that line is dropped.

Usage (the archive is downloaded by hand, outside the repository):
  curl -sLo prenoms-2025-nat_csv.zip \\
    https://www.insee.fr/fr/statistiques/fichier/8595130/prenoms-2025-nat_csv.zip
  python3 tools/firstnames/build_firstnames.py prenoms-2025-nat_csv.zip
Deterministic: the same archive always gives the same file.
"""

import hashlib
import sys
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path

ARCHIVE_SHA256 = "4c3662bbc75a021a2203b9bed0beff7e85c7928779b88602814ed407cfee512e"
MEMBER = "prenoms-2025-nat.csv"
MIN_BIRTHS = 500
OUT = Path(__file__).resolve().parents[2] / "app" / "name_hints_firstnames.txt"
# The source notice required by the Licence Ouverte 2.0 (decision of 2026-12-18, D-065): kept under
# that licence, not relicensed; same text in NOTICE and docs/DEPENDENCIES.md.
HEADER = (
    "# EXT-46 (D-064): given names for the name hints of the text API (app/name_hints.py).\n"
    '# Source: INSEE, "Fichier des prenoms" (Etat civil), national file (France, births 1900-2025),\n'
    "# published 2026-07-16, last update of the source 2026-07-16 (no later update shown on 2026-12-18),\n"
    "# https://www.insee.fr/fr/statistiques/8595130\n"
    "# Licence: Licence Ouverte / Open Licence version 2.0 (Etalab), https://www.etalab.gouv.fr/licence-ouverte-open-licence\n"
    "# This derived file stays under the Licence Ouverte 2.0 (not under the AGPL-3.0 of the code).\n"
    f"# Archive prenoms-2025-nat_csv.zip, SHA-256 {ARCHIVE_SHA256}.\n"
    "# Transformations (tools/firstnames/build_firstnames.py): INSEE rare-name group removed,\n"
    "# lower case and Unicode NFC, births summed over sex and years (duplicates merged, one line\n"
    f"# per name), given names with at least {MIN_BIRTHS} births kept, sorted; counts, sex and years dropped.\n"
)


def build(archive: Path) -> str:
    digest = hashlib.sha256(archive.read_bytes()).hexdigest()
    if digest != ARCHIVE_SHA256:
        raise SystemExit(f"unexpected archive: SHA-256 {digest}")
    with zipfile.ZipFile(archive) as z:
        rows = z.read(MEMBER).decode("utf-8").splitlines()
    if rows[0] != "sexe;prenom;periode;valeur;rang":
        raise SystemExit("unexpected header")
    births: Counter[str] = Counter()
    for row in rows[1:]:
        _sex, name, _year, count, _rank = row.split(";")
        if not name.startswith("_"):
            births[unicodedata.normalize("NFC", name.lower())] += int(count)
    names = sorted(n for n, c in births.items() if c >= MIN_BIRTHS)
    for n in names:
        if not all(ch.isalpha() or ch in "-'" for ch in n):
            raise SystemExit(f"unexpected character in a given name: {n!r}")
    return HEADER + "".join(f"{n}\n" for n in names)


if __name__ == "__main__":
    OUT.write_text(build(Path(sys.argv[1])), encoding="utf-8")
    print(
        OUT,
        sum(
            1
            for line in OUT.read_text(encoding="utf-8").splitlines()
            if not line.startswith("#")
        ),
    )

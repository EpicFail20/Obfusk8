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
Builds the independent corpus of D-038 (~/obfusk8-holdout.jsonl, outside the
repository) from a plain text file written by hand: one sentence per line,
each value to mask between square brackets, its type after a bar if it is not
a person's name:

    [xavier] est en train de rappeler le [06 12 34 56 78|PHONE].

Types: those of benchmarks/quality/run_quality_bench.py (PERSON by default).
Blank lines and lines starting with "#" are skipped. A bracket that is not a
value is written "\\[" or "\\]".

NOTHING OF THE CONTENT IS EVER PRINTED: only the numbers of sentences and of
values (in total and per type); an invalid line is reported by its number
only. The output is written with mode 600, replacing the previous file only
with --replace.

Usage: python3 -I tools/holdout/convert.py SOURCE.txt [--output PATH] [--replace]
"""

import argparse
import json
import os
import sys
from collections import Counter
from pathlib import Path
from typing import TypedDict

TYPES = ("PERSON", "LOCATION", "ADDRESS", "PHONE", "EMAIL", "DATE", "IBAN", "NIR", "CARD", "PATIENT_ID", "SECRET")
DEFAULT_TYPE = "PERSON"
PROBATIVE_SENTENCES = 30  # below: a measure on this corpus is not conclusive (human decision of 2026-12-20)


class Entity(TypedDict):
    start: int
    end: int
    type: str


class Record(TypedDict):
    id: str
    lang: str
    category: str
    variant: str
    text: str
    entities: list[Entity]


class LineError(ValueError):
    """An invalid line; the message never holds its content."""


def parse_line(line: str) -> tuple[str, list[Entity]]:
    """Returns the sentence without brackets and its values (start, end in code points, type)."""
    text: list[str] = []
    entities: list[Entity] = []
    value: list[str] | None = None
    i = 0
    while i < len(line):
        char = line[i]
        if char == "\\" and i + 1 < len(line) and line[i + 1] in "[]":
            (text if value is None else value).append(line[i + 1])
            i += 2
            continue
        if char == "[":
            if value is not None:
                raise LineError("nested bracket")
            value = []
        elif char == "]":
            if value is None:
                raise LineError("closing bracket without an opening one")
            raw = "".join(value)
            name, _, kind = raw.partition("|")
            kind = kind.strip() or DEFAULT_TYPE
            if kind not in TYPES:
                raise LineError("unknown type")
            if not name.strip() or name != name.strip():
                raise LineError("empty value, or spaces around a value")
            start = len("".join(text))
            text.append(name)
            entities.append({"start": start, "end": start + len(name), "type": kind})
            value = None
        else:
            (text if value is None else value).append(char)
        i += 1
    if value is not None:
        raise LineError("bracket not closed")
    if not entities:
        raise LineError("no value between brackets")
    return "".join(text), entities


def convert(source: Path) -> list[Record]:
    records: list[Record] = []
    for number, line in enumerate(source.read_text(encoding="utf-8").splitlines(), 1):
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        try:
            text, entities = parse_line(line.strip())
        except LineError as error:
            raise SystemExit(f"line {number}: {error}") from None
        records.append(
            {
                "id": f"h-{len(records) + 1:05d}",
                "lang": "fr",
                "category": "holdout",
                "variant": "manual",
                "text": text,
                "entities": entities,
            }
        )
    return records


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(description="Plain text with [values] -> holdout JSONL (D-038).")
    parser.add_argument("source", type=Path)
    parser.add_argument("--output", type=Path, default=Path("~/obfusk8-holdout.jsonl").expanduser())
    parser.add_argument("--replace", action="store_true", help="replace an existing output file")
    args = parser.parse_args(argv)
    records = convert(args.source)
    if not records:
        raise SystemExit("no sentence with a value")
    if args.output.exists() and not args.replace:
        raise SystemExit(f"{args.output} exists: --replace to overwrite it")
    fd = os.open(args.output, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as out:
        for record in records:
            out.write(json.dumps(record, ensure_ascii=False) + "\n")
    counts = Counter(entity["type"] for record in records for entity in record["entities"])
    print(
        f"{len(records)} phrase(s), {sum(counts.values())} valeur(s) : "
        + ", ".join(f"{kind} {n}" for kind, n in sorted(counts.items()))
    )
    if len(records) < PROBATIVE_SENTENCES:
        print("moins de 30 phrases : une mesure sur ce jeu ne sera pas probante")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))

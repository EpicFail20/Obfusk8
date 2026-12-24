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
Cost of a VERY frequent term the reviewer adds (D-092): a patient's name in
every paragraph of a long file, and the worst case of a document made of the
name only. Why: no count of occurrences is refused (a document the analysis
accepted is never blocked by its frequency); this measures what that costs
the single worker of `app` (1 CPU, 1 GB).

Measured, in process, on main's own functions (no analyzer, no network):
the index (normalization and folding of the whole document, built once per
job in the analysis' child process), a search, a second one, the answer's size (occurrences shown up to
MAX_TERM_OCCURRENCES_SHOWN), the memory kept per term, and the preparation of
the finalization (intervals by block). Synthetic text only.

Run in a throwaway container of the app image (see the D-092 report):
  docker run --rm --network none --read-only --tmpfs /tmp --tmpfs /data/tmp:uid=1000 \\
    --tmpfs /data/audit:uid=1000 -v "$PWD:/repo:ro" -w /tmp -e PYTHONPATH=/repo/app \\
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev /repo/benchmarks/documents/manual_terms_cost.py
"""

import json
import time
import tracemalloc

import main

main.ENABLE_MANUAL_TERMS = True  # the measured functions only work with the flag on

NAME = "Kélorn Vexit"
PARAGRAPH = f"Consultation du jour : {NAME} revu en service, traitement poursuivi, prochaine visite dans un mois. "


def case(label: str, cells: list[str]) -> None:
    blocks = [(f"{r}:0", text) for r, text in enumerate(cells)]
    started = time.perf_counter()
    data = main._term_search_data(blocks)  # in the analysis' child process
    index_seconds = time.perf_counter() - started
    job = {"kind": "csv", **data, "review": {"rows": [[text] for text in cells[: main.MAX_REVIEW_ROWS]]}}
    started = time.perf_counter()
    found = main._search_manual_term("0" * 32, job, NAME)
    first = time.perf_counter() - started
    started = time.perf_counter()
    main._search_manual_term("0" * 32, job, NAME.upper())  # same occurrences: the same term
    again = time.perf_counter() - started
    stored = job["manual_terms"][found["term_id"]]["occurrences"]
    kept_bytes = sum(len(a.tobytes()) for a in (stored.positions, stored.starts, stored.ends))
    started = time.perf_counter()
    _, count, _ = main._checked_manual_terms(job, found["term_id"], found["occurrences"][0]["id"])
    prepare = time.perf_counter() - started
    tracemalloc.start()
    index = main._term_search_data(blocks)["term_index"]
    index_mb = tracemalloc.get_traced_memory()[0] / 2**20
    tracemalloc.stop()
    del index
    print(
        json.dumps(
            {
                "cas": label,
                "caracteres": sum(map(len, cells)),
                "occurrences": found["count"],
                "surlignees": len(found["occurrences"]),
                "index_s_processus_fils": round(index_seconds, 2),
                "index_Mo": round(index_mb, 1),
                "recherche_s": round(first, 2),
                "seconde_recherche_s": round(again, 2),
                "garde_par_terme_Ko": round(kept_bytes / 1024, 1),
                "reponse_Ko": round(len(json.dumps(found)) / 1024, 1),
                "preparation_generation_s": round(prepare, 2),
                "a_masquer": count,
            },
            ensure_ascii=False,
        )
    )


# A long file: the name in every paragraph (one cell = one paragraph), about 2.5 million characters,
# beyond what the analysis accepts within MAX_DETECTION_SECONDS (90 s).
long_file = [PARAGRAPH] * (2_500_000 // len(PARAGRAPH))
case("dossier long, le nom dans chaque paragraphe", long_file)
# Worst case: the document is the name repeated, 5 000 cells (MAX_CSV_CELLS) of 500 characters.
case("pire cas, le nom seul répété", [(NAME + " ") * 38] * 5000)

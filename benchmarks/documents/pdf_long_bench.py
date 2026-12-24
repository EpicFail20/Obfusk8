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
Long PDFs (perf/pdf-longs): duration, peak memory, profile and an exact
snapshot of the PDF detection, to compare two versions of app/main.py.

It runs the steps of _handle_detect_pdf that decide the zones (page scan,
_detect_pdf, _cluster_detections) by importing the app/main.py found on
PYTHONPATH, against the real presidio-analyzer. Each document is processed
in a forked child: its peak RSS is the document's own.

The analyzer's answers can be recorded in a cache file (--cache): the second
version then receives byte for byte the same entities, so a difference in
the snapshot can only come from our code, and the profile shows our code
without the analyzer's variance. --no-analyzer-time leaves the cache out of
the durations (the analyzer time is reported separately).

Documents (synthetic, rebuilt identically on each run):
  dense-N     benchmarks/e2e text_pdf: 45 lines per page, a name and a
              phone number on every line (the EXT-75 worst case);
  ordinary-N  a realistic report: prose, a patient header, a few names,
              dates, cities and phone numbers per page;
  scanned-N   benchmarks/e2e scanned_pdf: every page an image (OCR);
  corpus      the PDF of doc_zones_snapshot (quality corpus), and every
              layout of pdf_localization_bench (fonts, ligatures,
              columns, invisible characters).

Snapshot: the detections in order (page, type, group key, rectangles,
weight), the localization report, the clusters (members as detection
indexes, display rectangle, types, group key) and the inserted-image sets;
compared in an order-free canonical form (see canonical() for why). Random ids are
left out. Nothing detected is printed; the snapshot file holds rectangles
and entity types, and the group key only as a truncated SHA-256.

  snapshot: python documents/pdf_long_bench.py run --out FILE [--cache FILE] [--profile DIR] [--only NAME,...]
  compare:  python documents/pdf_long_bench.py compare A.json B.json   (exit 1 on any difference)
  OCR:      python documents/pdf_long_bench.py ocr-parallel --pages 6 --workers 2   (no analyzer; run it
            under docker run --cpus 1, then --cpus 2: the gain of reading pages in parallel)

Run it like pdf_localization_bench.py (throwaway container of the app image,
backend network, code under test on PYTHONPATH, tmpfs volumes).
"""

import argparse
import cProfile
import hashlib
import json
import logging
import multiprocessing
import os
import random
import sys
import time
from pathlib import Path
from typing import Any

# The ceilings under test must not refuse the documents measured here, and the
# deadline must not cut a measurement. Set before main is imported.
os.environ.setdefault("MAX_DETECTION_SECONDS", "100000")
os.environ.setdefault("MAX_PDF_ANALYSIS_CHARS", "100000000")
os.environ.setdefault("MAX_PDF_PAGES", "1000")

import pymupdf as fitz

import main

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "e2e"))
sys.path.insert(0, str(HERE))
# Only document builders are taken from these modules (no network at import).
from e2e_documents_api import scanned_pdf, text_pdf  # noqa: E402

THEMES_LONG = ["", "medical"]
THEMES_CORPUS = ["", "medical", "it", "compta"]

_FIRST = ["Camille", "Mathis", "Inès", "Hugo", "Léa", "Nathan", "Chloé", "Théo", "Manon", "Lucas"]
_LAST = ["Faure", "Garnier", "Roussel", "Mercier", "Lambert", "Bonnet", "Fontaine", "Chevalier", "Robin", "Masson"]
_CITIES = ["Rennes", "Grenoble", "Toulouse", "Besançon", "Limoges", "Angers", "Poitiers", "Dijon"]
_PROSE = [
    "Le patient est revu en consultation de suivi après son hospitalisation.",
    "L'examen clinique retrouve un abdomen souple, non douloureux à la palpation.",
    "Les constantes sont stables, la tension artérielle est à 13/8, apyrétique.",
    "Le bilan biologique montre une créatinine normale et une CRP en baisse.",
    "Le traitement par amoxicilline est poursuivi pour une durée de sept jours.",
    "Une échographie de contrôle est programmée dans un délai de trois mois.",
    "Pas d'allergie médicamenteuse connue, pas d'antécédent chirurgical notable.",
    "Le patient rapporte une amélioration nette de la dyspnée depuis la sortie.",
    "La radiographie thoracique ne montre pas d'épanchement ni de foyer.",
    "Il est conseillé de reprendre une activité physique progressive et adaptée.",
    "Les résultats sont expliqués au patient, qui en comprend les enjeux.",
    "Un courrier est adressé au médecin traitant avec la synthèse du séjour.",
]


# Where the ordinary report names a colleague (every page) and an appointment (one page in three).
COLLEAGUE_LINE = 12
APPOINTMENT_LINE = 25


def ordinary_pdf(pages: int) -> bytes:
    """A long ordinary report: about 40 lines of prose per page (~2,600
    characters), a header naming the patient, and two or three other values
    (a colleague, a city, a date, a phone number) per page."""
    rng = random.Random(pages)  # noqa: S311 - a reproducible synthetic layout, nothing secret
    patient = "Camille Faure"
    doc = fitz.open()
    for number in range(pages):
        page = doc.new_page()
        lines = [f"Compte rendu fictif - Patient : {patient} - né le 12/03/1956 - page {number + 1}", ""]
        for line in range(38):
            lines.append(_PROSE[(number * 7 + line) % len(_PROSE)])
            if line == COLLEAGUE_LINE:
                colleague = f"{rng.choice(_FIRST)} {rng.choice(_LAST)}"
                lines.append(f"Avis demandé au Dr {colleague}, service de cardiologie de {rng.choice(_CITIES)}.")
            if line == APPOINTMENT_LINE and number % 3 == 0:
                lines.append(f"Rendez-vous le {1 + number % 28:02d}/04/2027, secrétariat au 02 99 {number:02d} 41 17.")
        for i, text in enumerate(lines):
            page.insert_text((40, 40 + 18 * i), text, fontsize=9)
    data: bytes = doc.tobytes()
    doc.close()
    return data


def corpus_documents() -> list[tuple[str, bytes, list[str]]]:
    """The PDFs of the existing document benches (offline builders)."""
    import doc_zones_snapshot  # noqa: PLC0415 - imported only when used (quality corpus files)
    import pdf_localization_bench  # noqa: PLC0415

    documents = [("zones-corpus", doc_zones_snapshot.make_pdf(doc_zones_snapshot.prompts()), THEMES_CORPUS)]
    for name, build in pdf_localization_bench.scenarios():
        documents.append((f"loc-{name}", build(), ["", "medical"]))
    return documents


def documents(only: set[str] | None) -> list[tuple[str, Any, list[str]]]:
    long_docs: list[tuple[str, Any, list[str]]] = [
        *((f"dense-{n}", lambda n=n: text_pdf(n), THEMES_LONG) for n in (20, 50, 100)),
        ("ordinary-100", lambda: ordinary_pdf(100), THEMES_LONG),
        *((f"scanned-{n}", lambda n=n: scanned_pdf(n), ["medical"]) for n in (10, 25, 50)),
    ]
    wanted = [d for d in long_docs if only is None or d[0] in only]
    if only is None or "corpus" in only:
        wanted += [(name, lambda data=data: data, themes) for name, data, themes in corpus_documents()]
    return wanted


class AnalyzerCache:
    """Wraps main._analyze_text: answers from the cache when the same text
    and theme were already analyzed, else asks the analyzer and records."""

    def __init__(self, entries: dict[str, list[dict]]) -> None:
        self.entries = entries
        self.added: dict[str, list[dict]] = {}
        self.analyzer_seconds = 0.0
        self.calls = 0
        self._real = main._analyze_text

    def __call__(self, text: str, theme: dict | None = None, **kwargs: Any) -> list[dict]:
        key = hashlib.sha256(json.dumps([text, theme, kwargs], sort_keys=True).encode()).hexdigest()
        self.calls += 1
        if key not in self.entries:
            started = time.perf_counter()
            self.entries[key] = self._real(text, theme=theme, **kwargs)
            self.analyzer_seconds += time.perf_counter() - started
            self.added[key] = self.entries[key]
        return [dict(e) for e in self.entries[key]]


def _digest(value: str | None) -> str | None:
    return hashlib.sha256(value.encode()).hexdigest()[:16] if value else None


def _round(rect: list[float]) -> list[float]:
    return [round(v, 4) for v in rect]


def snapshot_of(detections: list[dict], issues: dict, clusters: list[dict], inserted: dict) -> dict[str, Any]:
    index = {d["id"]: i for i, d in enumerate(detections)}
    return {
        "detections": [
            [
                d["page"],
                d["entity_type"],
                _digest(d.get("group_key")),
                _round(d["page_rect"]),
                _round(d["display_rect"]),
                d.get("weight", 1),
            ]
            for d in detections
        ],
        "issues": issues,
        "clusters": [
            [
                c["page"],
                _round(c["display_rect"]),
                c["entity_types"],
                [index[m] for m in c["member_ids"]],
                _digest(c.get("group_key")),
            ]
            for c in clusters
        ],
        "inserted": {k: sorted(v) for k, v in inserted.items()},
    }


def process(data: bytes, theme_name: str, profile_path: str | None) -> dict[str, Any]:
    """_handle_detect_pdf's zone steps on one document (in the child)."""
    theme = main.THEMES.get(theme_name) if theme_name else None
    doc = fitz.open(stream=data, filetype="pdf")
    profiler = cProfile.Profile() if profile_path else None
    started = time.perf_counter()
    try:
        if profiler:
            profiler.enable()
        image_pages, image_on_text_pages = main._scan_pdf_pages(doc)
        inserted: dict = {"read": set(), "small": set(), "without_text": set()}
        detections, issues = main._detect_pdf(
            doc,
            theme=theme,
            image_pages=frozenset(image_pages),
            pages_with_images=frozenset(image_on_text_pages),
            inserted=inserted,
        )
        detect_seconds = time.perf_counter() - started
        clusters = main._cluster_detections(detections)
        total_seconds = time.perf_counter() - started
        if profiler:
            profiler.disable()
            profiler.dump_stats(profile_path)
    finally:
        doc.close()
    return {
        "pages": len(fitz.open(stream=data, filetype="pdf")),
        "image_pages": len(image_pages),
        "detect_seconds": detect_seconds,
        "cluster_seconds": total_seconds - detect_seconds,
        "total_seconds": total_seconds,
        "detections": len(detections),
        "clusters": len(clusters),
        "snapshot": snapshot_of(detections, issues, clusters, inserted),
    }


def peak_rss_mb() -> float:
    """VmHWM of this process (getrusage is refused by the seccomp profile)."""
    for line in Path("/proc/self/status").read_text().splitlines():
        if line.startswith("VmHWM:"):
            return int(line.split()[1]) / 1024
    return 0.0


def _child(connection: Any, data: bytes, theme: str, entries: dict, profile_path: str | None) -> None:
    logging.getLogger().setLevel(logging.WARNING)  # main logs one line per analysis
    cache = AnalyzerCache(entries)
    main._analyze_text = cache  # type: ignore[assignment]
    result = process(data, theme, profile_path)
    result["analyzer_seconds"] = cache.analyzer_seconds
    result["analyzer_calls"] = cache.calls
    result["peak_rss_mb"] = peak_rss_mb()
    connection.send((result, cache.added))
    connection.close()


def run(args: argparse.Namespace) -> int:
    only = set(args.only.split(",")) if args.only else None
    cache_path = Path(args.cache) if args.cache else None
    entries: dict = json.loads(cache_path.read_text()) if cache_path and cache_path.exists() else {}
    context = multiprocessing.get_context("fork")
    out = Path(args.out)
    # Written after every document: a long run interrupted keeps what it measured, and starts again
    # after it (the labels already in the report are skipped).
    report: dict[str, Any] = json.loads(out.read_text()) if out.exists() else {}
    for name, build, themes in documents(only):
        if all(f"{name}/{theme or 'aucun'}" in report for theme in themes):
            continue
        data = build()
        for theme in themes:
            label = f"{name}/{theme or 'aucun'}"
            if label in report:
                continue
            profile_path = str(Path(args.profile) / f"{label.replace('/', '__')}.prof") if args.profile else None
            # A pipe, not a Queue: no POSIX semaphore under the seccomp profile.
            receiver, sender = context.Pipe(duplex=False)
            child = context.Process(target=_child, args=(sender, data, theme, entries, profile_path))
            child.start()
            sender.close()
            result, added = receiver.recv()
            child.join()
            entries.update(added)
            report[label] = result
            print(
                f"{label:42s} {result['pages']:4d} p. {result['detections']:6d} dét. {result['clusters']:6d} zones "
                f"{result['total_seconds']:8.2f} s (regroupement {result['cluster_seconds']:.2f} s, "
                f"analyseur {result['analyzer_seconds']:.2f} s) {result['peak_rss_mb']:7.0f} Mo",
                flush=True,
            )
            if cache_path:
                cache_path.write_text(json.dumps(entries))
            out.write_text(json.dumps(report, sort_keys=True))
    return 0


def canonical(snapshot: dict[str, Any]) -> dict[str, Any]:
    """The snapshot as what decides the result, in an order-free form:
    - exact copies of a detection (same page, type, group key and
      rectangles) merged, their weights added: since perf/pdf-longs
      _detect_pdf no longer creates these copies, it counts them in a
      "weight" (an older snapshot has none: 1);
    - detections sorted, each zone given as the sorted set of its merged
      members, zones sorted.
    Order-free because the order of pass 2 already changed from one run of the
    SAME code to the next: _name_variants returns a set, iterated in the order
    of Python's per-process string hashing (measured: 18 of the 24 corpus
    cases ordered differently between PYTHONHASHSEED=1 and 2 on the previous
    code, 0 differences once the order is left out). Zones, their members, their
    group keys, the weighted counts and the localization report stay compared
    exactly."""
    keys = [json.dumps(detection[:5]) for detection in snapshot["detections"]]
    weights: dict[str, int] = {}
    for key, detection in zip(keys, snapshot["detections"], strict=True):
        weights[key] = weights.get(key, 0) + (detection[5] if len(detection) > 5 else 1)  # noqa: PLR2004 - older: 5 fields
    clusters = sorted(
        json.dumps([*cluster[:3], sorted({keys[m] for m in cluster[3]}), cluster[4]])
        for cluster in snapshot["clusters"]
    )
    return {**snapshot, "detections": sorted(weights.items()), "clusters": clusters}


def compare(args: argparse.Namespace) -> int:
    reference = json.loads(Path(args.reference).read_text())
    current = json.loads(Path(args.current).read_text())
    differences = 0
    for label in sorted(set(reference) | set(current)):
        if label not in reference or label not in current:
            print(f"[ABSENT] {label}")
            differences += 1
            continue
        # --ordered (EXT-92): the snapshots as they are, detection order included.
        prepare = (lambda snapshot: snapshot) if args.ordered else canonical
        ref_canonical, cur_canonical = prepare(reference[label]["snapshot"]), prepare(current[label]["snapshot"])
        same = ref_canonical == cur_canonical
        ref_s, cur_s = reference[label]["total_seconds"], current[label]["total_seconds"]
        print(
            f"[{'IDENTIQUE' if same else 'DIFFÉRENT'}] {label:42s} {ref_s:8.2f} s -> {cur_s:8.2f} s, "
            f"{reference[label]['peak_rss_mb']:6.0f} -> {current[label]['peak_rss_mb']:6.0f} Mo"
        )
        if not same:
            differences += 1
            for key in ("detections", "issues", "clusters", "inserted"):
                if ref_canonical[key] != cur_canonical[key]:
                    print(f"    différence dans : {key}")
    print(f"{differences} différence(s)")
    return 1 if differences else 0


def _read_one(args: tuple[bytes, int]) -> tuple[int, float]:
    """One scanned page read as _read_image_page does (render, double
    reading by page_reading): number of words, seconds."""
    data, index = args
    doc = fitz.open(stream=data, filetype="pdf")
    try:
        started = time.perf_counter()
        _, spans, _ = main._read_image_page(doc[index], index)
        return len(spans), time.perf_counter() - started
    finally:
        doc.close()


def ocr_parallel(args: argparse.Namespace) -> int:
    """Duration of reading `--pages` scanned pages one after the other, then
    by `--workers` processes at once (forked, as the document child would),
    with the same words read. Run under --cpus 1 and --cpus 2."""
    data = scanned_pdf(args.pages)
    jobs = [(data, i) for i in range(args.pages)]
    started = time.perf_counter()
    serial = [_read_one(job) for job in jobs]
    serial_seconds = time.perf_counter() - started
    context = multiprocessing.get_context("fork")
    started = time.perf_counter()
    # Processes and pipes, not a Pool: no POSIX semaphore under the seccomp profile.
    workers = []
    for worker in range(args.workers):
        receiver, sender = context.Pipe(duplex=False)
        mine = jobs[worker :: args.workers]
        process = context.Process(target=lambda c=sender, m=mine: c.send([_read_one(job) for job in m]))
        process.start()
        sender.close()
        workers.append((receiver, process))
    results = [receiver.recv() for receiver, _ in workers]
    for _, process in workers:
        process.join()
    parallel = [results[i % args.workers][i // args.workers] for i in range(args.pages)]
    parallel_seconds = time.perf_counter() - started
    same = [w for w, _ in serial] == [w for w, _ in parallel]
    print(
        f"{args.pages} page(s) : en série {serial_seconds:.1f} s ({serial_seconds / args.pages:.2f} s/page), "
        f"{args.workers} processus {parallel_seconds:.1f} s ({parallel_seconds / args.pages:.2f} s/page), "
        f"gain x{serial_seconds / parallel_seconds:.2f}, mêmes mots : {same}"
    )
    return 0 if same else 1


def main_cli() -> int:
    parser = argparse.ArgumentParser()
    sub = parser.add_subparsers(dest="command", required=True)
    run_parser = sub.add_parser("run")
    run_parser.add_argument("--out", required=True)
    run_parser.add_argument("--cache")
    run_parser.add_argument("--profile")
    run_parser.add_argument("--only")
    compare_parser = sub.add_parser("compare")
    compare_parser.add_argument("reference")
    compare_parser.add_argument("current")
    compare_parser.add_argument(
        "--ordered", action="store_true", help="the order of the detections counts too (EXT-92)"
    )
    ocr_parser = sub.add_parser("ocr-parallel")
    ocr_parser.add_argument("--pages", type=int, default=6)
    ocr_parser.add_argument("--workers", type=int, default=2)
    args = parser.parse_args()
    return {"run": run, "compare": compare, "ocr-parallel": ocr_parallel}[args.command](args)


if __name__ == "__main__":
    sys.exit(main_cli())

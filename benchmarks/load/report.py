# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Tables of a load test run (D-096) from agents_load.py's events and
host_monitor.py's samples.

Usage: python3 benchmarks/load/report.py <directory>/<run name>
"""

import json
import sys
from collections import Counter
from itertools import pairwise
from pathlib import Path
from typing import Any

Event = dict[str, Any]


def lines(path: Path) -> list[Event]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]


def ranks(values: list[float]) -> str:
    """Median, 95th percentile (nearest rank) and maximum."""
    if not values:
        return "—"
    ordered = sorted(values)
    p95 = ordered[max(0, -(-95 * len(ordered) // 100) - 1)]
    return f"méd. {ordered[(len(ordered) - 1) // 2]:.2f}  p95 {p95:.2f}  max {ordered[-1]:.2f}  (n={len(ordered)})"


def main() -> int:
    base = sys.argv[1]
    events, samples = lines(Path(base + ".events.jsonl")), lines(Path(base + ".host.jsonl"))
    marks = [(e["phase"], e["t"], e["generator_cpu"]) for e in events if e["what"] == "phase"]
    for (phase, start, cpu), (_, end, cpu_end) in pairwise(marks):
        mine = [e for e in events if e["phase"] == phase]
        print(f"\n== {phase} : {end - start:.0f} s, générateur {(cpu_end - cpu) / (end - start):.2f} CPU")
        for pages in sorted({e["pages"] for e in mine if e["what"] == "ready"}):
            ready = [e for e in mine if e["what"] == "ready" and e["pages"] == pages]
            print(f"  prêt, {pages} pages (s)     : {ranks([e['seconds'] for e in ready])}")
            print(f"    dont file (s)          : {ranks([e.get('queued', 0.0) for e in ready])}")
        for what in ("upload", "previews", "generated", "prompt", "deferred"):
            found = [e for e in mine if e["what"] == what]
            if found:
                print(f"  {what:<26} : {ranks([e['seconds'] for e in found])}")
        inside = [e for e in events if start <= e["t"] < end]
        done = sum(e["pages"] for e in inside if e["what"] == "ready" and e["status"] == 200)
        print(f"  pages analysées par minute : {done * 60 / (end - start):.0f}")
        print(
            f"  documents ouverts, max     : {max((e['documents'] for e in inside if e['what'] == 'open'), default=0)}"
        )
        for what in ("upload", "ready", "generated", "downloaded", "prompt", "web"):
            statuses = Counter((e.get("step", ""), e["status"], e.get("by", "")) for e in mine if e["what"] == what)
            if statuses:
                print(
                    f"  statuts {what:<18} : "
                    + ", ".join(f"{' '.join(map(str, k)).strip()} ×{n}" for k, n in sorted(statuses.items()))
                )
        odd = Counter(
            e["what"]
            for e in inside
            if e["what"] in ("document_failed", "connection_error", "poll_refused", "fill_refused")
        )
        odd["preview_refused"] = sum(e["refused"] for e in mine if "refused" in e)
        print(f"  anomalies                  : {dict(+odd)}")
        span = [s for s in samples if start <= s["t"] < end]
        if len(span) < 2:
            continue
        first, last = span[0], span[-1]
        busy = 1 - (last["host"]["idle"] - first["host"]["idle"]) / (last["host"]["total"] - first["host"]["total"])
        steal = (last["host"]["steal"] - first["host"]["steal"]) / (last["host"]["total"] - first["host"]["total"])
        free = min(s["host"]["available_mb"] for s in span)
        print(f"  hôte : occupé {busy:.0%}, volé {steal:.1%}, mémoire disponible min {free} Mio")
        for name in sorted(k for k in first if k not in ("t", "host") and k in last):
            seen = [s[name] for s in span if name in s]
            seconds = last["t"] - first["t"]
            cpu_used = (last[name]["cpu_usec"] - first[name]["cpu_usec"]) / 1e6 / seconds
            throttled = (last[name]["throttled_usec"] - first[name]["throttled_usec"]) / 1e6 / seconds
            used, current = (max(s[key] for s in seen) / 2**20 for key in ("used", "current"))
            print(
                f"  {name:<30} CPU moy. {cpu_used:.2f} (bridé {throttled:.2f})  mémoire max {used:.0f} Mio"
                f" (avec cache {current:.0f})  tâches max {max(s['pids'] for s in seen)}  OOM {seen[-1]['oom_kill']}"
            )
    return 0


if __name__ == "__main__":
    sys.exit(main())

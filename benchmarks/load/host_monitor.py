# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
Samples, ON THE HOST, the CPU and memory of every container of the stack and
of the load generator, one JSON line per second (load test, D-096): cgroup v2
files only, nothing runs in the containers.

`used` is what the kernel cannot take back (anon + shmem + kernel); `current`
also counts the page cache, which it reclaims before any out-of-memory kill.

Safety: below --min-free-mb of available host memory (no swap on the lab VM,
EXT-25), the load generator is killed and the monitor says so.

Usage: python3 benchmarks/load/host_monitor.py <output.jsonl> [--min-free-mb 1500]
Stops on SIGTERM/SIGINT.
"""

import argparse
import json
import signal
import subprocess
import sys
import time
from pathlib import Path

GENERATOR = "obfusk8-load"
CGROUP = Path("/sys/fs/cgroup/system.slice")


def containers() -> dict[str, Path]:
    listed = subprocess.run(
        ["docker", "ps", "--no-trunc", "--format", "{{.Names}} {{.ID}}"], capture_output=True, text=True, check=True
    )
    pairs = (line.split() for line in listed.stdout.splitlines())
    return {name: CGROUP / f"docker-{ident}.scope" for name, ident in pairs if name.startswith("obfusk8")}


def keyed(path: Path) -> dict[str, int]:
    return {key: int(value) for key, value in (line.split() for line in path.read_text().splitlines())}


def sample(group: Path) -> dict[str, int]:
    stat = keyed(group / "memory.stat")
    return {
        "cpu_usec": keyed(group / "cpu.stat")["usage_usec"],
        "throttled_usec": keyed(group / "cpu.stat").get("throttled_usec", 0),
        "used": stat["anon"] + stat["shmem"] + stat["kernel"],
        "current": int((group / "memory.current").read_text()),
        "pids": int((group / "pids.current").read_text()),
        "oom_kill": keyed(group / "memory.events")["oom_kill"],
    }


def host() -> dict[str, float]:
    cpu = [int(v) for v in Path("/proc/stat").read_text().splitlines()[0].split()[1:9]]
    memory = {
        line.split(":")[0]: int(line.split()[1])
        for line in Path("/proc/meminfo").read_text().splitlines()
        if ":" in line
    }
    return {"idle": cpu[3] + cpu[4], "steal": cpu[7], "total": sum(cpu), "available_mb": memory["MemAvailable"] // 1024}


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("output", type=Path)
    parser.add_argument("--min-free-mb", type=int, default=1500)
    args = parser.parse_args()
    stop: list[int] = []
    for number in (signal.SIGTERM, signal.SIGINT):
        signal.signal(number, lambda received, _frame: stop.append(received))
    groups: dict[str, Path] = {}
    with args.output.open("a", encoding="utf-8") as out:
        ticks = 0
        while not stop:
            if ticks % 10 == 0:
                groups = containers()
            ticks += 1
            line: dict[str, object] = {"t": time.time(), "host": host()}
            for name, group in groups.items():
                try:
                    line[name] = sample(group)
                except OSError:
                    continue  # container just stopped: gone from the next listing
            out.write(json.dumps(line) + "\n")
            out.flush()
            if host()["available_mb"] < args.min_free_mb:
                subprocess.run(["docker", "kill", GENERATOR], capture_output=True, check=False)
                print("ARRÊT : mémoire de l'hôte trop basse, générateur de charge tué", flush=True)
                return 1
            time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())

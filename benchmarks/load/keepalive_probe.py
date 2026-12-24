# Copyright (C) 2026 CARROLAGGI Xavier
# SPDX-License-Identifier: AGPL-3.0-or-later
"""
EXT-98: POST requests sent through Traefik each time a connection to `app` has
been idle for about uvicorn's keep-alive (5 s by default). Counts the statuses.
Run by keepalive_probe.sh, once per keep-alive value, with the same load.

Usage: python keepalive_probe.py <url> <idle seconds> <duration seconds>
"""

import collections
import random
import sys
import threading
import time

import requests

WORKERS = 60


def main() -> int:
    url, idle, duration = sys.argv[1], float(sys.argv[2]), float(sys.argv[3])
    statuses: collections.Counter[int] = collections.Counter()
    end = time.monotonic() + duration

    def work() -> None:
        with requests.Session() as session:
            while time.monotonic() < end:
                statuses[session.post(url, data=b"x", timeout=30).status_code] += 1
                time.sleep(idle + random.uniform(-0.004, 0.004))

    workers = [threading.Thread(target=work) for _ in range(WORKERS)]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join()
    print(f"{url} : {dict(sorted(statuses.items()))}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

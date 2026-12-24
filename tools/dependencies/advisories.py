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
Security advisories published by the projects themselves (GitHub), for the
packages of the two production locks (D-085). On 2026-12-21, trivy, the PyPI
API and OSV reported nothing while starlette, urllib3, fastapi and lxml had
published HIGH advisories affecting the versions in service: those databases
lag behind, and no scanner sees a library bundled in a wheel (libxml2 in
lxml, MuPDF in PyMuPDF).

Also prints the lines of the release notes that mention security: some fixes
have no advisory in the list. A person reads the result; nothing is decided
here. Public package names and versions only are sent.

Usage: python3 -I tools/dependencies/advisories.py [LOCK ...]
Exit code 1 when a version in service is affected by a published advisory.
Unauthenticated GitHub API: 60 requests an hour, two per package.
"""

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

LOCKS = ("app/requirements.lock", "presidio/analyzer-build/requirements.lock")
# Exposed to what users send, or bundling a C library. Others: trivy and OSV.
REPOSITORIES = {
    "anyio": "agronholm/anyio",
    "fastapi": "fastapi/fastapi",
    "flask": "pallets/flask",
    "gunicorn": "benoitc/gunicorn",
    "h11": "python-hyper/h11",
    "httptools": "MagicStack/httptools",
    "jinja2": "pallets/jinja",
    "lxml": "lxml/lxml",
    "numpy": "numpy/numpy",
    "pillow": "python-pillow/Pillow",
    "pydantic": "pydantic/pydantic",
    "pymupdf": "pymupdf/PyMuPDF",
    "python-multipart": "Kludex/python-multipart",
    "pyyaml": "yaml/pyyaml",
    "regex": "mrabarnett/mrab-regex",
    "requests": "psf/requests",
    "spacy": "explosion/spaCy",
    "starlette": "Kludex/starlette",
    "urllib3": "urllib3/urllib3",
    "uvicorn": "Kludex/uvicorn",
    "websockets": "python-websockets/websockets",
    "werkzeug": "pallets/werkzeug",
}
_SECURITY = re.compile(r"CVE-|GHSA-|security|vulnerab", re.IGNORECASE)


def version(text: str) -> tuple[int, ...]:
    return tuple(int(n) for n in re.findall(r"\d+", text)[:4])


def fetch(path: str) -> list[dict]:
    request = urllib.request.Request(
        f"https://api.github.com/repos/{path}", headers={"User-Agent": "dependency-check", "Accept": "application/json"}
    )
    with urllib.request.urlopen(request, timeout=30) as response:  # noqa: S310 - constant https URL
        return json.load(response)


def affected(current: str, ranges: str, patched: str = "") -> bool:
    """`ranges` as GitHub writes them: ">= 1.0, < 1.2". A version at or past
    `patched` is never affected: some projects write a range with no upper
    bound (lxml GHSA-23p9-v872-36p9, ">= 6.0.0", fixed in 6.2.0)."""
    checks = {
        "<": lambda a, b: a < b,
        "<=": lambda a, b: a <= b,
        ">": lambda a, b: a > b,
        ">=": lambda a, b: a >= b,
        "=": lambda a, b: a == b,
    }
    bounds = re.findall(r"(<=|>=|<|>|=)\s*([\w.]+)", ranges)
    mine = version(current) + (0,) * 4
    if patched and mine[:4] >= (version(patched) + (0,) * 4)[:4]:
        return False
    return bool(bounds) and all(checks[op](mine[:4], (version(b) + (0,) * 4)[:4]) for op, b in bounds)


def main() -> int:
    in_service: dict[str, set[str]] = {}
    for lock in sys.argv[1:] or LOCKS:
        for name, number in re.findall(
            r"^([\w.-]+)==([^\s\\;]+)", Path(lock).read_text(encoding="utf-8"), re.MULTILINE
        ):
            in_service.setdefault(name.lower().replace("_", "-"), set()).add(number)
    found = failed = 0
    for name, repository in REPOSITORIES.items():
        for current in sorted(in_service.get(name, ())):
            try:
                advisories = fetch(f"{repository}/security-advisories?per_page=50")
                releases = fetch(f"{repository}/releases?per_page=30")
            except (urllib.error.URLError, ValueError) as exc:
                failed += 1
                print(f"{name} {current}: NOT CHECKED ({exc})")
                continue
            for item in advisories:
                for entry in item["vulnerabilities"]:
                    if affected(
                        current, entry.get("vulnerable_version_range") or "", entry.get("patched_versions") or ""
                    ):
                        found += 1
                        print(
                            f"{name} {current}: {item['severity']} {item['ghsa_id']} {item['cve_id'] or ''} "
                            f"-> {entry.get('patched_versions') or 'no fix'}: {item['summary']}"
                        )
                        break
            for release in releases:
                if release["prerelease"] or version(release["tag_name"]) <= version(current):
                    continue
                for line in (release["body"] or "").splitlines():
                    if _SECURITY.search(line):
                        print(f"  note {name} {release['tag_name']}: {line.strip()[:160]}")
    print(f"{found} advisory(ies) on versions in service, {failed} package(s) not checked")
    return 1 if found or failed else 0


if __name__ == "__main__":
    sys.exit(main())

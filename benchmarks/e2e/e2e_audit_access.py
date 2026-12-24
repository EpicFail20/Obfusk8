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
D-086 (decision of 2026-12-22): GET /api/audit answers the members of
AUDIT_ADMIN_GROUPS only, through Traefik and oauth2-proxy.

Lab stack, AUDIT_ADMIN_GROUPS=/SG-Anonymiseur-Audit and the administrator
account in that group (keycloak/lab/apply-audit-admin.sh). Accounts by label:
BENCH_AUDIT_AGENT (default compte-1), BENCH_AUDIT_ADMIN (default compte-3).
Checks: no session, no log; an agent gets 403, sees no entry and stays signed
in (no oauth2-errors on the route, EXT-57); an agent forging the groups
header (and the identity header) still gets 403; the administrator reads the
log. Mode `closed` (stack started with AUDIT_ADMIN_GROUPS empty): the
administrator gets 403 too. Nothing of an account is printed.

Usage (throwaway client container, as e2e_auth_errors.py):
  ... benchmarks/e2e/e2e_audit_access.py [open|closed]
"""

import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from obfusk8_client import BASE_URL, VERIFY_TLS, login, read_accounts

HTTP_OK = 200
HTTP_ACCEPTED = 202
HTTP_FORBIDDEN = 403
ADMIN_GROUP = "/SG-Anonymiseur-Audit"
FAILURES: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"{'OK   ' if ok else 'ECHEC'} {label}{f' ({detail})' if detail else ''}")
    if not ok:
        FAILURES.append(label)


def account(variable: str, default: str) -> tuple[str, str]:
    label = os.environ.get(variable, default)
    for name, user, password in read_accounts():
        if name == label:
            return user, password
    raise SystemExit(f"{label} not found in the accounts file")


def audit(session: requests.Session, **headers: str) -> requests.Response:
    return session.get(f"{BASE_URL}/api/audit?n=5", headers=headers, timeout=30, allow_redirects=False)


def main() -> int:
    mode = sys.argv[1] if len(sys.argv) > 1 else "open"
    anonymous = requests.Session()
    anonymous.verify = VERIFY_TLS
    response = audit(anonymous)
    check(
        "sans session : pas de journal",
        response.status_code != HTTP_OK and "entries" not in response.text,
        f"HTTP {response.status_code}",
    )

    agent = login(*account("BENCH_AUDIT_AGENT", "compte-1"))
    response = audit(agent)
    check("agent : 403", response.status_code == HTTP_FORBIDDEN, f"HTTP {response.status_code}")
    check("agent : aucune entrée", "entries" not in response.text)
    still = agent.get(f"{BASE_URL}/oauth2/auth", timeout=30, allow_redirects=False).status_code
    check("agent : toujours connecté après le refus", still == HTTP_ACCEPTED, f"/oauth2/auth HTTP {still}")
    forged = {"X-Auth-Request-Groups": ADMIN_GROUP}
    for label, headers in (
        ("groupes", forged),
        ("groupes et identité", {**forged, "X-Auth-Request-User": "sub-forge"}),
    ):
        response = audit(agent, **headers)
        check(
            f"agent, en-tête forgé ({label}) : 403",
            response.status_code == HTTP_FORBIDDEN,
            f"HTTP {response.status_code}",
        )

    admin = login(*account("BENCH_AUDIT_ADMIN", "compte-3"))
    response = audit(admin)
    if mode == "closed":
        check(
            "variable vide : administrateur refusé (403)",
            response.status_code == HTTP_FORBIDDEN,
            f"HTTP {response.status_code}",
        )
    else:
        entries = response.json().get("entries") if response.status_code == HTTP_OK else None
        check("administrateur : journal lu", isinstance(entries, list), f"HTTP {response.status_code}")
    print(f"{len(FAILURES)} échec(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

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
EXT-43 (passe finale, D-078): no sign-in path answers 500, and an account
without a verified e-mail gets a clean refusal (403) whose page says why.

Lab stack. The account without e-mail is the one named by
BENCH_NO_EMAIL_ACCOUNT (default compte-4) in BENCH_ACCOUNTS_FILE; if no such
account exists, that check is skipped and said so (never a failure). Nothing
of an account (name, password, e-mail) is printed.

Usage (throwaway client container of the app image, lab CA trusted):
  docker run --rm -e REQUESTS_CA_BUNDLE=/ca.crt -v ~/.obfusk8-lab-ca/ca.crt:/ca.crt:ro \\
    -e BENCH_RESOLVE_ADDRESS=192.168.1.35 -e BENCH_ACCOUNTS_FILE=/accounts \\
    -v ~/.obfusk8-test-accounts:/accounts:ro -v "$PWD:/repo:ro" -w /repo \\
    --entrypoint python ghcr.io/epicfail20/obfusk8-app:0.2.0-dev benchmarks/e2e/e2e_auth_errors.py
"""

import html
import os
import re
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from obfusk8_client import BASE_URL, VERIFY_TLS, read_accounts

HTTP_FORBIDDEN = 403
HTTP_SERVER_ERROR = 500
EXPLANATION = "adresse de courriel vérifiée"
FAILURES: list[str] = []

# Every path of the sign-in flow, well formed or not (forged by hand: a visitor may send anything).
PATHS = (
    "/oauth2/callback",
    "/oauth2/callback?error=access_denied",
    "/oauth2/callback?code=abc&state=def",
    "/oauth2/callback?code=abc&state=" + "x" * 50 + ":/",
    "/oauth2/callback?code=&state=",
    "/oauth2/callback?state=%00%ff",
    "/oauth2/sign_in",
    "/oauth2/start",
    "/oauth2/start?rd=https://ailleurs.example/",
    "/oauth2/sign_out",
    "/oauth2/userinfo",
    "/oauth2/auth",
    "/oauth2/inconnu",
)


def check(label: str, ok: bool, observed: object) -> None:
    print(f"{'OK  ' if ok else 'ECHEC'} {label} : {observed}")
    if not ok:
        FAILURES.append(label)


def no_server_error() -> None:
    session = requests.Session()
    session.verify = VERIFY_TLS
    for path in PATHS:
        status = session.get(BASE_URL + path, timeout=30, allow_redirects=False).status_code
        check(f"Pas de 500 : {path[:48]}", status < HTTP_SERVER_ERROR, status)


def account_without_email() -> None:
    wanted = os.environ.get("BENCH_NO_EMAIL_ACCOUNT", "compte-4")
    account = next((a for a in read_accounts() if a[0] == wanted), None)
    if account is None:
        print(f"IGNORÉ compte sans courriel : {wanted} absent du fichier des comptes")
        return
    session = requests.Session()
    session.verify = VERIFY_TLS
    page = session.get(f"{BASE_URL}/oauth2/start?rd=%2F", timeout=30)
    form = re.search(r'<form[^>]+id="kc-form-login"[^>]+action="([^"]+)"', page.text)
    if form is None:
        check("Compte sans courriel : formulaire de connexion", False, page.status_code)
        return
    answer = session.post(
        html.unescape(form.group(1)),
        data={"username": account[1], "password": account[2], "credentialId": ""},
        timeout=30,
    )
    check(
        "Compte sans courriel : refus propre (403, pas de 500)",
        answer.status_code == HTTP_FORBIDDEN,
        answer.status_code,
    )
    check("Compte sans courriel : la page dit pourquoi", EXPLANATION in answer.text, "explication présente")
    check(
        "Compte sans courriel : aucune version d'oauth2-proxy affichée", "OAuth2 Proxy v" not in answer.text, "EXT-44"
    )
    check(
        "Compte sans courriel : aucune session ouverte",
        session.get(f"{BASE_URL}/oauth2/auth", timeout=30).status_code != 202,
        "pas de 202",
    )


def main() -> int:
    no_server_error()
    account_without_email()
    print(f"{len(FAILURES)} échec(s)")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())

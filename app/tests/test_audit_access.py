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
Audit log consultation reserved to administrators (decision of 2026-12-22,
D-086): GET /api/audit answers only a caller one of whose groups, as
oauth2-proxy passes them (X-Auth-Request-Groups), is listed in
AUDIT_ADMIN_GROUPS; closed (403) when the variable is empty. A header forged
by the client is removed by Traefik's forwardAuth: checked on the stack by
benchmarks/e2e/e2e_audit_access.py.
"""

import json
import os
from pathlib import Path

import audit_access
import pytest
from fastapi import HTTPException, Request

import main

ADMINS = "/SG-Anonymiseur-Audit"


def _request(user: str = "sub-agent", groups: str | None = None, query: bytes = b"") -> Request:
    headers = [(b"x-auth-request-user", user.encode())]
    if groups is not None:
        headers.append((b"x-auth-request-groups", groups.encode()))
    return Request({"type": "http", "headers": headers, "query_string": query})


# --- audit_access.py -----------------------------------------------------------


def test_variable_vide_ou_absente_aucun_administrateur() -> None:
    assert audit_access.admin_groups_from_env({}) == frozenset()
    assert audit_access.admin_groups_from_env({"AUDIT_ADMIN_GROUPS": " , ,"}) == frozenset()


def test_variable_lue_sans_espaces() -> None:
    groups = audit_access.admin_groups_from_env({"AUDIT_ADMIN_GROUPS": f" {ADMINS} , 6b1c-guid "})
    assert groups == frozenset({ADMINS, "6b1c-guid"})


@pytest.mark.parametrize(
    "value",
    ["/SG\nAdmins", "/SG\u200bAdmins", "x" * (audit_access.MAX_GROUP_CHARS + 1), ",".join(["g"] * 51)],
)
def test_variable_invalide_refusee_au_demarrage(value: str) -> None:
    with pytest.raises(audit_access.AuditAccessConfigError):
        audit_access.admin_groups_from_env({"AUDIT_ADMIN_GROUPS": value})


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        (ADMINS, True),
        (f"/SG-Anonymiseur-Utilisateurs,{ADMINS}", True),
        (f"/SG-Anonymiseur-Utilisateurs, {ADMINS}", True),
        ("/SG-Anonymiseur-Utilisateurs", False),
        ("", False),
        # Exact comparison: neither a prefix, a substring nor another case.
        (f"{ADMINS}-x", False),
        (ADMINS[:-1], False),
        (ADMINS.lower(), False),
    ],
)
def test_appartenance_exacte(header: str, expected: bool) -> None:
    assert audit_access.is_audit_admin(header, frozenset({ADMINS})) is expected


def test_aucun_groupe_configure_personne_n_est_administrateur() -> None:
    assert audit_access.is_audit_admin(ADMINS, frozenset()) is False
    assert audit_access.is_audit_admin(",", frozenset()) is False


# --- GET /api/audit ----------------------------------------------------------------


@pytest.fixture
def audit_log(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setattr(main, "AUDIT_DIR", tmp_path)
    monkeypatch.setattr(main, "AUDIT_ADMIN_GROUPS", frozenset({ADMINS}))
    entries = [{"user": "sub-autre-agent", "entities": 3}, {"user": "sub-agent", "entities": 1}]
    (tmp_path / "audit.log").write_text("".join(json.dumps(e) + "\n" for e in entries), encoding="utf-8")


def test_administrateur_lit_le_journal(audit_log: None) -> None:
    response = main.read_audit_log(_request(user="sub-admin", groups=f"/SG-Anonymiseur-Utilisateurs,{ADMINS}"))
    assert response.status_code == 200
    assert len(json.loads(response.body)["entries"]) == 2


def test_agent_refuse_sans_rien_voir(audit_log: None) -> None:
    with pytest.raises(HTTPException) as refused:
        main.read_audit_log(_request(groups="/SG-Anonymiseur-Utilisateurs"))
    assert refused.value.status_code == 403
    assert refused.value.detail == main.STRINGS["audit_forbidden"]
    assert "sub-autre-agent" not in str(refused.value.detail)


def test_agent_sans_en_tete_de_groupes_refuse(audit_log: None) -> None:
    with pytest.raises(HTTPException) as refused:
        main.read_audit_log(_request())
    assert refused.value.status_code == 403


def test_variable_vide_route_fermee_meme_pour_un_administrateur(
    audit_log: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(main, "AUDIT_ADMIN_GROUPS", frozenset())
    with pytest.raises(HTTPException) as refused:
        main.read_audit_log(_request(user="sub-admin", groups=ADMINS))
    assert refused.value.status_code == 403


def test_identite_vide_refusee_avant_les_groupes(audit_log: None) -> None:
    with pytest.raises(HTTPException) as refused:
        main.read_audit_log(_request(user=" ", groups=ADMINS))
    assert refused.value.status_code == 403


def test_refus_journalise_sans_identite_ni_groupes(audit_log: None, caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(HTTPException):
        main.read_audit_log(_request(user="sub-agent-x", groups="/SG-groupe-y"))
    assert "refused" in caplog.text
    assert "sub-agent-x" not in caplog.text and "SG-groupe-y" not in caplog.text


def test_la_route_reste_derriere_son_propre_routeur() -> None:
    """CLAUDE.md §1: a route that may answer 403 never sits behind
    oauth2-errors (EXT-57, the agent would be signed out)."""
    compose = (Path(os.environ["OBFUSK8_REPO"]) / "docker-compose.yml").read_text(encoding="utf-8")
    assert "routers.app-audit.rule=Host(`${APP_DOMAIN}`) && Path(`/api/audit`)" in compose
    middlewares = (
        next(line for line in compose.splitlines() if "routers.app-audit.middlewares=" in line)
        .split("=", 1)[1]
        .rstrip('"')
    )
    assert "oauth2-errors" not in middlewares
    assert middlewares.startswith("doc-auth-errors,strip-authorization,oidc-auth,")
    assert middlewares.endswith(",gateway-secret@file")
    assert "X-Auth-Request-Groups" in next(
        line for line in compose.splitlines() if "oidc-auth.forwardauth.authResponseHeaders=" in line
    )

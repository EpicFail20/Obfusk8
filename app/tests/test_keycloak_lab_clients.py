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
D-074 (human decision of 2026-12-20): no wildcard in a redirect URI of the
lab's OIDC clients (keycloak/lab/*.json, applied by apply-clients.sh). Every
redirect and post-logout redirect URI is exact; a Firefox one is
https://<hex SHA-1 of the Gecko id>.extensions.allizom.org/ (the lab's Gecko
id: obfusk8-lab@obfusk8.lab.local, extension D-029).

The files are read from the repository (OBFUSK8_REPO, mounted read-only by
app/run-tests.sh): no network, no Keycloak.
"""

import hashlib
import json
import os
import re
from pathlib import Path
from typing import Any

import pytest

LAB_GECKO_ID = "obfusk8-lab@obfusk8.lab.local"
FIREFOX = re.compile(r"https://([0-9a-f]{40})\.extensions\.allizom\.org/")
CHROME = re.compile(r"https://[a-p]{32}\.chromiumapp\.org/[A-Za-z0-9/_-]*")


def _clients() -> list[tuple[str, dict[str, Any]]]:
    directory = Path(os.environ.get("OBFUSK8_REPO", "")) / "keycloak" / "lab"
    assert directory.is_dir(), "OBFUSK8_REPO must point to the repository (see app/run-tests.sh)"
    files = sorted(directory.glob("*.json"))
    assert files, "no client file in keycloak/lab"
    return [(path.name, json.loads(path.read_text(encoding="utf-8"))) for path in files]


def _redirects(client: dict[str, Any]) -> list[str]:
    uris = list(client.get("redirectUris", []))
    logout = client.get("attributes", {}).get("post.logout.redirect.uris", "")
    uris += [uri for uri in logout.split("##") if uri != ""]
    return uris


def test_lab_clients_are_found() -> None:
    names = [client["clientId"] for _, client in _clients()]
    assert "obfusk8-extension" in names


@pytest.mark.parametrize("uri", ["https://*.extensions.allizom.org/", "https://abc.chromiumapp.org/*", "*", "+"])
def test_a_wildcard_is_caught(uri: str) -> None:
    # The check below refuses these (a test that cannot fail proves nothing).
    assert _is_wildcard(uri)


def _is_wildcard(uri: str) -> bool:
    return "*" in uri or uri.strip() in {"+", "-"}


def test_no_wildcard_in_any_redirect_uri() -> None:
    for name, client in _clients():
        uris = _redirects(client)
        assert uris, f"{name}: no redirect URI"
        for uri in uris:
            assert not _is_wildcard(uri), f"{name}: wildcard in {uri!r}"
            assert FIREFOX.fullmatch(uri) or CHROME.fullmatch(uri), f"{name}: unexpected redirect URI {uri!r}"


def test_firefox_redirect_is_the_sha1_of_the_lab_gecko_id() -> None:
    expected = hashlib.sha1(LAB_GECKO_ID.encode("utf-8"), usedforsecurity=False).hexdigest()
    for name, client in _clients():
        for uri in _redirects(client):
            match = FIREFOX.fullmatch(uri)
            if match is not None:
                assert match.group(1) == expected, f"{name}: {uri!r} is not the lab Gecko id's redirect URI"


def test_test_client_is_the_extension_client_with_short_tokens() -> None:
    # Chore tests-rapides (human decision of 2026-12-20): the end-to-end tests of the extension use a
    # lab-only copy of obfusk8-extension whose tokens last 120 s (the extension renews below 60 s left:
    # a 60 s token would be born "renewable"). Same redirects, origins, audience mapper and PKCE, so
    # that its tokens are accepted by the server unchanged (audience obfusk8-api; azp is not checked).
    clients = {client["clientId"]: client for _, client in _clients()}
    real, test = clients["obfusk8-extension"], clients["obfusk8-extension-test"]
    differ = {"clientId", "name", "description", "attributes"}
    assert {k: v for k, v in real.items() if k not in differ} == {k: v for k, v in test.items() if k not in differ}
    real_attributes = {k: v for k, v in real["attributes"].items() if k != "access.token.lifespan"}
    test_attributes = {k: v for k, v in test["attributes"].items() if k != "access.token.lifespan"}
    assert real_attributes == test_attributes
    assert real["attributes"]["access.token.lifespan"] == "300"
    assert test["attributes"]["access.token.lifespan"] == "120"
    assert "LAB ONLY" in test["name"]

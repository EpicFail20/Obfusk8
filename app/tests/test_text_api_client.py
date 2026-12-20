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
EXT-80, D-077: the application checks WHICH CLIENT obtained the bearer token
(`azp`; Entra ID v1.0 tokens carry `appid` instead) against the fixed list
EXTENSION_ALLOWED_AZP, on top of the audience oauth2-proxy verifies. A token
whose audience contains obfusk8-api among others, obtained by another client,
is refused (403 client_refused). oauth2-proxy has verified the signature: the
application only reads the payload. Tokens are fictitious, built at run time.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

import pytest

import text_api
from tests import fake_secrets
from tests import test_text_api as base

Response = tuple[int, dict[str, str], Any, int]
ANALYZE: str = base.ANALYZE
DETECT: dict[str, str] = base.DETECT
STRINGS: dict[str, str] = base.STRINGS
FIREFOX_ORIGIN = "moz-extension://cb6d7ca9-a070-4495-8e61-ac768b744ee9"
_app = cast(Callable[..., Any], base._app)
_audit_lines = cast(Callable[[Path], list[dict[str, Any]]], base._audit_lines)
_call = cast(Callable[..., Any], base._call)
_deps = cast(Callable[..., text_api.TextApiDeps], base._deps)
_post = cast(Callable[..., Response], base._post)
_regex_detector = cast(Callable[[dict[str, str]], Any], base._regex_detector)
_run = cast(Callable[[Any], Response], base._run)
audit_dir = base.audit_dir
extension_dir = base.extension_dir

ALLOWED = frozenset({"obfusk8-extension", "0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b"})
OIDC = {"oidc_enabled": True, "allowed_azp": ALLOWED}


def bearer(**claims: object) -> dict[str, str]:
    return {"authorization": f"Bearer {fake_secrets.fictitious_jwt(sub='fictif', **claims)}"}


# --- reading the client of a token ------------------------------------------------------------


@pytest.mark.parametrize(
    ("claims", "expected"),
    [
        ({"azp": "obfusk8-extension"}, "obfusk8-extension"),
        # Entra ID v1.0: appid, never azp (Access token claims reference, read on 2026-12-20).
        ({"ver": "1.0", "appid": "0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b"}, "0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b"),
        ({"ver": "2.0", "azp": "0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b"}, "0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b"),
        ({"azp": "x", "appid": "x"}, "x"),
        ({"azp": "x", "appid": "y"}, None),  # two different clients: none
        ({}, None),
        ({"azp": ""}, None),
        ({"azp": 3}, None),
        ({"azp": ["obfusk8-extension"]}, None),
    ],
)
def test_client_of_a_token(claims: dict[str, object], expected: str | None) -> None:
    token = fake_secrets.fictitious_jwt(sub="fictif", **claims)
    assert text_api.token_client(token) == expected


@pytest.mark.parametrize(
    "token", ["pas-un-jwt", "a.b", "a.%%%.c", "a.bm90LWpzb24.c", "a.WzFd.c", "a." + "A" * 20000 + ".c"]
)
def test_unreadable_token_has_no_client(token: str) -> None:
    assert text_api.token_client(token) is None


# --- settings ---------------------------------------------------------------------------------


def test_list_read_from_the_environment() -> None:
    env = {"EXTENSION_ALLOWED_AZP": " obfusk8-extension , 0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b "}
    assert text_api.TextApiSettings.from_env(env).allowed_azp == ALLOWED
    assert text_api.TextApiSettings.from_env({}).allowed_azp == frozenset()


@pytest.mark.parametrize("value", ["obfusk8 extension", "a,,b", "<script>", "x" * 201])
def test_invalid_client_id_fails_the_startup(value: str) -> None:
    with pytest.raises(text_api.TextApiConfigError):
        text_api.TextApiSettings.from_env({"EXTENSION_ALLOWED_AZP": value})


def test_empty_list_with_a_required_token_fails_the_startup() -> None:
    with pytest.raises(text_api.TextApiConfigError, match="EXTENSION_ALLOWED_AZP"):
        text_api.TextApiSettings(oidc_enabled=True, require_bearer=True)
    # A Firefox origin always needs a token (D-074): same rule.
    with pytest.raises(text_api.TextApiConfigError, match="EXTENSION_ALLOWED_AZP"):
        text_api.TextApiSettings(oidc_enabled=True, allowed_origins=frozenset({FIREFOX_ORIGIN}))
    assert text_api.TextApiSettings(oidc_enabled=True, require_bearer=True, allowed_azp=ALLOWED).require_bearer


# --- the routes -------------------------------------------------------------------------------


def test_allowed_client_served(audit_dir: Path, extension_dir: Path) -> None:
    app = _app(_deps(audit_dir, extension_dir, _regex_detector(DETECT)), **OIDC)
    status, _, body, _ = _post(app, ANALYZE, {"text": "Camille Martin"}, headers=bearer(azp="obfusk8-extension"))
    assert status == 200, body
    status, _, body, _ = _post(
        app,
        ANALYZE,
        {"text": "Camille Martin"},
        headers=bearer(ver="1.0", appid="0b5c1b62-1d3e-4c6a-9a8e-7f0e2c4d5a6b"),
    )
    assert status == 200, body


@pytest.mark.parametrize(
    "claims",
    [{"azp": "obfusk8-test-audiences-multiples"}, {}, {"azp": "obfusk8-extension", "appid": "autre"}],
    ids=["autre-client", "sans-client", "deux-clients"],
)
def test_other_or_missing_client_refused_403_before_the_body(
    audit_dir: Path, extension_dir: Path, claims: dict[str, object]
) -> None:
    calls: list[str] = []

    def detector(text: str, *_: Any) -> list[Any]:
        calls.append(text)
        return []

    app = _app(_deps(audit_dir, extension_dir, detector), **OIDC)
    status, _, body, _ = _post(app, ANALYZE, {"text": base.CANARY}, headers=bearer(**claims))
    assert status == 403
    assert body["detail"] == STRINGS["text_api_client_refused"] and len(body["request_id"]) == 32
    assert calls == [], "the text was analysed"
    line = _audit_lines(audit_dir)[-1]
    assert line["outcome"] == "client_refused" and line["text_chars"] is None
    assert base.CANARY not in str(_audit_lines(audit_dir))


def test_version_checks_the_client_too(audit_dir: Path, extension_dir: Path) -> None:
    app = _app(_deps(audit_dir, extension_dir, _regex_detector(DETECT)), **OIDC)
    status, _, body, _ = _run(_call(app, "GET", "/api/v1/version", headers=bearer(azp="autre")))
    assert status == 403 and body["detail"] == STRINGS["text_api_client_refused"]
    status, _, _, _ = _run(_call(app, "GET", "/api/v1/version", headers=bearer(azp="obfusk8-extension")))
    assert status == 200


def test_session_cookie_path_unchanged_without_a_token(audit_dir: Path, extension_dir: Path) -> None:
    # No Authorization: authenticated by the cookie (lab, EXTENSION_REQUIRE_BEARER=false): no client to check.
    app = _app(_deps(audit_dir, extension_dir, _regex_detector(DETECT)), **OIDC)
    status, _, body, _ = _post(app, ANALYZE, {"text": "Camille Martin"})
    assert status == 200, body


def test_message_translated() -> None:
    folder = Path(text_api.__file__).parent / "i18n"
    french, english = (json.loads((folder / f"{lang}.json").read_text(encoding="utf-8")) for lang in ("fr", "en"))
    assert french["text_api_client_refused"] and english["text_api_client_refused"]
    assert french["text_api_client_refused"] != english["text_api_client_refused"]

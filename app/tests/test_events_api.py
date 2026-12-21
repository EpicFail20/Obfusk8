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
Passe finale, lot 4 (D-045 point 36): security events of the extension.
POST /api/v1/events, the extension's token and client required, its Origin
required, a strict tiny body; a dedicated journal (never the document audit)
with server time, identity, type, site HOST, mode, client: never a content, a
path, a length or a file name; retention a setting (default to be set by the
DPO). Tokens are fictitious, built at run time.
"""

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import events_api
import pytest
from fastapi import FastAPI

import main
import text_api
from tests import fake_secrets
from tests import test_text_api as base

EXT_ORIGIN = base.EXT_ORIGIN
OTHER_CLIENT = fake_secrets.fictitious_jwt(sub="fictif", azp="autre-client")
TOKEN = fake_secrets.JWT_EXTENSION
EVENT = {"type": "warned_bypass", "site": "chatgpt.com", "mode": "warned"}


@pytest.fixture
def journal(tmp_path: Path) -> Iterator[tuple[logging.Logger, Path]]:
    logger = logging.getLogger(f"test.security_events.{tmp_path.name}")
    logger.handlers.clear()
    logger.propagate = False
    handler = logging.FileHandler(tmp_path / "security-events.log", encoding="utf-8")
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)
    logger.setLevel(logging.INFO)
    yield logger, tmp_path / "security-events.log"
    handler.close()


def _app(logger: logging.Logger) -> FastAPI:
    app = FastAPI()
    app.include_router(
        events_api.create_router(
            events_api.EventsDeps(
                journal=logger,
                allowed_origins=frozenset({EXT_ORIGIN}),
                allowed_azp=frozenset({"obfusk8-extension"}),
                request_user=lambda request: request.headers.get("x-auth-request-user", ""),
                strings=main.STRINGS,
            )
        )
    )
    return app


def _post(app: FastAPI, body: Any, token: str | None = TOKEN, **kw: Any) -> tuple[int, Any]:
    raw = body if isinstance(body, bytes) else json.dumps(body).encode()
    headers = {"content-type": "application/json", "content-length": str(len(raw))}
    if token is not None:
        headers["authorization"] = f"Bearer {token}"
    status, _, answer, _ = base._run(base._call(app, "POST", events_api.PATH, raw, headers, **kw))
    return status, answer


def _lines(path: Path) -> list[dict[str, Any]]:
    return [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()] if path.exists() else []


def test_evenement_ecrit_dans_le_journal_dedie(journal: tuple[logging.Logger, Path]) -> None:
    logger, path = journal
    status, answer = _post(_app(logger), EVENT)
    assert (status, answer) == (201, {"status": "recorded"})
    (line,) = _lines(path)
    assert {k: line[k] for k in ("event", "user", "site", "mode", "client")} == {
        "event": "warned_bypass",
        "user": "id-fictif-0001",
        "site": "chatgpt.com",
        "mode": "warned",
        "client": "obfusk8-extension",
    }
    assert set(line) == {"timestamp", "event", "user", "site", "mode", "client", "request_id"}


@pytest.mark.parametrize(
    ("kw", "status"),
    [
        ({"token": None}, 401),
        ({"token": OTHER_CLIENT}, 403),
        ({"origin": False}, 403),
        ({"identity": False}, 403),
    ],
    ids=["sans-jeton", "autre-client", "sans-origine", "sans-identite"],
)
def test_acces_refuse(journal: tuple[logging.Logger, Path], kw: dict[str, Any], status: int) -> None:
    logger, path = journal
    assert _post(_app(logger), EVENT, **kw)[0] == status
    assert _lines(path) == []


@pytest.mark.parametrize(
    "body",
    [
        {**EVENT, "type": "image_confirmation"},  # written by the server only
        {**EVENT, "type": "autre"},
        {**EVENT, "mode": "permissif"},
        {**EVENT, "site": "https://chatgpt.com/c/123"},
        {**EVENT, "site": "chatgpt.com/c/123"},
        {**EVENT, "texte": "Zébulon Canari-Témoin"},
        {"type": "warned_bypass", "mode": "warned"},
        ["warned_bypass"],
        b"pas du json",
    ],
    ids=[
        "evenement-serveur",
        "type-inconnu",
        "mode-inconnu",
        "url",
        "chemin",
        "champ-en-trop",
        "champ-absent",
        "liste",
        "non-json",
    ],
)
def test_corps_strict_rien_d_ecrit(journal: tuple[logging.Logger, Path], body: Any) -> None:
    logger, path = journal
    status, answer = _post(_app(logger), body)
    assert status == 422 and answer["detail"] == main.STRINGS["security_event_invalid"]
    assert _lines(path) == []
    assert "Zébulon" not in path.read_text(encoding="utf-8") if path.exists() else True


def test_corps_trop_grand_refuse(journal: tuple[logging.Logger, Path]) -> None:
    logger, path = journal
    status, _ = _post(_app(logger), {**EVENT, "site": "a" * 600})
    assert status == 413 and _lines(path) == []


def test_site_absent_admis_pour_une_configuration_invalide(journal: tuple[logging.Logger, Path]) -> None:
    logger, path = journal
    assert _post(_app(logger), {"type": "policy_invalid", "site": None, "mode": "forced"})[0] == 201
    assert _lines(path)[0]["site"] is None


def test_reglages() -> None:
    assert events_api.EventsSettings.from_env({}) == events_api.EventsSettings(enabled=False, retention_days=30)
    env = {"ENABLE_SECURITY_EVENTS": "true", "ENABLE_EXTENSION_OIDC": "true", "SECURITY_EVENTS_RETENTION_DAYS": "7"}
    assert events_api.EventsSettings.from_env(env) == events_api.EventsSettings(enabled=True, retention_days=7)
    for bad in ({"SECURITY_EVENTS_RETENTION_DAYS": "0"}, {"SECURITY_EVENTS_RETENTION_DAYS": "trente"}):
        with pytest.raises(text_api.TextApiConfigError):
            events_api.EventsSettings.from_env(bad)
    with pytest.raises(text_api.TextApiConfigError, match="ENABLE_EXTENSION_OIDC"):
        events_api.EventsSettings.from_env({"ENABLE_SECURITY_EVENTS": "true"})


def test_journal_a_rotation_quotidienne_et_duree_de_conservation(tmp_path: Path) -> None:
    logger = events_api.make_journal(tmp_path, 9)
    handler = next(h for h in logger.handlers if getattr(h, "baseFilename", "").startswith(str(tmp_path)))
    assert handler.when == "MIDNIGHT" and handler.backupCount == 9  # type: ignore[attr-defined]
    logger.removeHandler(handler)
    handler.close()

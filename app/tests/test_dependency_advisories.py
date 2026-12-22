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
Advisories of the web stack reached by our routes (final pass, lot 6,
D-085), replayed so that a downgrade shows. Neither trivy nor OSV listed
them on 2026-12-21: only the projects' own advisories did.
"""

import time

import lxml.etree
import pytest
from fastapi import FastAPI, Form, HTTPException, Request

import main
from tests.test_documents_api import _call


@pytest.fixture
def app() -> FastAPI:
    application = FastAPI()

    @application.post("/form")
    async def form(value: str = Form(default="")) -> int:
        return len(value)

    return application


def test_starlette_charset_punycode_ne_bloque_pas(app: FastAPI) -> None:
    """GHSA-g2cf-gvmv-xqv6 (high): the client chose the codec of a multipart
    form; punycode decodes in quadratic time and blocked the single worker."""
    body = b'--b\r\nContent-Disposition: form-data; name="value"\r\n\r\n' + b"9" * 60_000 + b"\r\n--b--\r\n"
    start = time.perf_counter()
    _call(app, "POST", "/form", body, {"content-type": "multipart/form-data; boundary=b; charset=punycode"})
    assert time.perf_counter() - start < 0.2


def test_lxml_avec_les_correctifs_de_libxml2() -> None:
    """The wheels bundle libxml2, which no scanner sees: 6.2.0 brought its
    security fixes, 6.2.1 completed them (GHSA-59qx-3jjv-x996)."""
    assert lxml.etree.LXML_VERSION >= (6, 2, 1, 0)


def test_fastapi_aucune_route_ne_declare_de_parametre_d_url_ou_d_en_tete() -> None:
    """CVE-2026-155328 (high, fixed in 0.163.2 only): quadratic handling of
    DECLARED query and header parameters (forms: capped at 1,000 fields by
    Starlette, 20 ms). Until FastAPI is upgraded, no route may declare one."""
    declared = {
        route.path: names
        for route in main.app.routes
        if (dependant := getattr(route, "dependant", None)) is not None
        and (names := [p.name for p in [*dependant.query_params, *dependant.header_params]])
    }
    assert declared == {}


def test_consultation_de_l_audit_parametre_n(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(main, "AUDIT_ADMIN_GROUPS", frozenset({"/SG-Admins"}))

    def read(query: bytes) -> int:
        # Since D-086 the route answers an administrator only (test_audit_access.py).
        headers = [(b"x-auth-request-user", b"sub-admin"), (b"x-auth-request-groups", b"/SG-Admins")]
        return main.read_audit_log(Request({"type": "http", "headers": headers, "query_string": query})).status_code

    assert [read(b""), read(b"n=3")] == [200, 200]
    with pytest.raises(HTTPException) as refused:
        read(b"n=abc")
    assert refused.value.status_code == 422


def test_fastapi_corrige_et_telemetrie_coupee() -> None:
    """D-086: FastAPI 0.163.2 (CVE-2026-155328) brings opentelemetry-api, the
    API only. No SDK or exporter may be installed (an exporter is the only
    thing that could send data), the image sets OTEL_SDK_DISABLED=true and
    the application turns FastAPI's own telemetry off."""
    import importlib.metadata
    import importlib.util
    import os

    import fastapi

    assert tuple(int(n) for n in fastapi.__version__.split(".")[:3]) >= (0, 163, 2)
    assert importlib.util.find_spec("opentelemetry") is not None
    installed = {dist.metadata["Name"].lower() for dist in importlib.metadata.distributions()}
    assert {name for name in installed if name.startswith("opentelemetry")} == {"opentelemetry-api"}
    assert os.environ.get("OTEL_SDK_DISABLED") == "true"
    assert os.environ.get("FASTAPI_OTEL_AUTO_CONFIGURE", "") == ""
    telemetry = main.app._telemetry
    assert telemetry["auto_configure"] is False
    assert not (telemetry["tracing"] or telemetry["metrics"] or telemetry["logs"] or telemetry["operation_spans"])

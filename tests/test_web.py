"""The stdlib web UI: routing and rendering (no zpaqfranz needed)."""

from __future__ import annotations

import http.client
import re
import threading

import pytest

from zpaqr.config import Config
from zpaqr.web import make_server


@pytest.fixture
def server(tmp_path):
    source = tmp_path / "docs"
    source.mkdir()
    (source / "a.txt").write_text("hi\n", encoding="utf-8")
    config = Config.from_dict(
        {
            "app": {"data_dir": str(tmp_path / "staging"), "state_db": str(tmp_path / "run.db")},
            "servers": [
                {"name": "local", "host": "localhost", "user": "t", "transport": "local",
                 "remote_root": str(tmp_path / "remote")}
            ],
            "jobs": [{"name": "docs", "server": "local", "sources": [str(source)], "method": "m1"}],
        }
    )
    httpd = make_server(config, "127.0.0.1", 0)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield httpd
    finally:
        httpd.shutdown()
        httpd.server_close()


def _get(httpd, path: str) -> tuple[int, str]:
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
    conn.request("GET", path)
    response = conn.getresponse()
    body = response.read().decode("utf-8")
    conn.close()
    return response.status, body


def test_dashboard(server) -> None:
    status, body = _get(server, "/")
    assert status == 200
    assert "docs" in body
    assert "Back up" in body


def test_static_css(server) -> None:
    status, body = _get(server, "/static/style.css")
    assert status == 200
    assert "body" in body


def test_api_status(server) -> None:
    status, body = _get(server, "/api/status")
    assert status == 200
    assert body.strip() == "{}"


def test_dashboard_uses_fetch_poll_not_meta_refresh(server) -> None:
    _, body = _get(server, "/")
    assert "http-equiv=\"refresh\"" not in body
    assert "fetch('/api/status'" in body


def test_not_found(server) -> None:
    status, body = _get(server, "/nope")
    assert status == 404
    assert "Not found" in body


def _post(httpd, path: str, body: str) -> int:
    conn = http.client.HTTPConnection("127.0.0.1", httpd.server_address[1], timeout=10)
    conn.request(
        "POST", path, body=body, headers={"Content-Type": "application/x-www-form-urlencoded"}
    )
    response = conn.getresponse()
    response.read()
    status = response.status
    conn.close()
    return status


def test_job_page_has_restore_form(server) -> None:
    status, body = _get(server, "/job?name=docs")
    assert status == 200
    assert 'action="/restore"' in body
    assert 'name="csrf"' in body


def test_restore_without_csrf_is_forbidden(server) -> None:
    assert _post(server, "/restore", "job=docs&dest=/tmp/x") == 403


def test_post_without_csrf_is_forbidden(server) -> None:
    assert _post(server, "/backup", "job=docs") == 403


def test_post_with_csrf_is_accepted(server) -> None:
    _, body = _get(server, "/")
    match = re.search(r'name="csrf" value="([0-9a-f]+)"', body)
    assert match is not None
    assert _post(server, "/backup", f"csrf={match.group(1)}&job=docs") == 303

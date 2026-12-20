"""Minimal stdlib web UI (no third-party framework, no build step)."""

from __future__ import annotations

import json
import secrets
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from .. import zfs
from ..backup import remote_dir
from ..config import Config
from ..errors import ZpaqrError
from ..restore import list_files, list_versions, restore
from ..runtime import build_engine, build_transport
from ..sshx import plan_ssh_sync
from ..state import State
from ..stats import local_stats, remote_stats
from . import templates
from .runner import JobRunner

STATIC_DIR = Path(__file__).parent / "static"


class Handler(BaseHTTPRequestHandler):
    config: Config
    runner: JobRunner
    csrf_token: str = ""
    server_version = "zpaqr"

    # -- plumbing ----------------------------------------------------------

    def log_message(self, *args: object) -> None:  # keep the console quiet
        return

    def _send(
        self, body: str, status: int = 200, content_type: str = "text/html; charset=utf-8"
    ) -> None:
        data = body.encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.end_headers()

    # -- routing -----------------------------------------------------------

    def do_GET(self) -> None:
        parsed = urlparse(self.path)
        query = parse_qs(parsed.query)
        try:
            if parsed.path == "/":
                self._dashboard()
            elif parsed.path == "/stats":
                self._stats(query)
            elif parsed.path == "/job":
                self._job(query)
            elif parsed.path == "/ssh":
                self._ssh(query)
            elif parsed.path == "/zfs":
                self._zfs(query)
            elif parsed.path == "/api/status":
                payload = {
                    name: {"state": status.state, "message": status.message}
                    for name, status in self.runner.statuses().items()
                }
                self._send(json.dumps(payload), content_type="application/json")
            elif parsed.path == "/static/style.css":
                css = (STATIC_DIR / "style.css").read_text(encoding="utf-8")
                self._send(css, content_type="text/css; charset=utf-8")
            else:
                self._send(templates.message_page("Not found", parsed.path), status=404)
        except ZpaqrError as exc:
            self._send(templates.message_page("Error", str(exc)), status=400)
        except OSError as exc:
            self._send(templates.message_page("Error", str(exc)), status=500)

    def do_POST(self) -> None:
        parsed = urlparse(self.path)
        length = int(self.headers.get("Content-Length", 0))
        raw = self.rfile.read(length).decode("utf-8") if length else ""
        form = parse_qs(raw)
        try:
            token = (form.get("csrf") or [""])[0]
            if token != self.csrf_token:
                self._send(
                    templates.message_page("Forbidden", "bad or missing CSRF token"),
                    status=403,
                )
                return
            if parsed.path == "/backup":
                job = (form.get("job") or [""])[0]
                self.runner.start(job)
                self._redirect("/")
            elif parsed.path == "/restore":
                job = (form.get("job") or [""])[0]
                dest = (form.get("dest") or [""])[0]
                until = (form.get("until") or [""])[0]
                path = (form.get("path") or [""])[0]
                if not dest:
                    raise ZpaqrError("a destination directory is required")
                engine = build_engine(self.config)
                server = self.config.server(self.config.job(job).server)
                transport = build_transport(self.config, server, engine)
                restore(
                    self.config, job, dest, engine=engine, transport=transport,
                    until=int(until) if until else None,
                    paths=[path] if path else None,
                )
                self._send(templates.message_page("Restore", f"restored {job} to {dest}"))
            else:
                self._send(templates.message_page("Not found", parsed.path), status=404)
        except ZpaqrError as exc:
            self._send(templates.message_page("Error", str(exc)), status=400)

    # -- views -------------------------------------------------------------

    def _dashboard(self) -> None:
        with State(self.config.app.state_db) as state:
            history = state.history(limit=10)
        self._send(
            templates.dashboard(self.config, self.runner.statuses(), history, self.csrf_token)
        )

    def _stats(self, query: dict[str, list[str]]) -> None:
        local = local_stats(self.config)
        remote = None
        job_name = (query.get("job") or [None])[0]
        server_name = (query.get("server") or [None])[0]
        if job_name or server_name:
            if job_name:
                job = self.config.job(job_name)
                server = self.config.server(job.server)
                target = remote_dir(server.remote_root, job.name)
            else:
                server = self.config.server(server_name or "")
                target = server.remote_root
            engine = build_engine(self.config)
            remote = remote_stats(server, build_transport(self.config, server, engine), target)
        self._send(templates.stats_page(local, remote))

    def _job(self, query: dict[str, list[str]]) -> None:
        name = (query.get("name") or [""])[0]
        job = self.config.job(name)
        server = self.config.server(job.server)
        engine = build_engine(self.config)
        transport = build_transport(self.config, server, engine)
        note = ""
        try:
            versions = list_versions(self.config, name, engine=engine, transport=transport)
            files = list_files(self.config, name, engine=engine, transport=transport)
        except ZpaqrError as exc:
            versions, files, note = [], [], f"no archive yet: {exc}"
        self._send(templates.job_page(name, versions, files, csrf=self.csrf_token, note=note))

    def _ssh(self, query: dict[str, list[str]]) -> None:
        name = (query.get("server") or [""])[0]
        server = self.config.server(name)
        ssh = self.config.ssh
        plan = plan_ssh_sync(
            server, ssh.local_dir, ssh.remote_dir, include=ssh.include, exclude=ssh.exclude
        )
        self._send(templates.ssh_page(plan))

    def _zfs(self, query: dict[str, list[str]]) -> None:
        name = (query.get("server") or [""])[0]
        server = self.config.server(name)
        if not zfs.available(server):
            self._send(templates.message_page("ZFS", f"no ZFS snapshots on {server.name}"))
            return
        snapshot = (query.get("snapshot") or [None])[0]
        path = (query.get("path") or [""])[0]
        if snapshot:
            entries = zfs.browse(server, snapshot, path)
            self._send(
                templates.zfs_page(server.name, snapshot=snapshot, path=path, entries=entries)
            )
        else:
            self._send(templates.zfs_page(server.name, snapshots=zfs.snapshots(server)))


def make_server(config: Config, host: str = "127.0.0.1", port: int = 8787) -> ThreadingHTTPServer:
    bound = type(
        "BoundHandler",
        (Handler,),
        {"config": config, "runner": JobRunner(config), "csrf_token": secrets.token_hex(16)},
    )
    return ThreadingHTTPServer((host, port), bound)


def serve(config: Config, host: str = "127.0.0.1", port: int = 8787) -> None:
    httpd = make_server(config, host, port)
    print(f"zpaqr web UI on http://{host}:{port} (Ctrl-C to stop)")
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:  # pragma: no cover - interactive
        pass
    finally:
        httpd.server_close()

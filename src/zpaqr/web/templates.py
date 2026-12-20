"""Server-rendered HTML.  No build step, no external assets."""

from __future__ import annotations

import html
from collections.abc import Sequence

from .. import __version__
from ..config import Config
from ..sshx import SshPlan
from ..stats import LocalStats, RemoteStats
from ..zfs import label_snapshot
from ..zpaqfranz import ArchiveEntry, Version
from .runner import RunStatus


def _e(value: object) -> str:
    return html.escape(str(value))


def _human(count: int | None) -> str:
    if count is None:
        return "?"
    value = float(count)
    for unit in ("B", "KiB", "MiB", "GiB", "TiB"):
        if value < 1024 or unit == "TiB":
            return f"{int(value)} B" if unit == "B" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} TiB"


def layout(title: str, body: str, *, refresh: int = 0) -> str:
    meta = f'<meta http-equiv="refresh" content="{refresh}">' if refresh else ""
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{_e(title)} — zpaqr</title>
<link rel="stylesheet" href="/static/style.css">
{meta}
</head>
<body>
<header>
  <h1><a href="/">zpaqr</a></h1>
  <nav><a href="/">Dashboard</a> <a href="/stats">Stats</a></nav>
</header>
<main>{body}</main>
<footer>zpaqr {_e(__version__)}</footer>
</body>
</html>"""


_POLL_SCRIPT = """<script>
(function () {
  let wasRunning = window.__zpaqrRunning || false;
  async function poll() {
    try {
      const res = await fetch('/api/status', {cache: 'no-store'});
      const data = await res.json();
      let running = false;
      for (const [job, info] of Object.entries(data)) {
        const row = document.querySelector('tr[data-job="' + job + '"]');
        if (!row) continue;
        const badge = row.querySelector('[data-role="state"]');
        badge.textContent = info.state;
        badge.className = 'badge ' + info.state;
        row.querySelector('[data-role="detail"]').textContent = info.message || '';
        if (info.state === 'running') running = true;
      }
      if (wasRunning && !running) { location.reload(); return; }
      wasRunning = running;
    } catch (e) { /* ignore */ }
    setTimeout(poll, 2000);
  }
  poll();
})();
</script>"""


def _status_badge(status: RunStatus | None) -> str:
    state = status.state if status is not None else "idle"
    return f'<span class="badge {_e(state)}" data-role="state">{_e(state)}</span>'


def dashboard(
    config: Config,
    statuses: dict[str, RunStatus],
    history: Sequence[object],
    csrf: str = "",
) -> str:
    rows = []
    for name, job in config.jobs.items():
        status = statuses.get(name)
        detail = ""
        if status is not None and status.state == "running":
            detail = "running…"
        elif status is not None and status.message:
            detail = status.message
        rows.append(
            f'<tr data-job="{_e(name)}"><td>{_e(name)}</td><td>{_e(job.server)}</td>'
            f"<td>{_e(', '.join(job.sources))}</td>"
            f"<td>{_status_badge(status)}</td>"
            f'<td data-role="detail">{_e(detail)}</td>'
            f'<td><form method="post" action="/backup">'
            f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
            f'<input type="hidden" name="job" value="{_e(name)}">'
            f'<button type="submit">Back up</button></form></td>'
            f'<td><a href="/job?name={_e(name)}">versions</a></td></tr>'
        )
    jobs_body = "".join(rows) or "<tr><td colspan=7>no jobs configured</td></tr>"
    jobs_table = (
        "<table><thead><tr><th>job</th><th>server</th><th>sources</th>"
        "<th>status</th><th>detail</th><th></th><th></th></tr></thead>"
        f"<tbody>{jobs_body}</tbody></table>"
    )

    run_rows = []
    for run in history:
        run_rows.append(
            f"<tr><td>{_e(run['job'])}</td><td>{_e(run['started'][:19])}</td>"
            f"<td>{run['versions']}</td><td>{_human(run['local_bytes'])}</td>"
            f"<td>{_human(run['remote_bytes'])}</td>"
            f"<td>{'yes' if run['verified'] else 'no'}</td></tr>"
        )
    history_body = "".join(run_rows) or "<tr><td colspan=6>no runs yet</td></tr>"
    history_table = (
        "<h2>Recent runs</h2><table><thead><tr><th>job</th><th>started</th>"
        "<th>versions</th><th>local</th><th>remote</th><th>verified</th></tr></thead>"
        f"<tbody>{history_body}</tbody></table>"
    )

    server_links = []
    for name, server in config.servers.items():
        link = f"{_e(name)} ({_e(server.transport)})"
        if server.zfs:
            link += f' <a href="/zfs?server={_e(name)}">zfs</a>'
        server_links.append(link)
    servers = ", ".join(server_links)
    running = "true" if any(s.state == "running" for s in statuses.values()) else "false"
    body = (
        f"<h2>Jobs</h2>{jobs_table}{history_table}"
        f"<p class='muted'>servers: {servers}</p>"
        f"<script>window.__zpaqrRunning={running};</script>{_POLL_SCRIPT}"
    )
    return layout("Dashboard", body)


def job_page(
    name: str,
    versions: Sequence[Version],
    files: Sequence[ArchiveEntry],
    *,
    csrf: str = "",
    note: str = "",
) -> str:
    version_rows = "".join(
        f"<tr><td>{v.number}</td><td>{v.timestamp:%Y-%m-%d %H:%M:%S}</td>"
        f"<td>{v.added}</td><td>{v.removed}</td><td>{_human(v.bytes_added)}</td></tr>"
        for v in versions
    )
    file_rows = "".join(
        f"<tr><td>{'d' if e.is_dir else '-'}</td><td>{_human(e.size)}</td>"
        f"<td>{_e(e.flag)}</td><td>{_e(e.name)}</td></tr>"
        for e in files
    )
    options = "".join(
        f'<option value="{v.number}">{v.number} ({v.timestamp:%Y-%m-%d %H:%M:%S})</option>'
        for v in versions
    )
    restore_form = (
        "<h3>Restore</h3>"
        '<form method="post" action="/restore">'
        f'<input type="hidden" name="csrf" value="{_e(csrf)}">'
        f'<input type="hidden" name="job" value="{_e(name)}">'
        '<label>version <select name="until">'
        f'<option value="">latest</option>{options}</select></label> '
        '<label>path <input name="path" placeholder="optional path inside the archive"></label> '
        '<label>dest <input name="dest" placeholder="/path/to/restore" size="28">'
        "</label> "
        '<button type="submit">Restore</button>'
        "</form>"
    )
    note_html = f"<p class='muted'>{_e(note)}</p>" if note else ""
    body = (
        f"<h2>Job: {_e(name)}</h2>{note_html}"
        "<h3>Versions</h3>"
        "<table><thead><tr><th>ver</th><th>timestamp</th><th>added</th>"
        "<th>removed</th><th>bytes</th></tr></thead>"
        f"<tbody>{version_rows or '<tr><td colspan=5>none</td></tr>'}</tbody></table>"
        "<h3>Files (latest version)</h3>"
        "<table><thead><tr><th></th><th>size</th><th>flag</th><th>name</th></tr></thead>"
        f"<tbody>{file_rows or '<tr><td colspan=4>none</td></tr>'}</tbody></table>"
        f"{restore_form}"
        '<p><a href="/">back</a></p>'
    )
    return layout(f"Job {name}", body)


def stats_page(local: LocalStats, remote: RemoteStats | None) -> str:
    local_rows = (
        f"<tr><td>data dir</td><td>{_e(local.data_dir)}</td></tr>"
        f"<tr><td>staging</td><td>{_human(local.staging_bytes)}</td></tr>"
        f"<tr><td>disk free</td><td>{_human(local.disk_free)}</td></tr>"
        f"<tr><td>disk total</td><td>{_human(local.disk_total)}</td></tr>"
        f"<tr><td>disk used</td><td>{local.disk_used_pct:.0f}%</td></tr>"
    )
    body = f"<h2>Local</h2><table><tbody>{local_rows}</tbody></table>"
    if remote is not None:
        disk = remote.disk
        disk_row = (
            f"{_e(disk.filesystem)}: {_e(disk.avail)} avail of {_e(disk.size)} "
            f"({_e(disk.capacity)} used)"
            if disk
            else "unknown"
        )
        archive_rows = "".join(
            f"<tr><td>{_e(e.name)}</td><td>{_human(e.size)}</td></tr>" for e in remote.archives
        )
        quota = ""
        if remote.quota:
            rows = "".join(
                f"<tr><td>{_e(r.filesystem)}</td><td>{_e(r.blocks)}</td>"
                f"<td>{_e(r.quota)}</td><td>{_e(r.limit)}</td></tr>"
                for r in remote.quota
            )
            quota = (
                "<h3>Quota</h3><table><thead><tr><th>filesystem</th><th>blocks</th>"
                f"<th>quota</th><th>limit</th></tr></thead><tbody>{rows}</tbody></table>"
            )
        body += (
            f"<h2>Remote ({_e(remote.server)})</h2><table><tbody>"
            f"<tr><td>disk</td><td>{disk_row}</td></tr>"
            f"<tr><td>target</td><td>{_human(remote.target_bytes)}</td></tr>"
            f"</tbody></table>"
            "<h3>Archives</h3>"
            f"<table><tbody>{archive_rows or '<tr><td>none</td></tr>'}</tbody></table>"
            f"{quota}"
        )
    body += '<p><a href="/">back</a></p>'
    return layout("Stats", body)


def ssh_page(plan: SshPlan) -> str:
    def listing(items: Sequence[str]) -> str:
        return ", ".join(_e(i) for i in items) or "<em>none</em>"

    body = (
        f"<h2>.ssh sync: {_e(plan.server)}</h2>"
        f"<p class='muted'>{_e(plan.local_dir)} &lt;-&gt; {_e(plan.remote_dir)}</p>"
        f"<p>in sync: {len(plan.same)}</p>"
        f"<p>to push: {listing(plan.push)}</p>"
        f"<p>to pull: {listing(plan.pull)}</p>"
        f"<p>conflicts: {listing(plan.conflict)}</p>"
        '<p><a href="/">back</a></p>'
    )
    return layout(".ssh sync", body)


def zfs_page(
    server_name: str,
    *,
    snapshots: Sequence[str] | None = None,
    snapshot: str | None = None,
    path: str = "",
    entries: Sequence[object] | None = None,
) -> str:
    if snapshots is not None:
        items = "".join(
            f'<li><a href="/zfs?server={_e(server_name)}&snapshot={_e(name)}">'
            f"{_e(label_snapshot(name))}</a></li>"
            for name in snapshots
        )
        body = f"<h2>ZFS snapshots on {_e(server_name)}</h2><ul>{items or '<li>none</li>'}</ul>"
    else:
        rows = []
        for entry in entries or []:
            child = f"{path}/{entry.name}" if path else entry.name
            link = (
                f'<a href="/zfs?server={_e(server_name)}&snapshot={_e(snapshot)}'
                f'&path={_e(child)}">{_e(entry.name)}</a>'
            )
            kind = "d" if entry.mode.startswith("d") else "-"
            rows.append(f"<tr><td>{kind}</td><td>{_human(entry.size)}</td><td>{link}</td></tr>")
        table = "".join(rows) or "<tr><td colspan=3>empty</td></tr>"
        body = (
            f"<h2>ZFS {_e(snapshot)}: /{_e(path)}</h2>"
            "<table><thead><tr><th></th><th>size</th><th>name</th></tr></thead>"
            f"<tbody>{table}</tbody></table>"
        )
    body += '<p><a href="/">back</a></p>'
    return layout("ZFS", body)


def message_page(title: str, message: str, *, back: str = "/") -> str:
    body = f"<h2>{_e(title)}</h2><p>{_e(message)}</p><p><a href='{_e(back)}'>back</a></p>"
    return layout(title, body)

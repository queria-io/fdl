"""`fdl status`: report uncommitted, unpushed, and unpublished dataset state."""

from __future__ import annotations

import json
import sys

from fdl import add, commit as commit_mod, host as host_mod, versions as versions_mod
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import SOURCE, Project


def status(project: Project, to: str | None = None) -> list[str]:
    """Return status lines; tolerate offline hosts with a warning."""
    source = project.source()
    configured = to is not None or "fdl:publish" in source
    target_host: Host | None = None
    if configured:
        try:
            target_host = host_mod.open_host(project, to, retries=0)
        except Exception as exc:
            if to is None:
                print(f"warning: {exc}", file=sys.stderr)
            else:
                raise

    head = project.head()
    host_versions: list[versions_mod.Listed] | None = None
    if target_host is not None:
        try:
            host_versions = _read_versions(target_host)
        except Exception as exc:
            print(f"warning: cannot read host {target_host.name}: {exc}", file=sys.stderr)

    lines: list[str] = []
    if head is not None:
        snap = project.commit_manifest(head)
        msg = snap.descriptor.get("fdl:message")
        first_line = msg.splitlines()[0] if isinstance(msg, str) and msg.splitlines() else ""
        lines.append(f"commit {head}  {first_line}".rstrip())
    else:
        lines.append("no commit here yet")

    if not configured:
        lines.append("no host: add one with `fdl host add <FOLDER>`")
    elif target_host is not None and host_versions is not None:
        lines.append(_on_host(target_host, host_versions, head))

    latest = None
    if head is None and target_host is not None and host_versions:
        latest = versions_mod.latest_from(target_host, host_versions)
    since_latest = latest is not None

    try:
        with add.file_info_reader() as read_info:
            changes = commit_mod.uncommitted(project, latest, None, read_info)
    except Exception as exc:
        lines.append(f"cannot commit yet: {exc}")
        return lines

    if not changes:
        lines.append("nothing to commit")
    elif since_latest:
        lines.append("changes since the latest version, not committed:")
    else:
        lines.append("changes not committed:")
    lines.extend(f"  {c}" for c in changes)
    return lines


def _read_versions(host: Host) -> list[versions_mod.Listed]:
    obj = host.store.read(SOURCE)
    if obj is None:
        return []
    return versions_mod.Listed.read(json.loads(obj.bytes.decode("utf-8")))


def _on_host(host: Host, listed: list[versions_mod.Listed], head: str | None) -> str:
    name = host.name
    try:
        latest_ver = versions_mod.Listed.latest(listed)
    except FdlError:
        latest_ver = None
    number = f"the latest version is {latest_ver.number}" if latest_ver else "no version yet"
    if head is None:
        return f"host {name}: {number}"
    published = next((v for v in listed if v.commit == head), None)
    if published is not None:
        if latest_ver is not None and latest_ver.commit == head:
            return f"host {name}: published as {published.number}, the latest"
        return f"host {name}: published as {published.number}, {number}"
    if host_mod.is_pushed(host, head):
        return f"host {name}: pushed, not published, {number}"
    return f"host {name}: not published, {number}"

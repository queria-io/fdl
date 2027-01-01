"""Create a local commit from a published version (`fdl restore` and `fdl repackage`)."""

from __future__ import annotations

from contextlib import nullcontext
import copy
import json

from fdl import authorship as authorship_mod, commit as commit_mod, local, manifest, parts, versions as versions_mod
from fdl.authorship import Authorship
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import BASE, CIRCUMSTANCES, KEPT, MANIFEST_SCHEMA, RESTORED, dataset_id
from fdl.project import Project


def restore(
    project: Project,
    host: Host,
    name: str,
    data_only: bool,
    authorship: Authorship,
) -> str:
    """`fdl restore`: create a local commit with the content of an earlier version."""
    if authorship.message is None:
        raise FdlError("say why the version is restored")
    listed = versions_mod.version_list(host)
    latest = versions_mod.Listed.latest(listed)
    ver = versions_mod.Listed.find(listed, name)
    ver.has_data()
    if ver.commit == latest.commit:
        raise FdlError(f"{ver.number} is already the latest version")

    snap = ver.manifest(host)
    manifest.all_files(snap)
    now_snap = latest.manifest(host)
    if dataset_id(snap.descriptor) != dataset_id(now_snap.descriptor):
        raise FdlError(f"version {ver.number} has another dataset id")

    kept = copy.deepcopy(snap.descriptor.get(KEPT))
    if data_only:
        snap.descriptor = parts.with_descriptions(snap.descriptor, now_snap.descriptor)
    for key in CIRCUMSTANCES:
        snap.descriptor.pop(key, None)
    snap.descriptor[RESTORED] = ver.commit
    if kept is not None:
        snap.descriptor[KEPT] = kept
    if data_only:
        snap.descriptor[BASE] = latest.commit

    head = project.head()
    parent = max(head, latest.commit) if head is not None else latest.commit
    from fdl import ducklake, resume

    source = project.source()
    managed = ducklake.managed(project.root)
    # A clean checkout can resume from the publisher's saved builder catalog.
    # External DuckLake and legacy path-based projects retain their own inputs.
    if not managed and KEPT in snap.descriptor and KEPT in now_snap.descriptor:
        managed = "ducklake" not in project.settings() and not any(
            "path" in r for r in source.get("resources", []) if isinstance(r, dict)
        )
    if managed and dataset_id(source) != dataset_id(snap.descriptor):
        raise FdlError("the restored release has another dataset id than datapackage.json")
    with resume.restoring(project, host, snap, now_snap) if managed else nullcontext():
        return commit_mod.record(
            project,
            snap,
            parent,
            authorship,
            local.ProjectInputs(host),
        )


def repackage(
    project: Project,
    host: Host,
    message: list[str],
) -> str | None:
    """`fdl repackage`: create a local commit upgrading a legacy published descriptor."""
    source = project.source()
    ds_id = dataset_id(source)
    if ds_id is None:
        raw_id = source.get("fdl:id")
        ds_id = raw_id if isinstance(raw_id, str) else None
    if ds_id is None:
        raise FdlError("datapackage.json has no dataset id")
    _, vlist = versions_mod.read_list(host)
    if "id" in vlist and vlist["id"] != ds_id:
        raise FdlError("the version list has another dataset id")
    listed = versions_mod.Listed.read(vlist)
    latest = versions_mod.Listed.latest(listed)
    manifest.commit_ms(latest.commit)
    target = manifest.manifest_name(latest.commit)
    if latest.path not in (target, manifest.legacy_manifest_name(latest.commit)):
        raise FdlError(f"unsupported manifest path {latest.path}")
    raw = host.store.read(latest.path)
    if raw is None:
        raise FdlError(f"missing published manifest {latest.path}")
    descriptor = latest.verified(raw.bytes)
    if dataset_id(descriptor) != ds_id:
        raise FdlError("the latest version has another dataset id")

    raw_obj = json.loads(raw.bytes.decode("utf-8"))
    if latest.path == target and raw_obj.get("$schema") == MANIFEST_SCHEMA:
        return None

    author = authorship_mod.read_authorship(project, message)
    if author.message is None:
        raise FdlError("say why the version is repackaged")
    author.git_head = None

    snap = local.remote(host, descriptor)
    manifest.all_files(snap)
    for key in CIRCUMSTANCES:
        if key != KEPT:
            snap.descriptor.pop(key, None)
    snap.descriptor[BASE] = latest.commit
    head = project.head()
    parent = max(head, latest.commit) if head is not None else latest.commit
    return commit_mod.record(
        project,
        snap,
        parent,
        author,
        local.PublishedInputs(host),
    )

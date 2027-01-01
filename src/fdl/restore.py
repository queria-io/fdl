"""Create a local commit from a published version (`fdl restore` and `fdl repackage`)."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import ExitStack, contextmanager, nullcontext
import copy
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from fdl import authorship as authorship_mod, commit as commit_mod, local, manifest, parts, versions as versions_mod
from fdl.authorship import Authorship
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import BASE, CIRCUMSTANCES, KEPT, MANIFEST_SCHEMA, RESTORED, dataset_id
from fdl.project import LOCKFILE, SOURCE, STATE_DIR, Project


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
    if not managed and KEPT in snap.descriptor and (
        KEPT in now_snap.descriptor or resume.file_only(now_snap)
    ):
        managed = "ducklake" not in project.settings() and not any(
            "path" in r and ("type" in r or "schema" in r)
            for r in source.get("resources", []) if isinstance(r, dict)
        )
    if managed and dataset_id(source) != dataset_id(snap.descriptor):
        raise FdlError("the restored release has another dataset id than datapackage.json")
    with (
        _restore_files(project, host, source, snap.descriptor, now_snap.descriptor),
        resume.restoring(project, host, snap, now_snap) if managed else nullcontext(),
    ):
        return commit_mod.record(
            project,
            snap,
            parent,
            authorship,
            local.ProjectInputs(host),
        )


def _pins(
    project: Project, source: dict[str, Any], previous: dict[str, Any], target: dict[str, Any]
) -> dict[str, Any] | None:
    """Recreate the lock from the release, without resolving dependencies again."""
    from fdl import upstream
    from fdl.semver import Version

    current: dict[str, Any] = {}
    upstream.attach(project, current)
    deps = manifest.DEPENDENCIES
    pins = target.get(deps, [])
    if current.get(deps, []) == pins:
        return None
    if current.get(deps, []) != previous.get(deps, []) and (project.head() or current):
        raise FdlError("uncommitted dependency changes: commit before restore")

    requests = upstream.declared(source, deps)
    entries: dict[str, Any] = {}
    for pin in pins:
        name = pin["name"]
        if name in entries:
            raise FdlError(f"duplicate restored dependency {name!r}")
        entry = {k: v for k, v in pin.items() if k != "name"}
        # A published pin omits the requested range. Keep a compatible one,
        # or use the exact version if the author changed or removed it.
        requested = requests.get(name)
        if (
            requested and requested.url == pin["url"]
            and requested.req.matches(Version.parse(pin["version"]))
        ):
            entry["requested"] = requested.requested
        else:
            entry["requested"] = {"url": pin["url"], "version": pin["version"]}
        upstream.validate_lock_entry(deps, name, entry)
        entries[name] = entry

    lock = {"$schema": manifest.LOCK_SCHEMA, "lockfileVersion": 2, deps: entries}
    upstream.check_lockfile(lock)
    source[deps] = {name: entry["requested"] for name, entry in entries.items()}
    return lock


@contextmanager
def _restore_files(
    project: Project, host: Host, source: dict[str, Any], target: dict[str, Any], latest: dict[str, Any]
) -> Iterator[None]:
    from fdl import checksum, disk, documents, file_resources

    files = [r for r in manifest.documents(target) if manifest.SOURCE_PATH in r]
    working = [
        r for r in source.get("resources", [])
        if file_resources.is_file(r)
    ]
    if not files and not working:
        yield
        return
    if dataset_id(source) != dataset_id(target):
        raise FdlError("the restored release has another dataset id than datapackage.json")

    root = project.root.resolve()
    head = project.head()
    previous = project.commit_manifest(head).descriptor if head else latest
    known = {
        r["name"]: r for r in manifest.documents(previous) if manifest.SOURCE_PATH in r
    }
    if head and set(known) != {item.get("name") for item in working}:
        raise FdlError("uncommitted resource declarations: commit before restore")
    tracked: set[Path] = set()
    for item in working:
        info = file_resources.metadata(item)
        old = known.get(info["name"])
        if not old or file_resources.declaration(old) != file_resources.declaration(info):
            raise FdlError(f"uncommitted resource declaration {item['name']!r}: commit before restore")
        dest = root / file_resources.source_path(item["path"])
        if dest.is_symlink() or dest.resolve() != dest:
            raise FdlError(f"unsafe resource path: {dest}")
        if dest.exists():
            if not dest.is_file() or old["hash"] != f"sha256:{disk.sha256_file(dest)}":
                raise FdlError(f"uncommitted resource changes: {dest}")
            tracked.add(dest)

    # Keep the old working tree untouched until every blob and pin is verified.
    with TemporaryDirectory(dir=root) as directory:
        stage = Path(directory)
        writes: dict[Path, Path] = {}
        seen: set[str] = set()
        for i, item in enumerate(files):
            rel = file_resources.source_path(item[manifest.SOURCE_PATH])
            dest = root / rel
            if rel.as_posix().casefold() in seen or dest.is_symlink() or dest.resolve() != dest:
                raise FdlError(f"unsafe or duplicate resource path: {dest}")
            seen.add(rel.as_posix().casefold())
            blob = manifest.StoredFile.from_dict(item)
            digest = checksum.named(blob.path)
            if not digest or blob.hash != f"sha256:{digest}":
                raise FdlError(f"invalid resource path or hash: {blob.path}")
            unchanged = dest.is_file() and disk.sha256_file(dest) == digest
            if dest.exists() and dest not in tracked and not unchanged:
                raise FdlError(f"refusing to overwrite untracked resource: {dest}")
            obj = host.store.read(blob.path)
            if obj is None or len(obj.bytes) != blob.require_bytes() or disk.sha256_bytes(obj.bytes) != digest:
                raise FdlError(f"missing or corrupt resource: {blob.path}")
            cache = documents.local(project, blob.path)
            if cache.is_symlink() or cache.resolve() != root / STATE_DIR / blob.path:
                raise FdlError(f"unsafe resource cache path: {cache}")
            cache.parent.mkdir(parents=True, exist_ok=True)
            staged = stage / str(i)
            staged.write_bytes(obj.bytes)
            os.replace(staged, cache)
            if unchanged:
                tracked.discard(dest)
                continue
            staged.write_bytes(obj.bytes)
            writes[dest] = staged

        source["resources"] = [
            r for r in source.get("resources", []) if r not in working
        ] + [file_resources.declaration(r) for r in files]
        for name in (SOURCE, LOCKFILE):
            path = root / name
            if path.is_symlink() or (path.exists() and not path.is_file()):
                raise FdlError(f"unsafe package file: {path}")
        lock = _pins(project, source, previous, target)
        if lock is not None:
            disk.write_json(stage / LOCKFILE, lock)
            writes[root / LOCKFILE] = stage / LOCKFILE
        disk.write_json(stage / SOURCE, source)
        writes[root / SOURCE] = stage / SOURCE

        # Roll back working files if catalog or commit creation fails.
        with ExitStack() as rollback:
            for i, dest in enumerate(tracked | writes.keys()):
                if dest.exists():
                    if not dest.is_file() or dest.is_symlink():
                        raise FdlError(f"unsafe restore destination: {dest}")
                    backup = stage / f"saved-{i}"
                    os.replace(dest, backup)
                    rollback.callback(os.replace, backup, dest)
                if dest in writes:
                    dest.parent.mkdir(parents=True, exist_ok=True)
                    os.replace(writes[dest], dest)
                    rollback.callback(dest.unlink, missing_ok=True)
            yield
            rollback.pop_all()


def repackage(
    project: Project,
    host: Host,
    message: list[str],
) -> str | None:
    """`fdl repackage`: create a local commit upgrading a legacy published descriptor."""
    source = project.source()
    ds_id = dataset_id(source)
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

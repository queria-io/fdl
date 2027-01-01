"""`fdl commit`: freeze the dataset source into an immutable local commit."""

from __future__ import annotations

from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
import copy
from dataclasses import dataclass, field
import os
from pathlib import Path
import shutil
import sys
import tempfile
from typing import Any
import uuid

from fdl import diff as diff_mod, local, manifest
from fdl.authorship import Authorship
from fdl.disk import sha256_file
from fdl.errors import FdlError
from fdl.file_stat import Observations
from fdl.host import Host
from fdl.store import S3Store
from fdl.manifest import (
    BASE,
    CIRCUMSTANCES,
    DATA_PATH,
    DEFINITIONS,
    DEPENDENCIES,
    KEPT,
    MANIFEST_SCHEMA,
    PROFILE,
    SQL,
    UNCHECKED,
    DataFile,
    Part,
    Snapshot,
    StoredFile,
    Tables,
    commit_ms,
    dataset_id,
    hashes,
    is_document,
    now_rfc3339,
    paths,
)
from fdl.project import SOURCE, Project
from fdl.uuidv7 import now_v7

SHOWN = 20


@dataclass
class FileInfo:
    bytes: int
    sha256: str
    rows: int
    lower: dict[str, Any] = field(default_factory=dict)
    upper: dict[str, Any] = field(default_factory=dict)
    nulls: dict[str, Any] = field(default_factory=dict)


def next_commit(parent: str | None, now: uuid.UUID | None = None) -> str:
    """Generate a UUIDv7 strictly greater in timestamp than `parent`."""
    cur = now if now is not None else now_v7()
    if parent is not None:
        next_ms = commit_ms(parent) + 1
        if next_ms >= (1 << 48):
            raise FdlError("UUIDv7 timestamp exhausted")
        if next_ms > (cur.int >> 80):
            # Replace top 48 bits with next_ms while preserving version/variant/random bits.
            low_80 = cur.int & ((1 << 80) - 1)
            return str(uuid.UUID(int=(next_ms << 80) | low_80))
    return str(cur)


@dataclass
class _Draft:
    manifest: Snapshot
    previous: Snapshot | None
    parent: str | None
    base: str | None
    known: Snapshot | None
    unknown: int

    def is_unchanged(self) -> bool:
        if self.previous is None:
            return False
        return (
            _content(self.previous.descriptor) == _content(self.manifest.descriptor)
            and len(self.previous.tables) == len(self.manifest.tables)
            and all(
                manifest.unchanged(self.previous.tables, self.manifest.tables, name)
                for name in self.previous.tables
            )
        )

    def changes(self) -> list[str]:
        if self.previous is not None:
            ch = diff_mod.compare(self.previous, self.manifest)
            lines = [str(c) for c in ch[:SHOWN]]
            more = len(ch) - SHOWN
            if more > 0:
                lines.append(f"and {more} more changes")
            return lines
        count = len(manifest.tables(self.manifest.descriptor))
        return [f"first commit: 1 table" if count == 1 else f"first commit: {count} tables"]


def uncommitted(
    project: Project,
    latest: tuple[str, Snapshot] | None,
    host: Host | None,
    file_info_fn: Callable[[Path, list[dict[str, Any]]], FileInfo],
) -> list[str]:
    from fdl import ducklake, profile

    dl = ducklake.catalog(project)
    sources = profile.Sources(project, dl, host.store if host else None)
    d = _draft(project, None, latest, host, file_info_fn, sources)
    if d.is_unchanged():
        return []
    return d.changes()


def commit(
    project: Project,
    part: Part | None,
    latest: tuple[str, Snapshot] | None,
    host: Host | None,
    file_info_fn: Callable[[Path, list[dict[str, Any]]], FileInfo],
    authorship_fn: Callable[[], Authorship],
) -> str | None:
    from fdl import ducklake, fetch, keys as keys_mod, profile

    dl = None if part == Part.META else ducklake.catalog(project)
    sources = profile.Sources(project, dl, host.store if host else None)
    with ExitStack() as stack:
        if dl is not None and host is not None and isinstance(host.store, S3Store):
            root = os.environ.get("FDL_SCAN_TEMP_DIR")
            if root:
                scratch = stack.enter_context(tempfile.TemporaryDirectory(dir=root))
                sources.mirror = Path(scratch).resolve()
                stack.callback(sources.close)
        d = _draft(project, part, latest, host, file_info_fn, sources)
        kept: dict[str, Any] | None = None
        if d.is_unchanged():
            entry = d.previous.descriptor.get(KEPT) if d.previous else None
            if part == Part.META or (isinstance(entry, dict) and DATA_PATH in entry):
                return None
            kept = fetch.keep(project, host, hosted_only=entry is not None)
            if kept is None:
                return None
        if d.unknown > 0:
            print(
                f"warning: {d.unknown} data files are not in the dataset directory: "
                "committed without a hash. Name the host that has them with --to",
                file=sys.stderr,
            )
        authorship = authorship_fn()
        if part == Part.META:
            kept = copy.deepcopy(d.previous.descriptor.get(KEPT)) if d.previous else None
        elif kept is None:
            kept = fetch.keep(project, host)

        if d.previous is not None:
            for loss in diff_mod.losses(d.previous, d.manifest):
                print(f"warning: {loss}", file=sys.stderr)

        resources = d.manifest.descriptor["resources"]
        keys_mod.check(resources, d.previous, sources)
        profile.attach(project, resources, d.known, sources)
        for k in CIRCUMSTANCES:
            d.manifest.descriptor.pop(k, None)
        if d.base is not None:
            d.manifest.descriptor[BASE] = d.base
        if kept is not None:
            d.manifest.descriptor[KEPT] = kept
        for line in d.changes():
            print(line, file=sys.stderr)
    return record(
        project,
        d.manifest,
        d.parent,
        authorship,
        local.ProjectInputs(host),
    )


def _draft(
    project: Project,
    part: Part | None,
    latest: tuple[str, Snapshot] | None,
    host: Host | None,
    file_info_fn: Callable[[Path, list[dict[str, Any]]], FileInfo],
    sources: Any,
) -> _Draft:
    from fdl import assets, descriptions, documents, parts, upstream

    if part is not None and latest is None:
        raise FdlError(
            "nothing is published: make the first commit without --data-only or --meta-only"
        )
    published = latest[1] if latest is not None else None
    meta_tables = published.descriptor if (published is not None and part == Part.META) else None
    checked = descriptions.read(project, meta_tables)
    inputs = checked.tables
    if checked.missing:
        raise FdlError(
            "\n".join(checked.missing)
            + "\nimport the data with `fdl table add`, or commit the descriptions alone with --meta-only"
        )
    doc_resources = documents.store(project, checked.documents)
    desc = checked.manifest()
    scans: Tables = (
        copy.deepcopy(published.tables)
        if (part == Part.META and published is not None)
        else inputs
    )
    if dataset_id(desc) is None:
        raise FdlError(
            f'{SOURCE} has no "id": add "id": "{now_v7()}" once and keep it; '
            "table UUIDs derive from it"
        )
    if published is not None and dataset_id(published.descriptor) != dataset_id(desc):
        raise FdlError(f"the latest version has another dataset id than {SOURCE}")

    resources = desc.get("resources")
    if not isinstance(resources, list):
        raise FdlError("datapackage.json has no resources array")
    parent = project.head()
    head_snap: Snapshot | None = None
    if parent is not None and (latest is None or project.commit_dir(parent).exists()):
        if host is not None:
            local.recover_catalog(project, host, parent)
        head_snap = project.commit_manifest(parent)

    observations = Observations(project.root)
    if (
        head_snap is not None and parent is not None
        and dataset_id(head_snap.descriptor) == dataset_id(desc)
    ):
        if part != Part.META:
            _reuse_direct(project, parent, head_snap, resources, scans)
        scans.update(_verified_imports(project, parent, head_snap, resources, scans, observations))

    for res in resources:
        if not isinstance(res, dict):
            raise FdlError("resource must be an object")
        name = res.get("name")
        if not isinstance(name, str):
            raise FdlError("missing table name")
        if name in scans:
            continue
        fields = (res.get("schema") or {}).get("fields") or []
        entries: list[DataFile] = []
        for rel_path in paths(res):
            path = project.root / rel_path
            before = observations.stamp(path)
            info = file_info_fn(path, fields)
            observations.record(path, rel_path, info.sha256, before)
            entries.append(
                DataFile(
                    file=StoredFile(
                        path=rel_path,
                        bytes=info.bytes,
                        hash=f"sha256:{info.sha256}",
                    ),
                    rows=info.rows,
                    nulls=dict(info.nulls),
                    lower=dict(info.lower) if info.lower else None,
                    upper=dict(info.upper) if info.upper else None,
                )
            )
        scans[name] = entries
    observations.save()

    for res in resources:
        if isinstance(res, dict):
            res.pop("path", None)
    resources.extend(doc_resources)

    if part == Part.DATA and published is not None:
        desc = parts.with_descriptions(desc, published.descriptor)

    upstream.attach(project, desc, part, published.descriptor if published else None)
    desc["$schema"] = MANIFEST_SCHEMA

    base = latest[0] if (latest is not None and part is not None) else None
    if latest is not None:
        latest_id, latest_snap = latest
        parent = max(parent, latest_id) if parent is not None else latest_id
        previous: Snapshot | None = latest_snap
    else:
        previous = head_snap
        head_snap = None

    earlier = [s for s in (previous, head_snap) if s is not None]
    known_snap = _merge_known(earlier)
    if known_snap is not None:
        _keep_decimal_bounds(desc, scans, known_snap)
    unknown = _add_hashes(project, scans, known_snap, host, sources)

    if known_snap is not None:
        for name, files in scans.items():
            old = known_snap.tables.get(name)
            if not old:
                continue
            current_by_path = {f.file.path: f.file for f in files}
            reuse_geom = bool(old[0].geometry) and all(
                f.file.hash is not None and current_by_path.get(f.file.path) == f.file
                for f in old
            )
            by_path = {
                f.file.path: f for f in old if reuse_geom or f.vector is not None
            }
            for f in files:
                before = by_path.get(f.file.path)
                if before is None:
                    continue
                if reuse_geom:
                    f.geometry = dict(before.geometry) if before.geometry is not None else None
                if (
                    f.file.hash is not None
                    and f.deletes is not None
                    and f.deletes.file.hash is not None
                    and f.file == before.file
                    and f.rows == before.rows
                    and f.deletes == before.deletes
                ):
                    f.vector = before.vector

    sources.set_tables(copy.deepcopy(scans), resources=resources)
    assets.attach(project, desc["resources"], earlier, part, sources)
    snap = Snapshot(descriptor=desc, tables=scans)
    return _Draft(
        manifest=snap,
        previous=previous,
        parent=parent,
        base=base,
        known=known_snap,
        unknown=unknown,
    )


def _reuse_direct(
    project: Project, parent: str, snapshot: Snapshot, resources: list[Any], scans: Tables
) -> None:
    """DuckLake paths are immutable. Reuse only positive local schema checks."""
    if not scans:
        return
    previous = {r["name"]: r for r in manifest.tables(snapshot.descriptor)}
    for res in resources:
        if not isinstance(res, dict):
            continue
        name = res.get("name")
        if not isinstance(name, str) or name not in scans or name not in previous:
            continue
        fields = (res.get("schema") or {}).get("fields")
        if not fields or fields != (previous[name].get("schema") or {}).get("fields"):
            continue
        if not (project.commit_dir(parent) / "catalog" / name / local.DIRECT).is_file():
            continue
        old = {f.file.path: f for f in snapshot.tables.get(name, [])}
        for entry in scans[name]:
            prior = old.get(entry.file.path)
            if (
                prior is not None and prior.deletes is None and entry.deletes is None
                and prior.file.hash and prior.file.bytes == entry.file.bytes
                and prior.rows == entry.rows
            ):
                path = project.root / entry.file.path
                entry.direct = path.is_file() and path.stat().st_size == prior.file.bytes


def _verified_imports(
    project: Project, parent: str, snapshot: Snapshot, resources: list[Any], scans: Tables,
    observations: Observations | None = None,
) -> Tables:
    """Check imported files against the local parent before reusing metadata."""
    observations = observations or Observations(project.root)
    previous = {r["name"]: r for r in manifest.tables(snapshot.descriptor)}
    candidates: list[tuple[str, DataFile]] = []
    for res in resources:
        if not isinstance(res, dict):
            continue
        name = res.get("name")
        if not isinstance(name, str) or name in scans or name not in previous:
            continue
        files = snapshot.tables.get(name)
        if not files or len(files) != 1:
            continue
        old = files[0]
        if old.deletes is not None or old.rows is None or not isinstance(old.file.hash, str):
            continue
        # Restrict reuse to the content-addressed layout written by table add.
        digest = old.file.hash.removeprefix("sha256:")
        expected = f"tables/{name.replace('.', '/')}/{digest}.parquet"
        if old.file.path != expected or paths(res) != [expected]:
            continue
        fields = (res.get("schema") or {}).get("fields")
        if not fields or fields != (previous[name].get("schema") or {}).get("fields"):
            continue
        candidates.append((name, old))

    def verify(item: tuple[str, DataFile]) -> bool:
        file = item[1].file
        path = project.root / file.path
        if not path.is_file() or path.stat().st_size != file.bytes or not file.hash:
            return False
        digest = file.hash.removeprefix("sha256:")
        before = observations.stamp(path)
        if observations.matches(file.path, digest, before):
            return observations.record(path, file.path, digest, before)
        elif f"sha256:{sha256_file(path)}" != file.hash:
            return False
        observations.record(path, file.path, digest, before)
        return True

    reused: Tables = {}
    if not candidates:
        return reused
    with ThreadPoolExecutor(max_workers=4) as pool:
        for (name, old), valid in zip(candidates, pool.map(verify, candidates)):
            if valid:
                entry = copy.deepcopy(old)
                entry.direct = (project.commit_dir(parent) / "catalog" / name / local.DIRECT).is_file()
                reused[name] = [entry]
    return reused


def _keep_decimal_bounds(desc: dict[str, Any], scans: Tables, known: Snapshot) -> None:
    from fdl import bounds as bounds_mod

    for res in desc.get("resources") or []:
        if not isinstance(res, dict) or not isinstance(res.get("name"), str):
            continue
        name = res["name"]
        files = scans.get(name)
        prev = known.tables.get(name)
        if not files or not prev:
            continue
        decimals = [
            (str(f["fdl:id"]), f["fdl:type"])
            for f in (res.get("schema") or {}).get("fields") or []
            if isinstance(f, dict)
            and isinstance(f.get("fdl:type"), str)
            and f["fdl:type"].startswith("decimal(")
            and isinstance(f.get("fdl:id"), int)
            and not isinstance(f.get("fdl:id"), bool)
        ]
        if not decimals:
            continue
        by_path = {f.file.path: f for f in prev}
        for df in files:
            if df.file.hash is not None:
                continue
            before = by_path.get(df.file.path)
            if before is None or before.file.bytes != df.file.bytes or before.rows != df.rows:
                continue
            for fid, kind in decimals:
                if (isinstance(df.lower, dict) and isinstance(df.lower.get(fid), str)) or (
                    isinstance(df.upper, dict) and isinstance(df.upper.get(fid), str)
                ):
                    continue
                lo_raw = before.lower.get(fid) if isinstance(before.lower, dict) else None
                hi_raw = before.upper.get(fid) if isinstance(before.upper, dict) else None
                lo = bounds_mod.normalize(kind, lo_raw, False) if isinstance(lo_raw, str) else None
                hi = bounds_mod.normalize(kind, hi_raw, True) if isinstance(hi_raw, str) else None
                if lo is not None and hi is not None:
                    if df.lower is None:
                        df.lower = {}
                    if df.upper is None:
                        df.upper = {}
                    df.lower[fid] = lo
                    df.upper[fid] = hi


def _for_each_file(tables_map: Tables, fn: Callable[[DataFile], None]) -> None:
    for files in tables_map.values():
        for df in files:
            fn(df)
            if df.deletes is not None:
                fn(df.deletes)


def _add_hashes(
    project: Project,
    tables_map: Tables,
    previous: Snapshot | None,
    host: Host | None,
    sources: Any,
) -> int:
    known_hashes = hashes(previous) if previous is not None else {}
    stored: list[tuple[str, int]] = []

    def _fill(df: DataFile) -> None:
        if df.file.hash is not None:
            return
        path = df.file.path
        local_p = project.root / path
        if path in known_hashes:
            df.file.hash = known_hashes[path]
        elif local_p.is_file():
            df.file.hash = f"sha256:{sha256_file(local_p)}"
        else:
            stored.append((path, df.file.require_bytes()))

    _for_each_file(tables_map, _fill)
    if host is None or not stored:
        return len(stored)

    # Only substitute a complete DuckLake data directory. Mixed and incremental
    # scans keep their original source, including any previously hashed deletes.
    mirror = sources.mirror
    if mirror is not None:
        count = sum(1 + int(df.deletes is not None) for files in tables_map.values() for df in files)
        if (
            count != len(stored)
            or len({path for path, _ in stored}) != count
            or sum(size for _, size in stored) > shutil.disk_usage(mirror).free
        ):
            mirror = None

    def _read_one(item: tuple[str, int]) -> tuple[str, str] | None:
        path, size = item
        if isinstance(host.store, S3Store):
            digest = host.store.stream_hash(path, size, mirror)
            return (path, digest) if digest is not None else None
        if host.store.matches(path, None, size) is False:
            raise FdlError(f"{path} on the host has another size than the DuckLake catalog says")
        h = host.store.hash(path)
        return (path, h) if h is not None else None

    with ThreadPoolExecutor(max_workers=4) as pool:
        found = dict(pair for pair in pool.map(_read_one, stored) if pair is not None)

    def _apply(df: DataFile) -> None:
        if df.file.path in found:
            df.file.hash = found[df.file.path]

    _for_each_file(tables_map, _apply)
    if mirror is not None and len(found) == len(stored):
        sources.use_mirror()
    if found:
        host.note_read(project, found)
    return len(stored) - len(found)


def _merge_known(earlier: list[Snapshot]) -> Snapshot | None:
    if not earlier:
        return None
    base = copy.deepcopy(earlier[0])
    for more in earlier[1:]:
        more_resources = more.descriptor.get("resources")
        base_resources = base.descriptor.get("resources")
        if not isinstance(more_resources, list) or not isinstance(base_resources, list):
            return None
        for name, sc in more.tables.items():
            if name not in base.tables:
                res = next(
                    (r for r in more_resources if isinstance(r, dict) and r.get("name") == name),
                    None,
                )
                if res is not None:
                    base.tables[name] = copy.deepcopy(sc)
                    base_resources.append(copy.deepcopy(res))
    return base


def record(
    project: Project,
    snapshot: Snapshot,
    parent: str | None,
    authorship: Authorship,
    inputs: local.Inputs,
) -> str:
    """Freeze `snapshot` as a new local commit and advance HEAD."""
    if parent is not None:
        snapshot.descriptor["fdl:parent"] = parent
    author: dict[str, Any] = {"name": authorship.name}
    if authorship.email is not None:
        author["email"] = authorship.email
    snapshot.descriptor["fdl:author"] = author
    if authorship.message is not None:
        snapshot.descriptor["fdl:message"] = authorship.message
    if authorship.git_head is not None:
        snapshot.descriptor["fdl:gitHead"] = authorship.git_head
    commit_id = next_commit(parent)
    snapshot.descriptor["fdl:commit"] = commit_id
    snapshot.descriptor["created"] = now_rfc3339()
    local.freeze(project, commit_id, snapshot, inputs, None)
    local.advance(project, commit_id)
    return commit_id


def _content(desc: dict[str, Any]) -> dict[str, Any]:
    from fdl import upstream

    m = copy.deepcopy(desc)
    for k in CIRCUMSTANCES:
        m.pop(k, None)
    for k in (DEPENDENCIES, DEFINITIONS):
        m[k] = upstream.identities(desc, k)
    for res in m.get("resources") or []:
        if not isinstance(res, dict):
            continue
        res.pop(PROFILE, None)
        res.pop(UNCHECKED, None)
        res.pop(SQL, None)
        if not is_document(res):
            res.pop("path", None)
        if isinstance(res.get("schema"), dict):
            diff_mod.normalize_keys(res["schema"])
    return m

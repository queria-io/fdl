"""One immutable, unpartitioned Iceberg v3 snapshot per local table.

Resolve metadata locally and check all pointers before using them. No table
data or network connection is needed to compare two frozen snapshots.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
import copy
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
import io
import json
import math
import os
from pathlib import Path
import re
import shutil
import struct
import tempfile
from typing import Any
import uuid
import zlib

import fastavro
import pyroaring

from fdl import bounds, disk, manifest
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import SOURCE, STATE_DIR, Project, identifier
from fdl.store import LocalStore, Store, check_key
from fdl.uuidv7 import parse_uuid, uuid5

# Older clients marked tables that qualified for a direct path at commit time.
DIRECT = "direct"
_EPOCH_DATE = date(1970, 1, 1)
_DECIMAL_RE = re.compile(r"^decimal\((\d+),\s*(\d+)\)$")


def present(project: Project, commit_id: str) -> bool:
    """Whether a valid local commit directory exists for `commit_id`."""
    try:
        manifest.commit_ms(commit_id)
    except FdlError:
        return False
    return project.commit_dir(commit_id).exists()


@dataclass(frozen=True)
class ProjectInputs:
    """Inputs come from the local project, falling back to an optional host."""

    host: Host | None = None


@dataclass(frozen=True)
class PublishedInputs:
    """Inputs come from a published host."""

    host: Host


Inputs = ProjectInputs | PublishedInputs


class Target:
    """Local commit target resolving input stores and local file:// URLs."""

    def __init__(self, root: Path, store: Store, inputs: Inputs) -> None:
        self.root = root
        self.store = store
        self.inputs = inputs

    def input(self, path: str) -> Store:
        if isinstance(self.inputs, PublishedInputs):
            return self.inputs.host.store
        if self.inputs.host is not None and not (self.root / path).is_file():
            return self.inputs.host.store
        return self.store

    def data_url(self, path: str) -> str:
        check_key(path)
        return disk.to_file_url(self.root, path)


def _key(path: str) -> str:
    return disk.sha256_bytes(path.encode("utf-8"))


def annotate(doc: dict[str, Any], files: Sequence[manifest.DataFile]) -> None:
    """Store FDL-only facts (SHA-256 hashes and delete sources) in table properties.

    Keys can be looked up from an existing data entry but cannot be used to
    enumerate data file locations.
    """
    if not isinstance(doc.get("properties"), dict):
        doc["properties"] = {}
    props = doc["properties"]
    for file in files:
        fid = _key(file.file.path)
        if file.file.hash is not None:
            props[f"fdl.sha256.{fid}"] = file.file.hash
        if file.deletes is not None:
            # The source Parquet must survive for resuming a DuckLake build.
            source: dict[str, Any] = {
                "path": file.deletes.file.path,
                "bytes": file.deletes.file.require_bytes(),
            }
            if file.deletes.file.hash is not None:
                source["hash"] = file.deletes.file.hash
            props[f"fdl.delete-source.{fid}"] = json.dumps(
                source, separators=(",", ":"), ensure_ascii=False
            )


def _namespace(m: dict[str, Any]) -> uuid.UUID:
    ds_id = manifest.dataset_id(m)
    if ds_id is None:
        raise FdlError("missing dataset ID")
    try:
        return parse_uuid(ds_id)
    except ValueError as exc:
        raise FdlError(f"invalid dataset ID: {exc}") from exc


def _table_name(resource: dict[str, Any]) -> str:
    name = resource.get("name")
    if not isinstance(name, str):
        raise FdlError("missing table name")
    check_key(name)
    if "/" in name:
        raise FdlError("invalid table name")
    return name


def freeze(
    project: Project,
    commit_id: str,
    snapshot: manifest.Snapshot,
    inputs: Inputs,
    adopted: bytes | None = None,
) -> None:
    """Write an immutable local commit directory with Iceberg v3 metadata."""
    from fdl import descriptions, fetch

    m = copy.deepcopy(snapshot.descriptor)
    tmp_path = _stage_catalog(project, commit_id, m, snapshot.tables, inputs)
    try:
        fetch.settle(project, m, commit_id)
        fetch.detach(tmp_path, m)
        for resource in manifest.tables(m):
            manifest.omit_physical_schema(resource)
        descriptions.check_manifest(m)
        disk.write_json(tmp_path / SOURCE, m)
        # Adoption must preserve the exact bytes already addressed by the host's hash.
        if adopted is not None:
            (tmp_path / "published.json").write_bytes(adopted)
        tmp_path.rename(project.commit_dir(commit_id))
    except BaseException:
        shutil.rmtree(tmp_path, ignore_errors=True)
        raise


def _stage_catalog(
    project: Project,
    commit_id: str,
    m: dict[str, Any],
    tables: manifest.Tables,
    inputs: Inputs,
) -> Path:
    """Write the Iceberg metadata of every table of `m` under a temporary commit directory."""
    from fdl import table

    sequence = manifest.commit_ms(commit_id)
    if m.get("fdl:commit") != commit_id:
        raise FdlError("commit ID mismatch")
    ns = _namespace(m)
    language = manifest.default_language(m)
    root = project.root.resolve()
    commits = root / STATE_DIR / "commits"
    commits.mkdir(parents=True, exist_ok=True)
    target_dir = commits / commit_id
    tmp_path = Path(tempfile.mkdtemp(dir=commits))
    try:
        dir_url = target_dir.as_uri()
        if not dir_url.endswith("/"):
            dir_url += "/"
        host = Host(
            name="local commit",
            store=LocalStore(tmp_path),
            url=dir_url,
        )
        target = Target(root=root, store=LocalStore(root), inputs=inputs)
        resources = m.get("resources")
        if not isinstance(resources, list):
            raise FdlError("missing resources")
        for r in resources:
            if not (isinstance(r, dict) and manifest.is_table(r)):
                continue
            name = _table_name(r)
            table_uuid = uuid5(ns, name)
            files = manifest.scan(tables, name)
            try:
                table.write_table(
                    host,
                    sequence,
                    r,
                    language,
                    f"catalog/{name}",
                    table_uuid,
                    target,
                    files,
                )
            except FdlError as exc:
                raise FdlError(f"freezing Iceberg table {name}: {exc}") from exc

            r.pop("path", None)
            r.pop("fdl:files", None)
    except BaseException:
        shutil.rmtree(tmp_path, ignore_errors=True)
        raise
    return tmp_path


def recover_catalog(project: Project, host: Host, commit_id: str) -> None:
    """Rebuild a missing local catalog from the same published commit.

    A build may restore only the published descriptor and HEAD. Rebuild the missing
    directory from that exact publication, never from a newer version. Leave an existing
    catalog alone so partial or corrupt snapshots fail closed.
    """
    from fdl import fetch, versions

    manifest.commit_ms(commit_id)
    commit_dir = project.commit_dir(commit_id)
    catalog = commit_dir / "catalog"
    if catalog.exists():
        return
    data = (commit_dir / SOURCE).read_bytes()
    if all("fdl:files" in t for t in manifest.tables(manifest.parse_manifest(data))):
        return
    listed = versions.Listed.find(versions.version_list(host), commit_id)
    if listed.expiring:
        raise FdlError(f"commit {commit_id} is expiring")
    verified = listed.verified(data)
    dataset = manifest.dataset_id(verified)
    if dataset is None or dataset != manifest.dataset_id(project.source()):
        raise FdlError(f"commit {commit_id} has another dataset id")
    stored = versions.stored_object(host.store, commit_id)
    if stored is None:
        raise FdlError(f"missing published manifest for {commit_id}")
    path, published = stored
    if listed.path != path or published.bytes != data:
        raise FdlError(f"published manifest differs from local commit {commit_id}")
    snapshot = remote(host, verified)
    tmp_path = _stage_catalog(
        project, commit_id, snapshot.descriptor, snapshot.tables, PublishedInputs(host)
    )
    try:
        # A push must compare the host with these bytes, not with a manifest made here.
        fetch.detach(commit_dir, snapshot.descriptor)
        (tmp_path / "published.json").write_bytes(data)
        os.replace(tmp_path / "published.json", commit_dir / "published.json")
        (tmp_path / "catalog").rename(catalog)
    finally:
        shutil.rmtree(tmp_path, ignore_errors=True)


def advance(project: Project, commit_id: str) -> None:
    """Atomically advance `.fdl/HEAD` to `commit_id`."""
    state = project.root / STATE_DIR
    state.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=state)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(f"{commit_id}\n")
        os.replace(tmp_name, state / "HEAD")
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise


def _description(project: Project, commit_id: str) -> dict[str, Any]:
    manifest.commit_ms(commit_id)
    try:
        m = disk.read_object(project.commit_dir(commit_id) / SOURCE)
    except FdlError as exc:
        raise FdlError(f"commit {commit_id} not found") from exc
    if m.get("fdl:commit") != commit_id:
        raise FdlError(f"commit ID mismatch for {commit_id}")
    return manifest.normalize_manifest(m)


def diff(project: Project, before: str, after: str) -> list[Any]:
    """Compare two local commits of the same dataset."""
    a = open_commit(project, before)
    b = open_commit(project, after)
    if _namespace(a.descriptor) != _namespace(b.descriptor):
        raise FdlError("cannot compare different datasets")
    from fdl import diff as diff_mod

    return diff_mod.compare(a, b)


diff_local = diff


def _tables_to_json(tables_map: manifest.Tables) -> dict[str, Any]:
    return {name: [df.to_dict() for df in files] for name, files in tables_map.items()}


def _unpack(descriptor: dict[str, Any]) -> manifest.Tables:
    """Move legacy `fdl:files` scans out of resources before comparing or reusing.

    A malformed scan must never look like an empty table to GC.
    """
    tables: manifest.Tables = {}
    resources = descriptor.get("resources")
    if not isinstance(resources, list):
        raise FdlError("missing resources")
    for resource in resources:
        if not (isinstance(resource, dict) and manifest.is_table(resource)):
            continue
        if "fdl:files" not in resource:
            continue
        entries = resource.pop("fdl:files")
        resource.pop("path", None)
        name = _table_name(resource)
        if not isinstance(entries, list):
            raise FdlError(f"invalid fdl:files for {name}")
        files: list[manifest.DataFile] = []
        for entry in entries:
            try:
                df = manifest.DataFile.from_dict(entry)
            except FdlError as exc:
                raise FdlError(f"invalid fdl:files for {name}: {exc}") from exc
            check_key(df.file.path)
            if df.deletes is not None:
                check_key(df.deletes.file.path)
                if df.deletes.deletes is not None:
                    raise FdlError(f"nested deletes for {name}")
            files.append(df)
        if name in tables:
            raise FdlError(f"duplicate table {name}")
        tables[name] = files
    return tables


def open_commit(project: Project, commit_id: str) -> manifest.Snapshot:
    """Open and validate a local commit snapshot."""
    from fdl import fetch

    descriptor = _description(project, commit_id)
    fetch.attach_local(project.commit_dir(commit_id), descriptor)
    tables = _unpack(descriptor)
    reader = _SnapshotReader.from_project(project, commit_id, descriptor)
    for tbl in manifest.tables(descriptor):
        if _table_name(tbl) not in tables:
            reader.scan(tbl, tables)
    return manifest.Snapshot(descriptor=descriptor, tables=tables)


def distribution(project: Project, commit_id: str, *, existing: bytes | None = None) -> bytes:
    """Choose a local encoding for a new or previously published commit.

    Never normalize bytes supplied by the host. An adopted publication has
    exactly one encoding. Otherwise a host may already have the frozen
    descriptor itself or the compatibility encoding from decision 74.
    """
    manifest.commit_ms(commit_id)
    commit_dir = project.commit_dir(commit_id)
    published = commit_dir / "published.json"
    if published.exists():
        return published.read_bytes()
    source = (commit_dir / SOURCE).read_bytes()
    if existing is None or existing == source or not (commit_dir / "catalog").exists():
        return source
    # Only for exact comparison with a host written by the previous CLI.
    snapshot = open_commit(project, commit_id)
    for table in manifest.tables(snapshot.descriptor):
        name = _table_name(table)
        files = manifest.scan(snapshot.tables, name)
        if (commit_dir / "catalog" / name / DIRECT).is_file():
            table["path"] = [f.file.path for f in files]
        table["fdl:files"] = [f.to_dict() for f in files]
    return json.dumps(snapshot.descriptor, indent=2, ensure_ascii=False).encode("utf-8")


def table_location(base: str, commit_id: str, name: str, location: object) -> tuple[str, int]:
    """Accept only this pinned table or its exact, package-local shared location."""
    qual = manifest.qualified(name)
    parts = qual.split(".")
    if len(parts) != 2 or not all(identifier(part) for part in parts):
        raise FdlError(f"invalid table name {name}")
    private = f"{manifest.catalog_dir(commit_id)}{qual}"
    if location == base + private:
        return private, manifest.commit_ms(commit_id)
    if isinstance(location, str) and location.startswith(base + "catalog/shared/"):
        key = location[len(base):]
        origin = key.split("/")[2]
        if key == f"catalog/shared/{origin}/{qual}" and re.fullmatch(
            r"[0-9a-f]{8}-[0-9a-f]{4}-7[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}", origin
        ):
            return key, manifest.commit_ms(origin)
    raise FdlError(f"inconsistent Iceberg REST response for {name}: invalid table location")


def remote(
    host: Host, descriptor: dict[str, Any], *, reuse: manifest.Snapshot | None = None,
    read_keys: set[str] | None = None, confirmed: dict[str, bytes] | None = None,
) -> manifest.Snapshot:
    """Load a published snapshot from a host store."""

    def _fetch(key: str) -> bytes | None:
        if confirmed and key in confirmed:
            if read_keys is not None:
                read_keys.add(key)
            return confirmed[key]
        obj = host.store.read(key)
        if obj is not None and read_keys is not None:
            read_keys.add(key)
        return obj.bytes if obj is not None else None

    from fdl import fetch

    snapshot = load(host.url, descriptor, _fetch, reuse=reuse)
    fetch.attach_remote(host, snapshot.descriptor)
    return snapshot


def load(
    base: str,
    descriptor: dict[str, Any],
    fetch: Callable[[str], bytes | None],
    *,
    reuse: manifest.Snapshot | None = None,
) -> manifest.Snapshot:
    """Select a table through pinned REST before following any Iceberg pointer."""
    from fdl import shared as sharing

    desc = copy.deepcopy(descriptor)
    tables = _unpack(desc)
    commit_id = desc.get("fdl:commit")
    if not isinstance(commit_id, str):
        raise FdlError("missing commit ID")
    ns = _namespace(desc)
    manifest.commit_ms(commit_id)
    catalog: dict[str, dict[str, Any]] = {}
    language = manifest.default_language(desc)
    pending = [tbl for tbl in manifest.tables(desc) if _table_name(tbl) not in tables]

    def _read_table(tbl: dict[str, Any]) -> manifest.Tables:
        name = _table_name(tbl)
        qualified_name = manifest.qualified(name)
        response_key = sharing.response_key(commit_id, name)

        resp_bytes = fetch(response_key)
        if resp_bytes is None:
            raise FdlError(f"missing {response_key}")
        response = _parse_json(resp_bytes, response_key)
        doc = response.get("metadata") if isinstance(response, dict) else None
        if not isinstance(doc, dict):
            raise FdlError(f"inconsistent Iceberg REST response at {response_key}")
        table_key, sequence = table_location(base, commit_id, name, doc.get("location"))
        prefix = table_key + "/"
        if response.get("metadata-location") != f"{base}{prefix}metadata/v1.metadata.json":
            raise FdlError(f"inconsistent Iceberg REST response at {response_key}")
        shared = prefix.startswith("catalog/shared/")
        if shared and (
            doc.get("last-sequence-number") != sequence
            or doc.get("last-updated-ms") != sequence
        ):
            raise FdlError(f"unsupported shared snapshot for {name}")

        def _validate(files: list[manifest.DataFile]) -> None:
            if shared and not (
                sharing.eligible(tbl, files)
                and sharing.matches(doc, uuid5(ns, qualified_name), tbl, language, files)
            ):
                raise FdlError(f"inconsistent shared snapshot for {name}")

        catalog[name] = doc
        # The same lock already validated this complete immutable table.
        # Still compare the new REST response and the logical schema.
        if shared and reuse and reuse.catalog.get(name) == doc and (
            manifest.dataset_id(reuse.descriptor) == manifest.dataset_id(desc)
        ):
            from fdl import table as table_mod

            # Reuse bypasses scan(), so restore the physical fields on this
            # release's logical resource before checking the shared schema.
            schemas = doc.get("schemas")
            if not isinstance(schemas, list) or len(schemas) != 1 or not isinstance(schemas[0], dict):
                raise FdlError(f"schema mismatch for {name}")
            table_mod.restore_schema(tbl, schemas[0], doc.get("last-column-id"))
            files = manifest.scan(reuse.tables, name)
            _validate(files)
            return {name: files}

        def _get(rel: str) -> bytes:
            key = f"{prefix}{rel}"
            data = fetch(key)
            if data is None:
                raise FdlError(f"missing Iceberg metadata {key}")
            return data

        with ThreadPoolExecutor(max_workers=3) as inner:
            meta_bytes, list_bytes, data_bytes = inner.map(
                _get, ("metadata/v1.metadata.json", "metadata/snap-1.avro", "metadata/data.avro")
            )
        if _parse_json(meta_bytes, f"{prefix}metadata/v1.metadata.json") != doc:
            raise FdlError(f"inconsistent Iceberg REST response at {response_key}")

        snapshots = doc.get("snapshots") if isinstance(doc, dict) else None
        has_deletes = (
            isinstance(snapshots, list)
            and len(snapshots) > 0
            and isinstance(snapshots[0], dict)
            and isinstance(snapshots[0].get("summary"), dict)
            and "total-delete-files" in snapshots[0]["summary"]
        )
        objects: dict[str, bytes] = {
            "metadata/v1.metadata.json": meta_bytes,
            "metadata/snap-1.avro": list_bytes,
            "metadata/data.avro": data_bytes,
        }
        if has_deletes:
            if shared:
                raise FdlError("unexpected shared deletion vector")
            with ThreadPoolExecutor(max_workers=2) as inner_del:
                f_del = inner_del.submit(_get, "metadata/deletes.avro")
                f_puf = inner_del.submit(_get, "data/deletes.puffin")
                objects["metadata/deletes.avro"] = f_del.result()
                objects["data/deletes.puffin"] = f_puf.result()

        reader = _SnapshotReader(
            remote=_Remote(base=base, uri=f"{base}{prefix}", objects=objects),
            commit_dir=Path(),
            ns=ns,
            sequence=sequence,
            language=language,
        )
        result: manifest.Tables = {}
        try:
            reader.scan(tbl, result)
        except FdlError as exc:
            raise FdlError(f"reading Iceberg snapshot {prefix}: {exc}") from exc
        _validate(manifest.scan(result, name))
        return result

    # Bound simultaneous metadata reads across tables.
    with ThreadPoolExecutor(max_workers=8) as pool:
        scans = list(pool.map(_read_table, pending))

    for scan_map in scans:
        for name, files in scan_map.items():
            if name in tables:
                raise FdlError("duplicate table")
            tables[name] = files
    return manifest.Snapshot(descriptor=desc, tables=tables, catalog=catalog)


@dataclass
class _Remote:
    base: str
    uri: str
    objects: dict[str, bytes]


class _SnapshotReader:
    def __init__(
        self,
        remote: _Remote | None,
        commit_dir: Path,
        ns: uuid.UUID,
        sequence: int,
        language: str,
    ) -> None:
        self.remote = remote
        self.commit_dir = commit_dir
        self.ns = ns
        self.sequence = sequence
        self.language = language

    @classmethod
    def from_project(
        cls, project: Project, commit_id: str, m: dict[str, Any]
    ) -> _SnapshotReader:
        return cls(
            remote=None,
            commit_dir=project.commit_dir(commit_id).resolve(),
            ns=_namespace(m),
            sequence=manifest.commit_ms(commit_id),
            language=manifest.default_language(m),
        )

    def scan(self, table_obj: dict[str, Any], tables: manifest.Tables) -> None:
        from fdl import table as table_mod

        name = _table_name(table_obj)
        tbl_dir = self.commit_dir / "catalog" / name

        def _read(rel: str) -> bytes:
            if self.remote is not None:
                data = self.remote.objects.get(rel)
                if data is None:
                    raise FdlError(f"missing {rel}")
                return data
            path = tbl_dir / rel
            try:
                return path.read_bytes()
            except OSError as exc:
                raise FdlError(f"missing {rel} for {name}: {exc}") from exc

        doc = _parse_json(_read("metadata/v1.metadata.json"), "metadata/v1.metadata.json")
        if not isinstance(doc, dict):
            raise FdlError(f"invalid Iceberg metadata for {name}")

        # A local commit records absolute file URLs. Validate their original
        # common root but only open metadata under the current project.
        original = Path()
        if self.remote is not None:
            location = self.remote.uri
        else:
            saved = doc.get("location")
            if not isinstance(saved, str):
                raise FdlError("missing table location")
            path = disk.from_file_url(saved)
            if path is None:
                raise FdlError("invalid local table URL")
            if len(path.parents) < 5:
                raise FdlError("missing dataset root")
            root = path.parents[4]
            commit_id = self.commit_dir.name
            if not commit_id:
                raise FdlError("missing commit directory")
            expected_path = root / STATE_DIR / "commits" / commit_id / "catalog" / name
            if not (root.is_absolute() and path == expected_path):
                raise FdlError(f"invalid local table location for {name}")
            original = root
            location = f"{saved}/"

        snapshots = doc.get("snapshots")
        schemas = doc.get("schemas")
        if not (
            isinstance(snapshots, list)
            and len(snapshots) == 1
            and isinstance(schemas, list)
            and len(schemas) == 1
        ):
            raise FdlError(f"unsupported snapshot history for {name}")

        snapshot = snapshots[0]
        if not (
            isinstance(snapshot, dict)
            and doc.get("format-version") == 3
            and doc.get("location") == location.rstrip("/")
            and doc.get("table-uuid") == str(uuid5(self.ns, name))
            and doc.get("current-snapshot-id") == self.sequence
            and snapshot.get("snapshot-id") == self.sequence
            and snapshot.get("manifest-list") == f"{location}metadata/snap-1.avro"
        ):
            raise FdlError(f"inconsistent Iceberg metadata for {name}")

        actual = copy.deepcopy(schemas[0])
        if not isinstance(actual, dict):
            raise FdlError(f"schema mismatch for {name}")
        table_mod.restore_schema(table_obj, actual, doc.get("last-column-id"))
        expected = table_mod.schema(table_obj, self.language)
        geo_types = _extract_geometry_types(actual)
        if actual != expected or doc.get("current-schema-id") != actual.get("schema-id"):
            raise FdlError(f"schema mismatch for {name}")
        geometry = geo_types if geo_types else None

        list_meta, manifests = _read_avro(
            _read("metadata/snap-1.avro"), "missing Iceberg manifest list"
        )
        if list_meta.get("format-version") != "3":
            raise FdlError(f"unsupported manifest list format version for {name}")
        if len(manifests) not in (1, 2):
            raise FdlError(f"unexpected manifest count for {name}")

        total_rows = 0
        files: list[manifest.DataFile] = []
        indices: dict[str, tuple[int, int]] = {}
        deleted: dict[int, int] = {}
        puffin: bytes | None = None
        props = doc.get("properties") if isinstance(doc.get("properties"), dict) else {}

        for index, entry in enumerate(manifests):
            filename = "data.avro" if index == 0 else "deletes.avro"
            if not (
                isinstance(entry, dict)
                and entry.get("manifest_path") == f"{location}metadata/{filename}"
                and entry.get("added_snapshot_id") == self.sequence
                and entry.get("sequence_number") == self.sequence
                and entry.get("partition_spec_id") == 0
            ):
                raise FdlError(f"unexpected Iceberg manifest for {name}")

            raw_manifest = _read(f"metadata/{filename}")
            if entry.get("manifest_length") != len(raw_manifest):
                raise FdlError(f"wrong length of {filename}")

            m_meta, m_entries = _read_avro(raw_manifest, f"invalid {filename} for {name}")
            if m_meta.get("format-version") != "3":
                raise FdlError(f"inconsistent manifest schema or content for {name}")
            m_schema_raw = m_meta.get("schema")
            if not isinstance(m_schema_raw, str):
                raise FdlError(f"inconsistent manifest schema or content for {name}")
            m_schema = _parse_json(m_schema_raw.encode("utf-8"), f"{filename} schema")
            if not isinstance(m_schema, dict):
                raise FdlError(f"inconsistent manifest schema or content for {name}")
            if geometry is not None:
                _extract_geometry_types(m_schema)
            expected_content = (
                "data"
                if entry.get("content") == 0
                else ("deletes" if entry.get("content") == 1 else None)
            )
            if m_schema != expected or m_meta.get("content") != expected_content:
                raise FdlError(f"inconsistent manifest schema or content for {name}")

            for item in m_entries:
                if not isinstance(item, dict) or item.get("status") not in (0, 1):
                    raise FdlError("unexpected removed file in local snapshot")
                df = item.get("data_file")
                if not isinstance(df, dict):
                    raise FdlError(f"invalid {filename} entry for {name}")
                rows = int(df["record_count"])
                file_path = df.get("file_path")
                if not isinstance(file_path, str):
                    raise FdlError(f"missing file_path in {filename}")

                if index == 0:
                    if not (
                        df.get("content") == 0
                        and str(df.get("file_format", "")).upper() == "PARQUET"
                    ):
                        raise FdlError("unsupported local data file")
                    if self.remote is not None:
                        if not file_path.startswith(self.remote.base):
                            raise FdlError("file outside dataset")
                        rel_path = file_path[len(self.remote.base) :]
                    else:
                        absolute = disk.from_file_url(file_path)
                        if absolute is None:
                            raise FdlError("invalid local data URL")
                        try:
                            rel_path = disk.slashed(absolute.relative_to(original))
                        except ValueError as exc:
                            raise FdlError("file outside dataset") from exc
                    check_key(rel_path)
                    if file_path in indices:
                        raise FdlError("duplicate data file")
                    indices[file_path] = (len(indices), rows)
                    raw_hash = props.get(f"fdl.sha256.{_key(rel_path)}")
                    file_hash = raw_hash if isinstance(raw_hash, str) else None
                    total_rows += rows
                    nulls, lower, upper = _restore_metrics(df, expected)
                    files.append(
                        manifest.DataFile(
                            file=manifest.StoredFile(
                                path=rel_path,
                                bytes=int(df["file_size_in_bytes"]),
                                hash=file_hash,
                                mediatype=None,
                            ),
                            rows=rows,
                            nulls=nulls,
                            lower=lower,
                            upper=upper,
                            deletes=None,
                            geometry=dict(geometry) if geometry is not None else None,
                            vector=None,
                        )
                    )
                else:
                    if not (
                        df.get("content") == 1
                        and str(df.get("file_format", "")).upper() == "PUFFIN"
                        and file_path == f"{location}data/deletes.puffin"
                    ):
                        raise FdlError("unsupported delete file")
                    target_path = df.get("referenced_data_file")
                    if not isinstance(target_path, str):
                        raise FdlError("missing DV target")
                    if target_path not in indices:
                        raise FdlError("unknown DV target")
                    i, total = indices[target_path]
                    if puffin is None:
                        puffin = _read("data/deletes.puffin")
                    blob = _vector(puffin, df, total)
                    if i in deleted:
                        raise FdlError("duplicate deletion vector")
                    deleted[i] = rows
                    fid = _key(files[i].file.path)
                    origin = props.get(f"fdl.delete-source.{fid}")
                    if not isinstance(origin, str):
                        raise FdlError("missing delete source")
                    source = manifest.StoredFile.from_dict(
                        _parse_json(origin.encode("utf-8"), "delete source")
                    )
                    check_key(source.path)
                    source.require_bytes()
                    files[i].deletes = manifest.DataFile(
                        file=source,
                        rows=rows,
                    )
                    files[i].vector = blob

        summary = snapshot.get("summary") if isinstance(snapshot.get("summary"), dict) else {}
        removed = sum(deleted.values())
        if not (
            summary.get("total-records", "") == str(total_rows)
            and summary.get("total-position-deletes", "0") == str(removed)
            and summary.get("total-data-files", "") == str(len(indices))
            and summary.get("total-delete-files", "0") == str(len(deleted))
        ):
            raise FdlError(f"incomplete Iceberg snapshot for {name}")
        if name in tables:
            raise FdlError(f"duplicate table {name}")
        tables[name] = files


def _parse_json(data: bytes, label: str) -> Any:
    try:
        return json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid JSON in {label}: {exc}") from exc


def _extract_geometry_types(schema_obj: dict[str, Any]) -> dict[int, str]:
    """Replace Iceberg `geometry(...)` field types with `binary` and return their map."""
    fields = schema_obj.get("fields")
    if not isinstance(fields, list):
        raise FdlError("missing fields")
    geo_types: dict[int, str] = {}
    for fld in fields:
        if (
            isinstance(fld, dict)
            and isinstance(fld.get("type"), str)
            and fld["type"].startswith("geometry(")
        ):
            fid = fld.get("id")
            if not isinstance(fid, int):
                raise FdlError("missing geometry field ID")
            geo_types[fid] = fld["type"]
            fld["type"] = "binary"
    return geo_types


def _read_avro(data: bytes, context: str) -> tuple[dict[str, str], list[Any]]:
    try:
        reader = fastavro.reader(io.BytesIO(data))
        meta = dict(reader.metadata)
        records = list(reader)
        return meta, records
    except Exception as exc:
        raise FdlError(f"{context}: {exc}") from exc


def _kv_pairs(raw: Any) -> list[tuple[int, Any]]:
    """Extract `(field_id, value)` pairs from an Avro key-value list or dict."""
    if isinstance(raw, list):
        out: list[tuple[int, Any]] = []
        for item in raw:
            if isinstance(item, dict) and "key" in item and "value" in item:
                out.append((int(item["key"]), item["value"]))
        return out
    if isinstance(raw, dict):
        return [(int(k), v) for k, v in raw.items()]
    return []


def _format_decimal(value: int, scale: int) -> str:
    sign = "-" if value < 0 else ""
    digits = str(abs(value)).rjust(scale + 1, "0")
    if scale > 0:
        whole = digits[:-scale]
        frac = digits[-scale:]
        return f"{sign}{whole}.{frac}"
    return f"{sign}{digits}"


def _format_timestamp_micros(micros: int) -> str | None:
    try:
        dt = datetime(1970, 1, 1, tzinfo=timezone.utc) + timedelta(microseconds=micros)
    except OverflowError:
        return None
    if not (0 <= dt.year <= 9999):
        return None
    return (
        f"{dt.year:04d}-{dt.month:02d}-{dt.day:02d}"
        f"T{dt.hour:02d}:{dt.minute:02d}:{dt.second:02d}.{dt.microsecond:06d}"
    )


def _decode_bound(iceberg_type: Any, raw: bytes) -> str | None:
    """Decode an Iceberg single-value binary bound into FDL's canonical string form."""
    if not isinstance(iceberg_type, str) or not isinstance(raw, (bytes, bytearray)):
        return None
    b = bytes(raw)
    if iceberg_type == "boolean":
        if len(b) != 1:
            return None
        return "true" if b[0] != 0 else "false"
    if iceberg_type == "int":
        if len(b) != 4:
            return None
        return str(struct.unpack("<i", b)[0])
    if iceberg_type == "long":
        if len(b) != 8:
            return None
        return str(struct.unpack("<q", b)[0])
    if iceberg_type == "float":
        if len(b) != 4:
            return None
        val = struct.unpack("<f", b)[0]
        if not math.isfinite(val):
            return None
        return bounds.format_f32(val)
    if iceberg_type == "double":
        if len(b) != 8:
            return None
        val = struct.unpack("<d", b)[0]
        if not math.isfinite(val):
            return None
        return bounds.format_f64(val)
    if iceberg_type == "string":
        try:
            return b.decode("utf-8")
        except UnicodeDecodeError:
            return None
    if iceberg_type == "date":
        if len(b) != 4:
            return None
        days = struct.unpack("<i", b)[0]
        try:
            d = _EPOCH_DATE + timedelta(days=days)
        except OverflowError:
            return None
        if not (0 <= d.year <= 9999):
            return None
        return f"{d.year:04d}-{d.month:02d}-{d.day:02d}"
    if iceberg_type == "time":
        if len(b) != 8:
            return None
        us = struct.unpack("<q", b)[0]
        if not (0 <= us < 86_400_000_000):
            return None
        total_secs, frac = divmod(us, 1_000_000)
        h, rem = divmod(total_secs, 3600)
        m, s = divmod(rem, 60)
        return f"{h:02d}:{m:02d}:{s:02d}.{frac:06d}"
    if iceberg_type == "timestamp":
        if len(b) != 8:
            return None
        return _format_timestamp_micros(struct.unpack("<q", b)[0])
    if iceberg_type == "timestamptz":
        if len(b) != 8:
            return None
        text = _format_timestamp_micros(struct.unpack("<q", b)[0])
        return f"{text}Z" if text is not None else None
    m = _DECIMAL_RE.match(iceberg_type)
    if m:
        scale = int(m.group(2))
        if scale <= 38 and len(b) > 0:
            unscaled = int.from_bytes(b, "big", signed=True)
            return _format_decimal(unscaled, scale)
    return None


def _restore_metrics(
    data_file: dict[str, Any], schema_obj: dict[str, Any]
) -> tuple[dict[str, Any], dict[str, str] | None, dict[str, str] | None]:
    """Decode `null_value_counts`, `lower_bounds`, and `upper_bounds` sorted by field ID."""
    field_types: dict[int, Any] = {}
    for fld in schema_obj.get("fields") or []:
        if isinstance(fld, dict) and isinstance(fld.get("id"), int):
            field_types[fld["id"]] = fld.get("type")

    def _decode_bounds(raw_bounds: Any) -> dict[str, str] | None:
        pairs: list[tuple[int, str]] = []
        for fid, raw_val in _kv_pairs(raw_bounds):
            ftype = field_types.get(fid)
            text = _decode_bound(ftype, raw_val)
            if text is not None:
                pairs.append((fid, text))
        if not pairs:
            return None
        pairs.sort(key=lambda p: p[0])
        return {str(fid): val for fid, val in pairs}

    null_pairs = sorted(
        ((fid, int(val)) for fid, val in _kv_pairs(data_file.get("null_value_counts"))),
        key=lambda p: p[0],
    )
    nulls: dict[str, Any] = {str(fid): val for fid, val in null_pairs}
    lower = _decode_bounds(data_file.get("lower_bounds"))
    upper = _decode_bounds(data_file.get("upper_bounds"))
    return nulls, lower, upper


def _vector(buf: bytes, file_entry: dict[str, Any], total: int) -> bytes:
    """Validate and slice a Puffin deletion vector blob."""
    if not (
        buf.startswith(b"PFA1")
        and buf.endswith(b"PFA1")
        and len(buf) == int(file_entry["file_size_in_bytes"])
    ):
        raise FdlError("invalid Puffin file")
    start = file_entry.get("content_offset")
    size = file_entry.get("content_size_in_bytes")
    if not isinstance(start, int) or start < 0:
        raise FdlError("missing DV offset")
    if not isinstance(size, int) or size < 0:
        raise FdlError("missing DV length")
    end = start + size
    if end > len(buf):
        raise FdlError("truncated DV")
    blob = buf[start:end]
    if not (
        size >= 12
        and blob[:4] == (size - 8).to_bytes(4, "big")
        and blob[4:8] == b"\xd1\xd3\x39\x64"
        and blob[size - 4 :] == (zlib.crc32(blob[4 : size - 4]) & 0xFFFFFFFF).to_bytes(4, "big")
    ):
        raise FdlError("invalid DV checksum or header")
    try:
        bitmap = pyroaring.BitMap64.deserialize(blob[8 : size - 4])
    except Exception as exc:
        raise FdlError(f"invalid DV bitmap: {exc}") from exc
    if len(bitmap) != int(file_entry["record_count"]) or (
        len(bitmap) > 0 and bitmap.max() >= total
    ):
        raise FdlError("invalid DV positions")
    return blob

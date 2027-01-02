"""Keep and fetch single-snapshot DuckLake catalogs for incremental builds."""

from __future__ import annotations

import json
import os
import re
from pathlib import Path
import sys
from typing import Any

from fdl import disk, ducklake, local as local_mod, manifest, versions as versions_mod
from fdl.disk import sha256_bytes, sha256_file, write_json
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import HEAD, KEPT, dataset_id
from fdl.project import SOURCE, STATE_DIR, Project
from fdl.sql import sql_ident, sql_path, sql_string
from fdl.uuidv7 import parse_uuid

LINEAGE_BASE = "base"


def _catalog_rel(commit_id: str) -> str:
    return f"commits/{commit_id}.db"


def local(project: Project, rel: str) -> Path:
    return project.root / STATE_DIR / rel


local_path = local


def recovery_key(commit_id: str) -> str:
    manifest.commit_ms(commit_id)
    return f"commits/{commit_id}/recovery.json"


def _validate(entry: Any) -> dict[str, Any]:
    """A recovery record may only address a single catalog in this store."""
    if not (
        isinstance(entry, dict)
        and set(entry) <= {"path", "bytes", "hash", LINEAGE_BASE}
        and type(entry.get("bytes")) is int and entry["bytes"] >= 0
        and isinstance(entry.get("hash"), str)
        and re.fullmatch("sha256:[0-9a-f]{64}", entry["hash"])
    ):
        raise FdlError("invalid DuckLake recovery record")
    for key in ("path", LINEAGE_BASE):
        if key == LINEAGE_BASE and key not in entry:
            continue
        path = entry.get(key)
        if not isinstance(path, str) or not re.fullmatch(r"commits/[a-f0-9-]{36}\.db", path):
            raise FdlError("invalid DuckLake recovery path")
        manifest.commit_ms(path[8:-3])
    return entry


def recovery(snapshot: manifest.Snapshot) -> dict[str, Any]:
    """Only writers need original filenames, edit lineage and DuckLake inputs."""
    desc = snapshot.descriptor
    entry: dict[str, Any] = {"commit": desc["fdl:commit"]}
    if KEPT in desc:
        entry["catalog"] = _validate(desc[KEPT])
    for field in ("parent", "base"):
        key = f"fdl:{field}"
        if key in desc:
            entry[field] = desc[key]
    paths = {
        r["name"]: r[manifest.SOURCE_PATH] for r in manifest.documents(desc)
        if manifest.SOURCE_PATH in r
    }
    if paths:
        entry["files"] = paths
    for name, files in snapshot.tables.items():
        sources = {df.file.path: df.deletes.file.to_dict() for df in files if df.deletes}
        if sources:
            entry.setdefault("deletes", {})[name] = sources
    return entry


def detach(directory: Path, descriptor: dict[str, Any], tables: manifest.Tables) -> None:
    write_json(directory / "recovery.json", recovery(manifest.Snapshot(descriptor, tables)))
    for key in (KEPT, "fdl:parent", manifest.BASE):
        descriptor.pop(key, None)
    for resource in manifest.documents(descriptor):
        resource.pop(manifest.SOURCE_PATH, None)


def _attach(entry: Any, descriptor: dict[str, Any], tables: manifest.Tables | None) -> None:
    from fdl.file_resources import source_path
    from fdl.store import check_key

    if (
        not isinstance(entry, dict)
        or set(entry) - {"commit", "catalog", "parent", "base", "files", "deletes"}
        or entry.get("commit") != descriptor["fdl:commit"]
    ):
        raise FdlError("invalid writer recovery record")
    descriptor.pop(KEPT, None)
    if "catalog" in entry:
        descriptor[KEPT] = _validate(entry["catalog"])
    for field in ("parent", "base"):
        descriptor.pop(f"fdl:{field}", None)
        if field in entry:
            if not isinstance(entry[field], str):
                raise FdlError("invalid recovery lineage")
            manifest.commit_ms(entry[field])
            descriptor[f"fdl:{field}"] = entry[field]
    paths = entry.get("files", {})
    if not isinstance(paths, dict):
        raise FdlError("invalid recovery file paths")
    documents = {r["name"]: r for r in manifest.documents(descriptor)}
    for doc in documents.values():
        doc.pop(manifest.SOURCE_PATH, None)
    for name, path in paths.items():
        if name not in documents:
            raise FdlError(f"unknown recovery resource {name}")
        documents[name][manifest.SOURCE_PATH] = source_path(path).as_posix()
    if tables is None:
        return
    deletes = entry.get("deletes", {})
    if not isinstance(deletes, dict):
        raise FdlError("invalid recovery delete sources")
    for name, files in tables.items():
        sources = deletes.get(name, {})
        if not isinstance(sources, dict):
            raise FdlError(f"invalid delete sources for {name}")
        for df in files:
            if df.vector is None:
                continue
            source = sources.get(df.file.path)
            if (
                not isinstance(source, dict)
                or type(source.get("bytes")) is not int
                or source["bytes"] < 0
                or ("hash" in source and not (
                    isinstance(source["hash"], str)
                    and re.fullmatch("sha256:[0-9a-f]{64}", source["hash"])
                ))
            ):
                raise FdlError(f"missing or invalid delete source for {name}")
            stored = manifest.StoredFile.from_dict(source)
            check_key(stored.path)
            df.deletes = manifest.DataFile(stored, df.vector_rows)
    if recovery(manifest.Snapshot(descriptor, tables)) != entry:
        raise FdlError("inconsistent writer recovery record")


def attach_local(directory: Path, descriptor: dict[str, Any], tables: manifest.Tables | None = None) -> None:
    record = directory / "recovery.json"
    if not record.is_file():
        raise FdlError(f"missing recovery record {record}")
    _attach(disk.read_object(record), descriptor, tables)


def attach_remote(host: Host, descriptor: dict[str, Any], tables: manifest.Tables | None = None) -> None:
    key = recovery_key(descriptor["fdl:commit"])
    obj = host.store.read(key)
    if obj is None:
        raise FdlError(f"missing recovery record {key}")
    try:
        _attach(json.loads(obj.bytes), descriptor, tables)
    except (ValueError, UnicodeError) as exc:
        raise FdlError(f"invalid {key}: {exc}") from exc


def push_recovery(host: Host, commit_id: str, snapshot: manifest.Snapshot) -> None:
    key = recovery_key(commit_id)
    payload = json.dumps(recovery(snapshot), sort_keys=True, separators=(",", ":")).encode()
    if not host.store.create(key, payload):
        existing = host.store.read(key)
        if existing is None or existing.bytes != payload:
            raise FdlError(f"conflicting writer recovery record {key}")


def _draft_path(project: Project) -> Path:
    return project.root / STATE_DIR / "ducklake.db"


def _lineage_path(project: Project) -> Path:
    return project.root / STATE_DIR / "lineage.json"


def _read_lineage(project: Project) -> dict[str, str | None]:
    p = _lineage_path(project)
    if not p.exists():
        return {"last": None, "pushed": None}
    return json.loads(p.read_text(encoding="utf-8"))


def _write_lineage(project: Project, lineage: dict[str, str | None]) -> None:
    write_json(_lineage_path(project), lineage)


def keep(project: Project) -> dict[str, Any] | None:
    """Copy the latest snapshot of the source's DuckLake catalog into `.fdl/ducklake.db`."""
    settings = project.settings()
    dl_val = ducklake.working_config(project.root, settings)
    if dl_val is None:
        return None
    cfg = ducklake.config(dl_val)
    to = _draft_path(project)
    to.parent.mkdir(parents=True, exist_ok=True)
    if to.exists():
        to.unlink()
    src_db = project.root / cfg.catalog
    try:
        reason = _copy_latest(src_db, to, cfg.path)
    except FdlError:
        raise
    except Exception as exc:
        raise FdlError(f"cannot copy the DuckLake catalog: {exc}") from exc
    if reason is not None:
        print(
            f"warning: the DuckLake catalog is not kept, so `fdl ducklake fetch` cannot get it: {reason}",
            file=sys.stderr,
        )
        return None
    entry: dict[str, Any] = {
        "bytes": to.stat().st_size,
        "hash": f"sha256:{sha256_file(to)}",
    }
    return entry


def settle(project: Project, desc: dict[str, Any], commit_id: str) -> None:
    """Move `.fdl/ducklake.db` to `.fdl/commits/<id>.db` and record lineage."""
    entry = desc.get(KEPT)
    if isinstance(entry, dict) and "path" not in entry:
        rel = _catalog_rel(commit_id)
        dest = local_path(project, rel)
        dest.parent.mkdir(parents=True, exist_ok=True)
        os.replace(_draft_path(project), dest)
        entry["path"] = rel
        lineage = _read_lineage(project)
        if lineage.get("pushed"):
            entry[LINEAGE_BASE] = lineage["pushed"]
        lineage["last"] = rel
        _write_lineage(project, lineage)


def _copy_latest(src: Path, dst: Path, data_path: str) -> str | None:
    import duckdb

    con = duckdb.connect(":memory:")
    try:
        con.execute(f"ATTACH {sql_path(src)} AS m (READ_ONLY)")
        row = con.execute(
            "SELECT count(*) > 0 FROM m.ducklake_metadata WHERE key = 'encrypted' AND value = 'true'"
        ).fetchone()
        if row and row[0]:
            return "it holds the keys of encrypted files"
        srow = con.execute(
            "SELECT regexp_extract(tags['storage_version'], '^v[0-9.]+') FROM duckdb_databases() "
            "WHERE database_name = 'm'"
        ).fetchone()
        storage = srow[0] if srow and srow[0] else ""
        if not storage:
            return "it is not in a DuckDB database"
        if not storage.startswith("v1."):
            storage = "v1.5.0"
        con.execute(
            f"ATTACH {sql_path(dst)} AS c (STORAGE_VERSION {sql_string(storage)}, BLOCK_SIZE 16384)"
        )
        con.execute("COPY FROM DATABASE m TO c (SCHEMA)")
        tables = con.execute(
            "SELECT table_name, list(column_name ORDER BY column_index) "
            "FILTER (column_name IN ('table_id', 'data_file_id', 'file_id', 'macro_id', "
            "'mapping_id', 'end_snapshot', '_ducklake_end_snapshot'))::VARCHAR[]::JSON::VARCHAR "
            "FROM duckdb_columns() WHERE database_name = 'm' GROUP BY table_name ORDER BY table_name"
        ).fetchall()

        legacy_schema = "SELECT schema_id FROM m.ducklake_schema WHERE schema_name = '_tabledoc'"
        tables_kept = (
            f"SELECT table_id FROM m.ducklake_table "
            f"WHERE end_snapshot IS NULL AND schema_id NOT IN ({legacy_schema})"
        )
        files_sql = (
            f"SELECT data_file_id FROM m.ducklake_data_file "
            f"WHERE end_snapshot IS NULL AND table_id IN ({tables_kept})"
        )
        latest_snap = "SELECT max(snapshot_id) FROM m.ducklake_snapshot"
        has_macros = any(t[0] == "ducklake_macro_impl" for t in tables)

        for tname, cols_json in tables:
            cols: list[str] = json.loads(cols_json) if cols_json else []
            end_col = next((c for c in cols if c.endswith("end_snapshot")), None)
            live = f"{sql_ident(end_col)} IS NULL" if end_col else "true"
            if tname in ("ducklake_snapshot", "ducklake_snapshot_changes"):
                keep_sql = f"snapshot_id = ({latest_snap})"
            elif tname == "ducklake_files_scheduled_for_deletion":
                keep_sql = "false"
            elif tname.startswith("ducklake_inlined_delete_"):
                keep_sql = f"file_id IN ({files_sql})"
            elif tname.startswith("ducklake_inlined_data_") and tname != "ducklake_inlined_data_tables":
                keep_sql = (
                    f"{live} AND {sql_string(tname)} IN "
                    f"(SELECT table_name FROM m.ducklake_inlined_data_tables WHERE table_id IN ({tables_kept}))"
                )
            elif tname in ("ducklake_schema", "ducklake_view"):
                keep_sql = f"{live} AND schema_id NOT IN ({legacy_schema})"
            elif tname == "ducklake_name_mapping":
                keep_sql = (
                    f"mapping_id IN (SELECT mapping_id FROM m.ducklake_column_mapping "
                    f"WHERE table_id IN ({tables_kept}))"
                )
            elif "macro_id" in cols:
                keep_sql = (
                    f"{live} AND macro_id IN (SELECT macro_id FROM m.ducklake_macro WHERE end_snapshot IS NULL)"
                )
            elif "data_file_id" in cols:
                keep_sql = f"{live} AND data_file_id IN ({files_sql})"
            elif "table_id" in cols:
                keep_sql = f"{live} AND (table_id IS NULL OR table_id IN ({tables_kept}))"
            else:
                keep_sql = live
            ident = sql_ident(tname)
            con.execute(f"INSERT INTO c.{ident} SELECT * FROM m.{ident} WHERE {keep_sql}")

        from fdl import resume

        resume.keep_column_ids(con)
        con.execute(
            "UPDATE c.ducklake_table_column_stats "
            "SET min_value = NULL, max_value = NULL, extra_stats = NULL"
        )
        con.execute(
            f"UPDATE c.ducklake_file_column_stats SET min_value = NULL, max_value = NULL "
            f"WHERE (table_id, column_id) IN ({ducklake.MISJUDGED})"
        )
        data_row = con.execute(
            "SELECT value FROM c.ducklake_metadata WHERE key = 'data_path' AND scope IS NULL"
        ).fetchone()
        orig_data = data_row[0] if data_row else ""
        # A table created alongside its schema can have an absolute path
        # on Windows. Only rebase an immediate child of the recorded schema.
        if orig_data.endswith("/"):
            con.execute(
                "UPDATE c.ducklake_table t SET path = substr(t.path, length(d.dir) + 1), path_is_relative = true "
                "FROM (SELECT schema_id, ? || path AS dir FROM c.ducklake_schema "
                "WHERE path_is_relative AND regexp_full_match(path, '[a-zA-Z0-9_-]+/')) d "
                "WHERE t.schema_id = d.schema_id AND NOT t.path_is_relative AND starts_with(t.path, d.dir) "
                "AND regexp_full_match(substr(t.path, length(d.dir) + 1), '[a-zA-Z0-9_-]+/')",
                [orig_data],
            )
        for ftbl in ("ducklake_data_file", "ducklake_delete_file"):
            con.execute(
                f"UPDATE c.{ftbl} f SET path = substr(f.path, length(d.dir) + 1), path_is_relative = true "
                "FROM (SELECT t.table_id, ? || s.path || t.path AS dir "
                "FROM c.ducklake_table t JOIN c.ducklake_schema s USING (schema_id) "
                "WHERE t.path_is_relative AND s.path_is_relative) d "
                "WHERE f.table_id = d.table_id AND NOT f.path_is_relative AND starts_with(f.path, d.dir)",
                [orig_data],
            )
        outside = con.execute(
            "SELECT (SELECT count(*) FROM c.ducklake_data_file WHERE NOT path_is_relative) "
            "+ (SELECT count(*) FROM c.ducklake_delete_file WHERE NOT path_is_relative) "
            "+ (SELECT count(*) FROM c.ducklake_table WHERE NOT path_is_relative) "
            "+ (SELECT count(*) FROM c.ducklake_schema WHERE NOT path_is_relative)"
        ).fetchone()[0]
        if outside > 0:
            return f"{outside} of its paths are absolute"
        macros_sql = (
            "UNION ALL SELECT macro_name, sql FROM c.ducklake_macro JOIN c.ducklake_macro_impl USING (macro_id)"
            if has_macros
            else ""
        )
        named_row = con.execute(
            f"SELECT min(name) FROM (SELECT view_name AS name, sql FROM c.ducklake_view {macros_sql}) "
            r"""WHERE regexp_matches(sql, '[''"](file:)?(//)?(/[^/''"]+/|~/|[A-Za-z]:[\\/])')"""
        ).fetchone()
        if named_row and named_row[0]:
            return f"the SQL of {named_row[0]} names a directory of this machine"
        con.execute(
            "UPDATE c.ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
            [data_path],
        )
        con.execute("DETACH c")
        return None
    finally:
        con.close()


def _catalog_of(desc: dict[str, Any]) -> str | None:
    kept = desc.get(KEPT)
    return kept.get("path") if isinstance(kept, dict) and isinstance(kept.get("path"), str) else None


def pushed(project: Project, host: Host, commit_id: str, desc: dict[str, Any]) -> None:
    """Update remote `commits/HEAD` and local lineage after pushing a catalog."""
    rel = _catalog_rel(commit_id)
    if _catalog_of(desc) != rel:
        return

    def _update() -> bool | None:
        cur = host.store.read(HEAD)
        if cur is not None:
            if cur.bytes.decode("utf-8").strip() >= commit_id:
                return True
            ok = host.store.replace(HEAD, f"{commit_id}\n".encode("utf-8"), cur.etag)
        else:
            ok = host.store.create(HEAD, f"{commit_id}\n".encode("utf-8"))
        return True if ok else None

    versions_mod.retry_conflicts(_update)
    lineage = _read_lineage(project)
    if lineage.get("last") == rel and lineage.get("pushed") != rel:
        lineage["pushed"] = rel
        _write_lineage(project, lineage)


def pushed_manifest(host: Host, commit_id: str) -> dict[str, Any] | None:
    try:
        parse_uuid(commit_id)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc
    pair = versions_mod.stored_object(host.store, commit_id)
    if pair is None:
        return None
    desc = manifest.parse_manifest(pair[1].bytes)
    if desc.get("fdl:commit") != commit_id:
        raise FdlError(f"the manifest of commit {commit_id} is of another commit")
    attach_remote(host, desc)
    return desc


def _unpublished(
    host: Host,
    listed: list[versions_mod.Listed],
    latest_desc: dict[str, Any] | None,
) -> tuple[str, dict[str, Any]] | None:
    head_obj = host.store.read(HEAD)
    if head_obj is None:
        return None
    head = head_obj.bytes.decode("utf-8").strip()

    def _skip(why: str) -> None:
        print(f"warning: commit {head} was pushed last, but {why}", file=sys.stderr)
        return None

    head_desc = pushed_manifest(host, head)
    if head_desc is None:
        return _skip("it is missing")
    if latest_desc is None:
        return (head, head_desc)
    latest_cat = _catalog_of(latest_desc)
    if _catalog_of(head_desc) == latest_cat:
        return None

    cur_id = head
    cur_desc = head_desc
    while True:
        ver = next((v for v in listed if v.commit == cur_id), None)
        if ver is not None:
            return _skip(f"it holds the data of version {ver.number}, which is not the latest")
        kept = cur_desc.get(KEPT)
        base = kept.get(LINEAGE_BASE) if isinstance(kept, dict) else None
        if base is not None and base == latest_cat:
            return (head, head_desc)
        older = None
        if isinstance(base, str) and base.startswith("commits/") and base.endswith(".db"):
            cand = base[len("commits/") : -len(".db")]
            if cand < cur_id:
                older = cand
        if older is None:
            return _skip("it was not built on the latest version")
        older_desc = pushed_manifest(host, older)
        if older_desc is None:
            return _skip("a commit that it was built on is missing")
        cur_id, cur_desc = older, older_desc


def fetch(project: Project, host: Host, version: str, use_pushed: bool) -> str | None:
    """`fdl ducklake fetch`: download the DuckLake catalog of a version or pushed commit."""
    import duckdb

    source = project.source()
    dl_val = ducklake.working_config(project.root, project.settings())
    if dl_val is None:
        dl_val = {"catalog": ducklake.MANAGED}
    cfg = ducklake.config(dl_val)
    to = project.root / cfg.catalog
    wal = project.root / f"{cfg.catalog}.wal"
    for p in (to, wal):
        if p.exists():
            raise FdlError(f"{p} already exists: move it away first")

    current = host.store.read(SOURCE)
    listed = versions_mod.Listed.read(versions_mod.parse_list(current.bytes)) if current else []
    commit_pair = None
    if use_pushed:
        latest_desc = versions_mod.Listed.latest(listed).manifest(host).descriptor if listed else None
        commit_pair = _unpublished(host, listed, latest_desc)

    if commit_pair is not None:
        label = f"commit {commit_pair[0]}"
        desc = commit_pair[1]
    elif not listed:
        return None
    else:
        ver = versions_mod.Listed.find(listed, version)
        ver.has_data()
        desc = ver.manifest(host).descriptor
        label = str(ver.number)

    raw_id = source.get("id")
    src_id = raw_id if isinstance(raw_id, str) else None
    if dataset_id(desc) != src_id:
        raise FdlError(f"{label} has another dataset id")
    entry = desc.get(KEPT)
    if not isinstance(entry, dict):
        raise FdlError(f"{label} has no DuckLake catalog")
    rel = entry.get("path")
    if not isinstance(rel, str):
        raise FdlError("catalog without path")
    obj = host.store.read(rel)
    if obj is None:
        raise FdlError(f"missing {rel}")
    digest = f"sha256:{sha256_bytes(obj.bytes)}"
    if entry.get("hash") != digest:
        raise FdlError(f"{rel} differs from what was pushed (SHA-256 mismatch)")

    data_path = cfg.path
    if cfg.catalog == ducklake.MANAGED:
        from fdl import resume

        data_path = disk.slashed((project.root / cfg.path).resolve()) + "/"

        if commit_pair is None and ver.commit != versions_mod.Listed.latest(listed).commit:
            raise FdlError("use fdl restore for an older version to preserve column IDs")
        resume.materialize_tables(project, host, local_mod.remote(host, desc))

    # Preserve the verified baseline before rebasing the editable catalog.
    # Adopted pushes must support commit, status and diff without the host.
    from fdl.store import LocalStore

    cache = LocalStore(project.root / STATE_DIR)
    if not cache.create(rel, obj.bytes) and cache.matches(rel, digest, len(obj.bytes)) is not True:
        raise FdlError(f"{rel} differs from the local DuckLake catalog")
    if commit_pair is not None:
        _adopt(project, host, commit_pair[0])

    to.parent.mkdir(parents=True, exist_ok=True)
    with open(to, "xb") as f:
        f.write(obj.bytes)
    con = duckdb.connect(str(to))
    try:
        con.execute(
            "UPDATE ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
            [data_path],
        )
    finally:
        con.close()
    _write_lineage(project, {"last": rel, "pushed": rel})
    return label


def _adopt(project: Project, host: Host, commit_id: str) -> None:
    if not project.commit_dir(commit_id).exists():
        pair = versions_mod.stored_object(host.store, commit_id)
        if pair is None:
            raise FdlError(f"missing commit {commit_id}")
        raw_bytes = pair[1].bytes
        desc = manifest.parse_manifest(raw_bytes)
        if desc.get("fdl:commit") != commit_id:
            raise FdlError("commit mismatch")
        local_mod.freeze(
            project,
            commit_id,
            local_mod.remote(host, desc),
            local_mod.ProjectInputs(host),
            adopted=raw_bytes,
        )
    head = project.head()
    if head is None or head < commit_id:
        local_mod.advance(project, commit_id)

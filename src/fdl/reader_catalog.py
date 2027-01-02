"""Optional, immutable DuckLake projection of a frozen release."""

from __future__ import annotations

import tempfile
from pathlib import Path

import duckdb

from fdl import ducklake, fetch, manifest
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import Project
from fdl.sql import sql_ident, sql_path, sql_string


def _check_files(db: duckdb.DuckDBPyConnection, snap: manifest.Snapshot, prefix: str) -> None:
    actual = db.execute("""
        SELECT s.schema_name || '.' || t.table_name,
               ? || s.path || t.path || f.path,
               ? || s.path || t.path || d.path,
               s.path_is_relative AND t.path_is_relative AND f.path_is_relative
                 AND coalesce(d.path_is_relative, true)
        FROM outdb.ducklake_table t JOIN outdb.ducklake_schema s USING (schema_id)
        LEFT JOIN outdb.ducklake_data_file f USING (table_id)
        LEFT JOIN outdb.ducklake_delete_file d USING (table_id, data_file_id)
    """, [prefix, prefix]).fetchall()
    expected = []
    for name, files in snap.tables.items():
        for item in files:
            deletion = item.deletes.file.path if item.deletes else None
            expected.append((manifest.qualified(name), item.file.path, deletion, True))
        if not files:
            expected.append((manifest.qualified(name), None, None, None))
    if sorted(actual, key=str) != sorted(expected, key=str):
        raise FdlError("DuckLake tables or file paths differ from the frozen Iceberg scans")


def _build(src: Path, dst: Path, data_url: str, snap: manifest.Snapshot) -> None:
    # Only copy rows into the extension's own schema. Never publish the recovery
    # database, arbitrary SQL objects, removed pages or writer settings.
    with duckdb.connect() as db:
        template = dst.with_name("empty.db")
        db.execute(f"ATTACH {sql_string('ducklake:' + str(template))} AS seed (DUCKLAKE_VERSION '1.0')")
        db.execute("DETACH seed")
        db.execute(f"ATTACH {sql_path(template)} AS layout (READ_ONLY)")
        db.execute(f"ATTACH {sql_path(src)} AS frozen (READ_ONLY)")
        db.execute(f"ATTACH {sql_path(dst)} AS outdb (STORAGE_VERSION 'v1.5.0', BLOCK_SIZE 16384)")
        db.execute("COPY FROM DATABASE layout TO outdb (SCHEMA)")
        db.execute("SET enable_external_access=false")
        row = db.execute("SELECT value FROM frozen.ducklake_metadata WHERE key='data_path' AND scope IS NULL").fetchall()
        if len(row) != 1 or not row[0][0]:
            raise FdlError("missing DuckLake data path")
        prefix = ducklake.config({"catalog": "metadata.db", "path": row[0][0]}).path
        for table in ("data", "delete"):
            if db.execute(f"SELECT 1 FROM frozen.ducklake_{table}_file WHERE encryption_key IS NOT NULL LIMIT 1").fetchone():
                raise FdlError("encrypted files cannot be published as DuckLake")
        if db.execute("SELECT 1 FROM frozen.ducklake_metadata WHERE key='encrypted' AND value='true'").fetchone():
            raise FdlError("encrypted DuckLake catalog")
        versions = db.execute("SELECT value FROM frozen.ducklake_metadata WHERE key='version' AND scope IS NULL").fetchall()
        if versions not in ([("1.0",)], [("1.1",)]):
            raise FdlError("DuckLake publication requires a 1.0 or 1.1 source catalog")
        newer = versions == [("1.1",)]
        if newer and db.execute("SELECT 1 FROM frozen.ducklake_schema WHERE parent_schema_id IS NOT NULL LIMIT 1").fetchone():
            raise FdlError("nested schemas cannot be published in DuckLake 1.0; omit --ducklake")
        for (name,) in db.execute("SHOW TABLES FROM outdb").fetchall():
            if name in ("ducklake_tag", "ducklake_column_tag", "ducklake_view_column_tag",
                        "ducklake_files_scheduled_for_deletion", "ducklake_inlined_data_tables"):
                continue
            projection = "*"
            if name == "ducklake_metadata":
                db.execute("""INSERT INTO outdb.ducklake_metadata
                    SELECT key, CASE WHEN key='data_path' THEN ? WHEN key='version' THEN '1.0' ELSE value END, scope, scope_id
                    FROM frozen.ducklake_metadata WHERE scope IS NULL AND key IN ('version','encrypted','data_path')""", [data_url + prefix])
                continue
            if name == "ducklake_snapshot_changes":
                projection = "snapshot_id, '' AS changes_made"
            elif newer and name == "ducklake_schema":
                projection = "* EXCLUDE (parent_schema_id)"
            elif newer and name in ("ducklake_data_file", "ducklake_delete_file"):
                projection = "* EXCLUDE (row_group_count)"
            elif newer and name in ("ducklake_file_column_stats", "ducklake_table_column_stats"):
                # 1.0 cannot distinguish truncated bounds from real values.
                projection = """* EXCLUDE (min_is_exact, max_is_exact) REPLACE (
                    CASE WHEN min_is_exact THEN min_value END AS min_value,
                    CASE WHEN max_is_exact THEN max_value END AS max_value)"""
            ident = sql_ident(name)
            db.execute(f"INSERT INTO outdb.{ident} BY NAME SELECT {projection} FROM frozen.{ident}")
        _check_files(db, snap, prefix)
        db.execute("DETACH outdb")


def _verify_retry(expected: Path, uploaded: Path) -> None:
    # DB bytes include allocation details. Compare the complete relations on
    # trusted writer storage without executing any of the stored definitions.
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_path(expected)} AS wanted (READ_ONLY)")
        db.execute(f"ATTACH {sql_path(uploaded)} AS existing (READ_ONLY)")
        db.execute("SET enable_external_access=false")
        names = db.execute("SHOW TABLES FROM wanted").fetchall()
        existing = db.execute("SHOW TABLES FROM existing").fetchall()
        storage = db.execute("""
            SELECT DISTINCT tags['storage_version'] FROM duckdb_databases()
            WHERE database_name IN ('wanted', 'existing')
        """).fetchall()
        if len(storage) != 1 or ("ducklake_view_column_tag",) in existing:
            raise FdlError(
                "existing DuckLake catalog has an incompatible format (FDL 0.60.0 or newer storage); "
                "retry with the original CLI or publish a new commit with --ducklake"
            )
        if names != existing:
            raise FdlError("unexpected DuckLake catalog relations")
        for (name,) in names:
            table = sql_ident(name)
            if db.execute(f"""
                (FROM wanted.{table} EXCEPT ALL FROM existing.{table})
                UNION ALL
                (FROM existing.{table} EXCEPT ALL FROM wanted.{table})
                LIMIT 1
            """).fetchone() is not None:
                raise FdlError(f"published DuckLake catalog differs in {name}")


def publish(project: Project, host: Host, cid: str, snap: manifest.Snapshot, pushed: bool) -> None:
    key = manifest.catalog_dir(cid) + "metadata.db"
    staged = host.store.read(key)
    if pushed and staged is None:
        raise FdlError("already pushed without DuckLake; use --ducklake on the first push of a new commit")
    ref = manifest.catalog_file(snap.descriptor)
    if ref is None:
        raise FdlError("no saved DuckLake catalog for this commit")
    local = fetch.local(project, ref.path)
    with tempfile.TemporaryDirectory() as directory:
        src = Path(directory) / "source.db"
        if local.is_file():
            raw = local.read_bytes()
        else:
            stored = host.store.read(ref.path)
            if stored is None:
                raise FdlError("missing frozen DuckLake catalog")
            raw = stored.bytes
        if "sha256:" + sha256_bytes(raw) != ref.hash:
            raise FdlError("frozen DuckLake catalog checksum mismatch")
        src.write_bytes(raw)
        dst = src.with_name("metadata.db")
        try:
            _build(src, dst, host.url, snap)
            if pushed and staged is not None:
                uploaded = src.with_name("uploaded.db")
                uploaded.write_bytes(staged.bytes)
                _verify_retry(dst, uploaded)
                return
        except duckdb.Error as exc:
            raise FdlError(f"cannot export DuckLake reader catalog: {exc}") from exc
        data = dst.read_bytes()
        # Under the push lock only a pre-descriptor interruption can leave
        # a staged object. DuckDB file bytes vary between equivalent builds.
        written = host.store.replace(key, data, staged.etag) if staged else host.store.create(key, data)
        if not written:
            raise FdlError(f"conflicting DuckLake catalog {key}")
        saved = host.store.read(key)
        if saved is None or saved.bytes != data:
            raise FdlError(f"failed to verify DuckLake catalog {key}")

"""Prepare an editable DuckLake from a verified release without rewinding column IDs."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import shutil
from tempfile import NamedTemporaryFile, TemporaryDirectory, mkdtemp
from typing import TYPE_CHECKING

from fdl import disk, ducklake, fetch, manifest
from fdl.errors import FdlError
from fdl.host import Host
from fdl.project import Project
from fdl.sql import sql_path

if TYPE_CHECKING:
    import duckdb


def keep_column_ids(db: duckdb.DuckDBPyConnection) -> None:
    """Carry the allocator's high-water mark from m into the compact catalog c.

    DuckLake allocates from MAX(column_id), including dropped columns. Compact
    copies retain a single expired row when the highest ID is no longer live.
    Never export a dropped field's name, type, default or other private details.
    """
    db.execute("""
        INSERT INTO c.ducklake_column
            (table_id, column_id, column_order, column_name, column_type, begin_snapshot, end_snapshot)
        SELECT t.table_id, src.highest, src.highest, '_reserved', 'int32', 0, t.begin_snapshot
        FROM c.ducklake_table t
        JOIN (SELECT table_id, max(column_id) highest FROM m.ducklake_column GROUP BY table_id) src
            USING (table_id)
        JOIN (SELECT table_id, max(column_id) highest FROM c.ducklake_column GROUP BY table_id) dst
            USING (table_id)
        WHERE src.highest > dst.highest
    """)


def _materialize(project: Project, host: Host, stored: manifest.StoredFile) -> None:
    """Refuse unsafe, modified or unverifiable inputs; never overwrite a file."""
    key = stored.path
    # Resolve a linked tables/ root once, but reject links below that root.
    root = (project.root / "tables").resolve()
    path = root / key.removeprefix("tables/")
    if (
        not key.startswith("tables/") or not disk.inside(key)
        or not path.is_relative_to(root) or path.resolve() != path or path == root
    ):
        raise FdlError(f"unsafe working table path: {key}")
    if path.is_file():
        if path.stat().st_size != stored.require_bytes() or (
            stored.hash and stored.hash != f"sha256:{disk.sha256_file(path)}"
        ):
            raise FdlError(f"local file differs from the restored release: {key}")
        return
    obj = host.store.read(key)
    if obj is None:
        raise FdlError(f"missing {key}")
    if len(obj.bytes) != stored.require_bytes() or stored.hash != f"sha256:{disk.sha256_bytes(obj.bytes)}":
        raise FdlError(f"cannot verify {key} from the restored release")
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(obj.bytes)
        os.link(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def materialize_tables(project: Project, host: Host, target: manifest.Snapshot) -> None:
    """Restore all absent data and deletion files needed for offline editing."""
    for files in target.tables.values():
        for data in files:
            _materialize(project, host, data.file)
            if data.deletes is not None:
                _materialize(project, host, data.deletes.file)


def _prepare(
    project: Project, host: Host, target: manifest.Snapshot, latest: manifest.Snapshot, staged: Path
) -> None:
    import duckdb

    kept = manifest.catalog_file(target.descriptor)
    if kept is None:
        raise FdlError("cannot resume editing: the restored version has no DuckLake catalog")
    obj = host.store.read(kept.path)
    if obj is None:
        raise FdlError(f"missing {kept.path}")
    if kept.hash != f"sha256:{disk.sha256_bytes(obj.bytes)}":
        raise FdlError(f"{kept.path} differs from what was pushed (SHA-256 mismatch)")
    staged.write_bytes(obj.bytes)
    materialize_tables(project, host, target)
    # Include local commits newer than the latest release, even when a field
    # was added and later dropped without ever being published.
    limits = {
        manifest.qualified(r["name"]): r.get("fdl:lastColumnId", 0)
        for r in manifest.tables(latest.descriptor)
    }
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_path(staged)} AS c")
        db.execute(
            "UPDATE c.ducklake_metadata SET value = ? WHERE key = 'data_path' AND scope IS NULL",
            [disk.slashed((project.root / "tables").resolve()) + "/"],
        )
        if ducklake.managed(project.root):
            db.execute(f"ATTACH {sql_path(project.root / ducklake.MANAGED)} AS work (READ_ONLY)")
            for name, highest in db.execute("""
                SELECT s.schema_name || '.' || t.table_name, max(k.column_id)
                FROM work.ducklake_table t JOIN work.ducklake_schema s USING (schema_id)
                JOIN work.ducklake_column k USING (table_id) GROUP BY 1
            """).fetchall():
                limits[name] = max(limits.get(name, 0), highest)
        restored = {manifest.qualified(r["name"]): r for r in manifest.tables(target.descriptor)}
        for name, table_id, start, highest in db.execute("""
            SELECT s.schema_name || '.' || t.table_name, t.table_id, t.begin_snapshot, max(k.column_id)
            FROM c.ducklake_table t JOIN c.ducklake_schema s USING (schema_id)
            JOIN c.ducklake_column k USING (table_id)
            WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL GROUP BY 1, 2, 3
        """).fetchall():
            resource = restored.pop(name, None)
            if resource is None:
                raise FdlError(f"unexpected table {name} in the restored DuckLake catalog")
            limit = max(highest, resource.get("fdl:lastColumnId", 0), limits.get(name, 0))
            resource["fdl:lastColumnId"] = limit
            if limit > highest:
                db.execute("""
                    INSERT INTO c.ducklake_column
                        (table_id, column_id, column_order, column_name, column_type, begin_snapshot, end_snapshot)
                    VALUES (?, ?, ?, '_reserved', 'int32', 0, ?)
                """, [table_id, limit, limit, start])
        if restored:
            raise FdlError(f"missing table {min(restored)} in the restored DuckLake catalog")


def file_only(snapshot: manifest.Snapshot) -> bool:
    return not manifest.tables(snapshot.descriptor) and bool(
        snapshot.descriptor.get(manifest.DEPENDENCIES) or manifest.documents(snapshot.descriptor)
    )


@contextmanager
def restoring(
    project: Project, host: Host, target: manifest.Snapshot, latest: manifest.Snapshot
) -> Iterator[None]:
    """Install a private copy for editing and freeze a fresh catalog for publication."""
    working = project.root / ducklake.MANAGED
    if working.is_symlink() or working.with_suffix(".db.wal").exists():
        raise FdlError("cannot replace a linked or uncheckpointed DuckLake catalog")
    working.parent.mkdir(parents=True, exist_ok=True)
    if manifest.KEPT not in target.descriptor and file_only(target):
        # A file-only release may predate the first table. Retain the entire
        # managed database, including history omitted from compact snapshots.
        with ducklake.pinned(project):
            check_clean(project)
        backup = Path(mkdtemp(prefix=f"restore-{project.head()}-", dir=working.parent)) / working.name
        os.replace(working, backup)
        try:
            yield
        except BaseException:
            os.replace(backup, working)
            backup.parent.rmdir()
            raise
        return
    lineage = working.parent / "lineage.json"
    with TemporaryDirectory(dir=working.parent) as directory:
        staged = Path(directory) / "target.db"
        backup = Path(directory) / "original.db"
        saved_lineage = Path(directory) / "lineage.json"
        with ducklake.pinned(project):
            if working.exists():
                check_clean(project)
                shutil.copyfile(working, backup)
            _prepare(project, host, target, latest, staged)
            if lineage.exists():
                shutil.copyfile(lineage, saved_lineage)
        os.replace(staged, working)
        try:
            kept = fetch.keep(project)
            if kept is None:
                raise FdlError("cannot save the restored DuckLake catalog")
            target.descriptor[manifest.KEPT] = kept
            yield
        except BaseException:
            if backup.exists():
                os.replace(backup, working)
            else:
                working.unlink()
            if saved_lineage.exists():
                os.replace(saved_lineage, lineage)
            else:
                lineage.unlink(missing_ok=True)
            raise


def check_clean(project: Project) -> None:
    """A restore replaces the working DB, never silently discard local changes."""
    import duckdb

    head = project.head()
    if head is None:
        raise FdlError("commit your working tables before restore")
    previous = project.commit_manifest(head)
    kept = manifest.catalog_file(previous.descriptor)
    if kept is None or not (frozen := fetch.local(project, kept.path)).is_file():
        raise FdlError("cannot verify the working catalog against HEAD before restore")
    if kept.hash != f"sha256:{disk.sha256_file(frozen)}":
        raise FdlError("cannot verify the frozen DuckLake catalog against HEAD")
    with duckdb.connect() as db:
        db.execute(f"ATTACH {sql_path(project.root / ducklake.MANAGED)} AS work (READ_ONLY)")
        db.execute(f"ATTACH {sql_path(frozen)} AS frozen (READ_ONLY)")
        if db.execute("""
            WITH current_snapshot AS (
                SELECT * FROM work.ducklake_snapshot ORDER BY snapshot_id DESC LIMIT 1
            )
            SELECT EXISTS (
                SELECT * FROM current_snapshot EXCEPT SELECT * FROM frozen.ducklake_snapshot
            ) OR EXISTS (
                SELECT table_uuid FROM work.ducklake_table WHERE end_snapshot IS NULL
                EXCEPT SELECT table_uuid FROM frozen.ducklake_table
            )
        """).fetchone()[0]:
            raise FdlError("uncommitted DuckLake changes: commit before restore")

"""Prepare a SQLite DuckLake workspace and freeze it for an FDL commit."""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from contextlib import closing
from pathlib import Path
import re
import sqlite3
from tempfile import TemporaryDirectory

import duckdb

from fdl.disk import inside, sha256_file
from fdl.errors import FdlError
from fdl.sql import sql_ident, sql_path, sql_string

__all__ = ["start", "same_contents", "freeze"]


def _attach(path: Path, data: str, *, sqlite: bool, version: str, read_only: bool = False) -> str:
    backend = "sqlite" if sqlite else "duckdb"
    options = ", READ_ONLY" if read_only else ""
    return (
        f"ATTACH {sql_string('ducklake:' + path.as_posix())} AS lake "
        f"(META_TYPE '{backend}', DATA_PATH {sql_string(data)}, OVERRIDE_DATA_PATH true, "
        f"DATA_INLINING_ROW_LIMIT 0, DUCKLAKE_VERSION {sql_string(version)}{options})"
    )


def _copy(db: duckdb.DuckDBPyConnection, src: Path | None, dst: Path, data: str, *, working: bool) -> None:
    db.execute("LOAD ducklake; LOAD sqlite")
    version = "1.0"
    if src is not None:
        if not src.is_file():
            raise FdlError(f"missing catalog: {src}")
        db.execute(f"ATTACH {sql_path(src)} AS src (READ_ONLY{'' if working else ', TYPE sqlite'})")
        version = db.execute("SELECT value FROM src.ducklake_metadata WHERE key='version'").fetchone()[0]
    if not working:
        db.execute(f"ATTACH {sql_path(dst)} AS blank (BLOCK_SIZE 16384); DETACH blank")
    db.execute(_attach(dst, data, sqlite=working, version=version))
    db.execute("DETACH lake")
    db.execute(f"ATTACH {sql_path(dst)} AS dst" + (" (TYPE sqlite)" if working else ""))
    if src is None:
        return
    tables = db.execute(
        "SELECT table_name, table_type FROM information_schema.tables "
        "WHERE table_catalog='src' AND table_schema='main'"
    ).fetchall()
    provisioned = {row[0] for row in db.execute("SHOW TABLES FROM dst").fetchall()}
    for name, kind in tables:
        if kind != "BASE TABLE" or not re.fullmatch(r"ducklake_[a-z0-9_]+", name):
            raise FdlError(f"unexpected catalog object: {name}")
        ident = sql_ident(name)
        if name in provisioned:
            db.execute(f"DELETE FROM dst.{ident}")
            db.execute(f"INSERT INTO dst.{ident} BY NAME SELECT * FROM src.{ident}")
        else:
            db.execute(f"CREATE TABLE dst.{ident} AS SELECT * FROM src.{ident}")
    db.execute("UPDATE dst.ducklake_metadata SET value=? WHERE key='data_path' AND scope IS NULL", [data])


def _reuse_files(
    db: duckdb.DuckDBPyConnection,
    data: Path,
    previous: Mapping[str, Mapping[str, tuple[int, str]]],
) -> None:
    """Rebind byte-identical local files in the disposable frozen catalog only."""
    rows = db.execute(
        """
        SELECT f.data_file_id, s.schema_name, t.table_name, s.path || t.path,
               f.path, f.path_is_relative, f.file_size_bytes
        FROM dst.ducklake_data_file f
        JOIN dst.ducklake_table t USING(table_id)
        JOIN dst.ducklake_schema s USING(schema_id)
        WHERE f.end_snapshot IS NULL AND t.end_snapshot IS NULL AND s.end_snapshot IS NULL
          AND NOT EXISTS (SELECT 1 FROM dst.ducklake_delete_file x
                          WHERE x.table_id=t.table_id AND x.end_snapshot IS NULL)
        ORDER BY f.data_file_id
        """
    ).fetchall()
    # Reserve even files that survived an append. Equal files may represent
    # duplicate rows, so each old path can replace at most one new path.
    used = {prefix + path for _, _, _, prefix, path, _, _ in rows}
    candidates: dict[tuple[str, str, int], dict[str, list[str]]] = {}
    for name, files in previous.items():
        for key, (size, digest) in files.items():
            if key in used or not inside(key) or not key.endswith(".parquet") or str(Path(key).as_posix()) != key:
                continue
            prefix, _, suffix = key.rpartition("/")
            bucket = candidates.setdefault((name, prefix + "/", size), {})
            bucket.setdefault(digest, []).append(suffix)
    data = data.resolve()
    changes = []
    for fid, schema, table, prefix, path, local, size in rows:
        bucket = candidates.get((f"{schema}.{table}", prefix, size))
        if not local or not bucket or not inside(path) or not inside(prefix + path):
            continue
        source = data / (prefix + path)
        if not source.resolve().is_relative_to(data) or not source.is_file() or source.stat().st_size != size:
            continue
        matches = bucket.get("sha256:" + sha256_file(source))
        while matches:
            suffix = matches.pop()
            if prefix + suffix not in used and not (data / (prefix + suffix)).exists():
                changes.append((suffix, fid))
                used.add(prefix + suffix)
                break
    if changes:
        db.executemany("UPDATE dst.ducklake_data_file SET path=? WHERE data_file_id=?", changes)


def _paths(db: duckdb.DuckDBPyConnection, published: str, *, working: bool) -> dict[str, list[str]]:
    """Bind old files to the host only while building. Never publish absolute paths."""
    if not published.endswith("/"):
        raise FdlError("published data root must end in /")
    result = {}
    for schema, table in db.execute(
        "SELECT s.schema_name,t.table_name FROM dst.ducklake_table t "
        "JOIN dst.ducklake_schema s USING(schema_id) WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL"
    ).fetchall():
        result[f"{schema}.{table}"] = []
    for kind in ("data", "delete"):
        relation = f"dst.ducklake_{kind}_file"
        key = f"{kind}_file_id"
        rows = db.execute(
            f"SELECT f.{key},f.path,f.path_is_relative,s.schema_name,t.table_name,s.path || t.path,"
            "s.path_is_relative AND t.path_is_relative FROM " + relation + " f "
            "JOIN dst.ducklake_table t USING(table_id) JOIN dst.ducklake_schema s USING(schema_id) "
            "WHERE f.end_snapshot IS NULL AND t.end_snapshot IS NULL AND s.end_snapshot IS NULL"
        ).fetchall()
        updates = []
        for fid, path, relative, schema, table, prefix, local in rows:
            root = published + prefix
            if not local or (not relative and (working or not path.startswith(root))):
                raise FdlError(f"file outside the dataset in {schema}.{table}")
            suffix = path if relative else path[len(root):]
            if not suffix or not inside(prefix + suffix) or not inside(suffix):
                raise FdlError(f"unsafe path in {schema}.{table}")
            if working or not relative:
                updates.append((root + suffix if working else suffix, not working, fid))
            result[f"{schema}.{table}"].append(prefix + suffix)
        if updates:
            db.executemany(f"UPDATE {relation} SET path=?, path_is_relative=? WHERE {key}=?", updates)
    return result


def start(working: Path, *, data: Path, published: str, source: Path | None = None) -> None:
    """Create a new SQLite workspace, optionally from a fetched DuckDB catalog.

    Existing files resolve under published. New files are written under data.
    The caller must close all writers before converting a catalog.
    """
    if working.exists() or any(Path(str(working) + ext).exists() for ext in ("-wal", "-shm", "-journal")):
        raise FileExistsError(working)
    data.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=working.parent) as temp:
        target = Path(temp) / "work.sqlite"
        with duckdb.connect() as db:
            _copy(db, source, target, data.resolve().as_posix() + "/", working=True)
            _paths(db, published, working=True)
        target.replace(working)


def freeze(
    working: Path,
    target: Path,
    *,
    published: str,
    data: Path | None = None,
    previous_files: Mapping[str, Mapping[str, tuple[int, str]]] | None = None,
) -> dict[str, list[str]]:
    """Write the DuckDB commit input and list live data and delete paths per table.

    To reuse identical Parquet files, supply the local data directory and a
    trusted parent inventory keyed by qualified table and path relative to
    published. Each value is (bytes, "sha256:<hex>").
    """
    if Path(str(target) + ".wal").exists():
        raise FdlError("close and checkpoint the output database before freezing")
    if target.resolve() == working.resolve():
        raise FdlError("use a separate output catalog")
    with TemporaryDirectory(dir=target.parent) as temp:
        dest = Path(temp) / "metadata.db"
        with duckdb.connect() as db:
            _copy(db, working, dest, "tables/", working=False)
            db.execute("USE dst")
            db.execute(
                "UPDATE ducklake_delete_file AS x SET end_snapshot = greatest(d.end_snapshot,x.begin_snapshot) "
                "FROM ducklake_data_file d WHERE d.data_file_id=x.data_file_id "
                "AND x.end_snapshot IS NULL AND d.end_snapshot IS NOT NULL"
            )
            paths = _paths(db, published, working=False)
            if previous_files:
                if data is None:
                    raise FdlError("reusing files requires the local data directory")
                _reuse_files(db, data, previous_files)
                paths = _paths(db, published, working=False)
            _fill_missing_stats(db)
        dest.replace(target)
    return paths


def _fill_missing_stats(db: duckdb.DuckDBPyConnection) -> None:
    # Deleting a whole file can remove the table statistics needed to reopen it.
    db.execute(
        """
        INSERT INTO ducklake_table_column_stats
            (table_id, column_id, contains_null, contains_nan, min_value, max_value, extra_stats)
        WITH bare AS (
            SELECT t.table_id FROM ducklake_table t
            WHERE t.end_snapshot IS NULL
              AND EXISTS (SELECT 1 FROM ducklake_table_stats s WHERE s.table_id = t.table_id)
              AND NOT EXISTS (SELECT 1 FROM ducklake_table_column_stats c WHERE c.table_id = t.table_id)
        ),
        live_files AS (
            SELECT d.data_file_id, d.table_id FROM ducklake_data_file d
            WHERE d.end_snapshot IS NULL AND d.table_id IN (SELECT table_id FROM bare)
        )
        SELECT f.table_id, f.column_id,
               bool_or(coalesce(f.null_count, 1) > 0), bool_or(CAST(f.contains_nan AS BOOLEAN)),
               NULL, NULL, NULL
        FROM ducklake_file_column_stats f
        JOIN live_files d ON d.data_file_id = f.data_file_id AND d.table_id = f.table_id
        GROUP BY f.table_id, f.column_id
        UNION ALL
        SELECT c.table_id, c.column_id, false, NULL, NULL, NULL, NULL
        FROM ducklake_column c
        JOIN bare b ON b.table_id = c.table_id
        WHERE c.end_snapshot IS NULL
          AND NOT EXISTS (SELECT 1 FROM live_files d WHERE d.table_id = c.table_id)
          AND NOT EXISTS (
              SELECT 1 FROM ducklake_column k
              WHERE k.table_id = c.table_id AND k.parent_column = c.column_id AND k.end_snapshot IS NULL
          )
        """
    )


def same_contents(working: Path, since: int, *, data: Path, setup: Iterable[str] = ()) -> bool:
    """Compare schemas and row multisets, using file IDs to skip untouched tables."""
    with closing(sqlite3.connect(working.resolve().as_uri() + "?mode=ro", uri=True)) as source:
        last = source.execute("SELECT max(snapshot_id) FROM ducklake_snapshot").fetchone()[0]
        version = source.execute("SELECT value FROM ducklake_metadata WHERE key='version'").fetchone()[0]
        if not source.execute("SELECT 1 FROM ducklake_snapshot WHERE snapshot_id=?", (since,)).fetchone():
            raise FdlError(f"unknown snapshot {since}")
    if last == since:
        return True
    with duckdb.connect() as con:
        for stmt in setup:
            con.execute(stmt)
        con.execute("LOAD ducklake; LOAD sqlite")
        con.execute(_attach(working, data.resolve().as_posix() + "/", sqlite=True, version=version, read_only=True))
        meta = "__ducklake_metadata_lake.main"

        def live(alias: str) -> str:
            return f"{alias}.begin_snapshot <= $s AND ({alias}.end_snapshot IS NULL OR {alias}.end_snapshot > $s)"

        def tables(snapshot: int) -> dict[tuple[str, str], int]:
            rows = con.execute(
                f"""
                SELECT s.schema_name, t.table_name, t.table_id
                FROM {meta}.ducklake_table t JOIN {meta}.ducklake_schema s USING (schema_id)
                WHERE {live('t')} AND {live('s')}
                ORDER BY s.schema_name, t.table_name
                """,
                {"s": snapshot},
            ).fetchall()
            return {(schema, name): table_id for schema, name, table_id in rows}

        def views(snapshot: int) -> set[tuple]:
            return set(
                con.execute(
                    f"""
                    SELECT s.schema_name, v.view_name, v.dialect, v.sql
                    FROM {meta}.ducklake_view v JOIN {meta}.ducklake_schema s USING (schema_id)
                    WHERE {live('v')} AND {live('s')}
                    """,
                    {"s": snapshot},
                ).fetchall()
            )

        def files(table_id: int, snapshot: int) -> set[tuple]:
            return set(
                con.execute(
                    f"""
                    SELECT d.data_file_id, x.delete_file_id
                    FROM {meta}.ducklake_data_file d
                    LEFT JOIN {meta}.ducklake_delete_file x
                      ON x.data_file_id = d.data_file_id AND {live('x')}
                    WHERE d.table_id = $t AND {live('d')}
                    """,
                    {"s": snapshot, "t": table_id},
                ).fetchall()
            )

        def shape(name: str, snapshot: int) -> list[tuple]:
            return con.execute(
                f"SELECT column_name, column_type FROM "
                f"(DESCRIBE SELECT * FROM {name} AT (VERSION => {int(snapshot)}))"
            ).fetchall()

        def rows(name: str, snapshot: int) -> str:
            return f"SELECT * FROM {name} AT (VERSION => {int(snapshot)})"

        def same_count(name: str) -> bool:
            counts = con.execute(
                f"SELECT (SELECT count(*) FROM ({rows(name, since)})), "
                f"(SELECT count(*) FROM ({rows(name, last)}))"
            ).fetchone()
            return counts[0] == counts[1]

        def same_rows(name: str) -> bool:
            # Compared as values, not hashes: DuckDB's hash() gives a NULL
            # list, struct or map the hash of an empty one, so a sum of row
            # hashes misses rows that trade the two. With the counts equal,
            # nothing left by EXCEPT ALL means the same multiset.
            return bool(
                con.execute(
                    f"SELECT NOT EXISTS ({rows(name, since)} EXCEPT ALL {rows(name, last)})"
                ).fetchone()[0]
            )

        before, after = tables(since), tables(last)
        if before.keys() != after.keys() or views(since) != views(last):
            return False
        changed = []
        for (schema, table), table_id in after.items():
            name = f"lake.{sql_ident(schema)}.{sql_ident(table)}"
            if shape(name, since) != shape(name, last):
                return False
            if before[(schema, table)] == table_id and files(table_id, since) == files(
                table_id, last
            ):
                continue
            changed.append(name)
        # Counts come from the catalog's metadata, rows from the data files:
        # every table is counted before any is read, so one table with
        # another count settles it without reading the others' rows.
        if not all(same_count(name) for name in changed):
            return False
        return all(same_rows(name) for name in changed)

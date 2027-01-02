"""Import immutable files and maintain their names in the working DuckLake."""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import tempfile
from typing import TYPE_CHECKING, Iterator

from fdl import add, disk, documents, ducklake
from fdl.errors import FdlError
from fdl.file_resources import source_path
from fdl.sql import sql_ident

if TYPE_CHECKING:
    import duckdb
    from fdl.project import Project

TABLE = "fdl.resources"
_COLUMNS = {"name": "VARCHAR", "path": "VARCHAR", "mediatype": "VARCHAR", "bytes": "BIGINT", "hash": "VARCHAR"}


def _no_links(path: Path) -> None:
    if path.is_symlink() or (hasattr(path, "is_junction") and path.is_junction()):
        raise FdlError(f"symbolic link in resource path: {path}")


def _files(db: duckdb.DuckDBPyConnection, root: Path, alias: str | None,
           table: str | None, column: str | None) -> Iterator[tuple[str, Path]]:
    _no_links(root)
    if root.name.startswith(".") and root.name != "..":
        raise FdlError(f"unsafe resource path: {root}")
    if alias is not None:
        source_path(alias)
    if root.is_file():
        if table is not None:
            raise FdlError("--from requires a directory")
        source_path(root.name)
        yield (alias or root.name), root
        return
    if not root.is_dir():
        raise FdlError(f"missing input directory: {root}")
    prefix = alias + "/" if alias else ""
    if table is not None:
        target = add._table_name(table)
        if not column or add._existing(db, target).get(column) != "VARCHAR":
            raise FdlError("--column must name a VARCHAR column in a working table")
        col = sql_ident(column)
        rows = db.execute(
            f"SELECT DISTINCT {col} FROM {add._target(target)} WHERE {col} IS NOT NULL ORDER BY 1"
        ).fetchall()
        for (value,) in rows:
            file = root
            for part in source_path(value).parts:
                file /= part
                _no_links(file)
            yield prefix + value, file
    else:
        def walk(folder: Path) -> Iterator[tuple[str, Path]]:
            for child in sorted(folder.iterdir()):
                _no_links(child)
                rel = child.relative_to(root).as_posix()
                source_path(rel)
                if child.is_dir():
                    yield from walk(child)
                else:
                    yield prefix + rel, child
        yield from walk(root)


def _cache(project: Project, file: Path) -> tuple[str, str, int, str]:
    if not file.is_file():
        raise FdlError(f"missing or non-regular resource file: {file}")
    directory = documents.local(project, "assets")
    digest = hashlib.sha256()
    with tempfile.NamedTemporaryFile(dir=directory, delete=False) as tmp:
        temp = Path(tmp.name)
    try:
        with file.open("rb") as src, temp.open("wb") as output:
            while chunk := src.read(1024 * 1024):
                digest.update(chunk)
                output.write(chunk)
            size = output.tell()
        key = digest.hexdigest()
        dest = directory / key
        _no_links(dest)
        if dest.exists():
            if not dest.is_file() or disk.sha256_file(dest) != key:
                raise FdlError(f"corrupt resource cache: {dest}")
        else:
            os.replace(temp, dest)
        return "assets/" + key, documents.mediatype(file) or "application/octet-stream", size, "sha256:" + key
    finally:
        temp.unlink(missing_ok=True)


def _check_table(db: duckdb.DuckDBPyConnection) -> bool:
    current = add._existing(db, TABLE)
    if current and list(current.items()) != list(_COLUMNS.items()):
        raise FdlError(f"unexpected schema for {TABLE}")
    return bool(current)


def import_files(project: Project, root: Path, alias: str | None, table: str | None,
                 column: str | None, *, replace: bool) -> int:
    import duckdb

    if (table is None) != (column is None):
        raise FdlError("use --from and --column together")
    for parent in root.parents:
        if parent == project.root:
            break
        if parent.name.startswith(".") and parent.name != "..":
            raise FdlError(f"unsafe resource path: {root}")
        _no_links(parent)
        if parent.resolve() == project.root.resolve():
            break
    cache = documents.local(project, "assets")
    _no_links(cache.parent)
    _no_links(cache)
    try:
        cache.mkdir(parents=True, exist_ok=True)
        with duckdb.connect() as db:
            add._attach(db, ducklake.writable_catalog(project))
            db.begin()
            if not _check_table(db):
                db.execute("CREATE SCHEMA IF NOT EXISTS lake.fdl")
                db.execute("CREATE TABLE lake.fdl.resources(name VARCHAR, path VARCHAR, mediatype VARCHAR, bytes BIGINT, hash VARCHAR)")
            db.execute("CREATE TEMP TABLE incoming AS FROM lake.fdl.resources LIMIT 0")
            batch = []
            count = 0
            for name, path in _files(db, root, alias, table, column):
                batch.append((name, *_cache(project, path)))
                count += 1
                if len(batch) >= 2048:
                    _stage(db, batch)
                    batch.clear()
            if batch:
                _stage(db, batch)
            if not count:
                raise FdlError("no files selected")
            collision = db.execute(
                "SELECT min(name) FROM (SELECT name FROM incoming UNION SELECT name FROM lake.fdl.resources) "
                "GROUP BY lower(nfc_normalize(name)) HAVING count(*) > 1 LIMIT 1"
            ).fetchone()
            if collision:
                raise FdlError(f"ambiguous resource name: {collision[0]}")
            db.execute("CREATE TEMP TABLE changed AS FROM incoming EXCEPT FROM lake.fdl.resources")
            existing = db.execute("SELECT name FROM changed JOIN lake.fdl.resources USING(name) LIMIT 1").fetchone()
            if existing:
                if not replace:
                    raise FdlError(f"resource {existing[0]} already exists; use --replace to overwrite it")
                db.execute("DELETE FROM lake.fdl.resources WHERE name IN (SELECT name FROM changed)")
            db.execute("INSERT INTO lake.fdl.resources BY NAME FROM changed ORDER BY name")
            db.commit()
            return count
    except (OSError, duckdb.Error) as exc:
        raise FdlError(str(exc)) from exc


def _stage(db: duckdb.DuckDBPyConnection, batch: list) -> None:
    db.execute("INSERT INTO incoming SELECT unnest(?),unnest(?),unnest(?),unnest(?),unnest(?)", list(zip(*batch)))


def remove(project: Project, name: str) -> None:
    import duckdb

    source_path(name)
    try:
        with duckdb.connect() as db:
            add._attach(db, ducklake.writable_catalog(project))
            db.begin()
            if not _check_table(db) or not db.execute(
                "SELECT 1 FROM lake.fdl.resources WHERE name=?", [name]
            ).fetchone():
                raise FdlError(f"unknown resource: {name}")
            db.execute("DELETE FROM lake.fdl.resources WHERE name=?", [name])
            db.commit()
    except duckdb.Error as exc:
        raise FdlError(str(exc)) from exc

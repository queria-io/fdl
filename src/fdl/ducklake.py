"""Read the current state of a DuckLake catalog as resources of a commit.

The catalog is read as a plain DuckDB database through the tables that the
DuckLake specification defines, so no DuckLake extension is involved.
Data files are referenced where DuckLake wrote them; nothing is copied.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fdl import bounds
from fdl.disk import inside, read_object
from fdl.errors import FdlError
from fdl.manifest import DataFile, Tables
from fdl.project import SOURCE, STATE_DIR, Project
from fdl.sql import sql_ident, sql_path

if TYPE_CHECKING:
    import duckdb


BOUNDED: frozenset[str] = frozenset(
    {
        "boolean",
        "int8",
        "int16",
        "int32",
        "uint8",
        "uint16",
        "int64",
        "uint32",
        "float32",
        "float64",
        "varchar",
        "date",
        "time",
        "timestamp",
        "timestamp_us",
        "timestamp_ms",
        "timestamp_s",
        "timestamp_ns",
        "timestamptz",
    }
)

# Columns of catalog `m` whose file statistics may be wrong (decimals > 18 digits).
# DuckDB 1.5.0 to 1.5.4 wrote wrong ones; Parquet footer statistics are authoritative.
MISJUDGED: str = (
    r"SELECT table_id, column_id FROM m.ducklake_column "
    r"WHERE TRY_CAST(regexp_extract(column_type, '^decimal\((\d+),', 1) AS INTEGER) > 18"
)

_NESTED: frozenset[str] = frozenset({"list", "struct", "map"})


@dataclass(frozen=True)
class Config:
    """`ducklake` in local project settings."""

    catalog: str
    path: str


def config(value: Any) -> Config:
    """Parse and validate an `ducklake` configuration object."""
    if not isinstance(value, dict) or not isinstance(value.get("catalog"), str):
        raise FdlError('"ducklake" needs a "catalog"')
    catalog_path = value["catalog"]
    raw_path = value.get("path")
    path = raw_path if isinstance(raw_path, str) else "tables/"
    if not path.endswith("/"):
        path += "/"
    if not inside(path):
        raise FdlError('"ducklake".path must be relative to the host root')
    return Config(catalog=catalog_path, path=path)


@dataclass(frozen=True)
class Catalog:
    """Resolved local paths for a DuckLake catalog and its data directory."""

    path: Path
    data: Path


MANAGED = f"{STATE_DIR}/metadata.db"


def managed(root: Path) -> bool:
    return (root / MANAGED).is_file()


def working_config(root: Path, source: dict[str, Any]) -> Any:
    """Never silently ignore a managed catalog in favor of another input."""
    explicit = source.get("ducklake")
    if not managed(root):
        return explicit
    if explicit is not None and config(explicit) != Config(MANAGED, "tables/"):
        raise FdlError("both a managed DuckLake and an external catalog are configured")
    return {"catalog": MANAGED}


def catalog(project: Project) -> Catalog | None:
    """Resolve the working catalog without persisting paths in the package."""
    source = project.settings()
    value = working_config(project.root, source)
    if value is None:
        return None
    cfg = config(value)
    return Catalog(
        path=project.root / cfg.catalog,
        data=project.root / cfg.path,
    )


def writable_catalog(project: Project) -> Catalog:
    """Resolve the same writable paths for imports and external builds."""
    project.source()  # Reject legacy inputs before changing the working catalog.
    target = catalog(project) or Catalog(
        project.root / MANAGED, project.root / "tables"
    )
    root = project.root.resolve()
    # The standard tables/ directory can be a mount or link to a data disk.
    if not target.path.resolve().is_relative_to(root):
        raise FdlError(f"cannot edit DuckLake outside the project: {target.path}")
    if target.data != project.root / "tables" and not target.data.resolve().is_relative_to(root):
        raise FdlError(f"cannot edit DuckLake outside the project: {target.data}")
    return target


@contextmanager
def pinned(project: Project) -> Iterator[None]:
    """Keep a shared file lock across inspection and saving the editable copy."""
    if not managed(project.root):
        yield
        return
    import duckdb

    path = project.root / MANAGED
    if path.is_symlink():
        raise FdlError("the managed DuckLake catalog cannot be a symlink")
    with duckdb.connect(str(path), read_only=True):
        yield


def _check_identity(db: duckdb.DuckDBPyConnection, root: Path) -> None:
    """Reject a fresh allocator under an existing Iceberg table name."""
    from fdl import fetch, manifest

    project = Project(root)
    head = project.head()
    if head is None:
        return
    descriptor = project.commit_dir(head) / SOURCE
    if not descriptor.is_file():
        return
    data = read_object(descriptor)
    fetch.attach_local(descriptor.parent, data)
    entry = manifest.catalog_file(data)
    if entry is None:
        return
    prior = fetch.local(project, entry.path)
    if not prior.is_file():
        return
    db.execute(f"ATTACH {sql_path(prior)} AS prior (READ_ONLY)")
    row = db.execute("""
        WITH old AS (
            SELECT schema_name, table_name, table_uuid
            FROM prior.ducklake_table t JOIN prior.ducklake_schema s USING (schema_id)
            WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL
        )
        SELECT s.schema_name, t.table_name
        FROM m.ducklake_table t JOIN m.ducklake_schema s USING (schema_id)
        JOIN old ON old.schema_name = s.schema_name AND old.table_name = t.table_name
        WHERE t.end_snapshot IS NULL AND s.end_snapshot IS NULL
          AND t.table_uuid <> old.table_uuid LIMIT 1
    """).fetchone()
    if row:
        raise FdlError(
            f"{row[0]}.{row[1]} was recreated with a different DuckLake identity; "
            "preserve column IDs with ALTER TABLE or use a new table name"
        )


def merge(
    root: Path,
    value: Any,
    manifest: dict[str, Any],
    scans: Tables,
) -> None:
    """Replace the resources of `manifest` with the tables of the DuckLake catalog.

    Properties that the source gives for a table of the same name are kept.
    """
    import duckdb

    cfg = config(value)
    catalog_file = root / cfg.catalog
    if not catalog_file.is_file():
        raise FdlError(f"DuckLake catalog {catalog_file} not found")

    db = duckdb.connect()
    try:
        db.execute(f"ATTACH {sql_path(catalog_file)} AS m (READ_ONLY)")
        if cfg.catalog == MANAGED:
            _check_identity(db, root)
        snap_row = db.execute("SELECT max(snapshot_id) FROM m.ducklake_snapshot").fetchone()
        if snap_row is None or snap_row[0] is None:
            raise FdlError("the catalog has no snapshots")
        snapshot = int(snap_row[0])

        dp_row = db.execute(
            "SELECT value FROM m.ducklake_metadata WHERE key = 'data_path' AND scope IS NULL"
        ).fetchone()
        if dp_row is None or not isinstance(dp_row[0], str):
            raise FdlError("the catalog has no data_path")
        data_path: str = dp_row[0]

        def live(alias: str) -> str:
            return (
                f"{alias}.begin_snapshot <= {snapshot} "
                f"AND ({alias}.end_snapshot IS NULL OR {alias}.end_snapshot > {snapshot})"
            )

        raw_resources = manifest.get("resources")
        source: list[dict[str, Any]] = (
            [dict(r) for r in raw_resources if isinstance(r, dict)]
            if isinstance(raw_resources, list)
            else []
        )

        tables_rows = db.execute(
            f"""SELECT t.table_id, s.schema_name, t.table_name, s.path, s.path_is_relative,
                       t.path, t.path_is_relative
                FROM m.ducklake_table t JOIN m.ducklake_schema s USING (schema_id)
                WHERE {live('t')} AND {live('s')} AND s.schema_name <> '_tabledoc'
                ORDER BY s.schema_name, t.table_name"""
        ).fetchall()

        shadowed_row = db.execute(
            f"""SELECT min(schema_name || '.' || view_name)
                FROM m.ducklake_view v JOIN m.ducklake_table t USING (schema_id)
                    JOIN m.ducklake_schema s USING (schema_id)
                WHERE lower(view_name) = lower(table_name)
                  AND {live('v')} AND {live('t')} AND {live('s')}"""
        ).fetchone()
        if shadowed_row is not None and shadowed_row[0] is not None:
            raise FdlError(
                f"the catalog has a table and a view with the name {shadowed_row[0]}"
            )

        # Keep issued IDs even when the highest column was dropped. Include
        # children of structs, lists and maps, and scan history only once.
        history = db.execute("""
            SELECT table_id, max(column_id), count(initial_default)
            FROM m.ducklake_column GROUP BY table_id
        """).fetchall()
        issued = {tid: ceiling for tid, ceiling, _ in history}
        has_defaults = any(count for _, _, count in history)
        resources: list[dict[str, Any]] = []
        table_ids = [row[0] for row in tables_rows]
        catalog_rows = _catalog_rows(db, table_ids, live, snapshot, has_defaults)
        for (
            (
                table_id, schema_name, table_name, schema_path, schema_rel, table_path, table_rel,
            ),
            rows,
        ) in zip(tables_rows, catalog_rows, strict=True):
            name = f"{schema_name}.{table_name}"
            if _inlined(db, table_id, rows.inline):
                raise FdlError(
                    f"table {name} has rows or deletions inlined in the catalog: "
                    "flush them with ducklake_flush_inlined_data and write with DATA_INLINING_ROW_LIMIT 0"
                )
            filled_col = rows.filled
            if filled_col is not None:
                raise FdlError(
                    f'column "{filled_col}" of table {name} was added with a default value, '
                    "which readers do not see in files without the column: "
                    "create the table again with the column"
                )

            schema_dir = f"{data_path}{schema_path}" if schema_rel else schema_path
            table_dir = f"{schema_dir}{table_path}" if table_rel else table_path

            def host_path(path: str, relative: bool) -> str:
                full = f"{table_dir}{path}" if relative else path
                if not full.startswith(data_path):
                    raise FdlError(
                        f"{full} is outside the DuckLake data path {data_path}"
                    )
                rest = full[len(data_path) :]
                return f"{cfg.path}{rest}"

            col_rows = rows.columns
            last_id = issued.get(table_id, 0)
            fields: list[dict[str, Any]] = []
            for col_id, column, kind, parent in col_rows:
                if parent is not None:
                    continue
                try:
                    if kind in _NESTED:
                        package_type = "array" if kind == "list" else "object"
                        fld = _nested(col_rows, col_id, kind)
                        fld["type"] = package_type
                    else:
                        package_type, iceberg_type = _types(kind)
                        fld = {"type": package_type, "fdl:type": iceberg_type}
                except FdlError as exc:
                    raise FdlError(f"column {column!r} of table {name}: {exc}") from exc
                fld["name"] = column
                fld["fdl:id"] = col_id
                fields.append(fld)

            delete_files: dict[int, dict[str, Any]] = {}
            for file_id, path, relative, del_rows, del_bytes in rows.deletes:
                delete_files[file_id] = {
                    "path": host_path(path, relative),
                    "bytes": int(del_bytes),
                    "rows": int(del_rows),
                }

            bounded: dict[int, str] = {
                r[0]: r[2]
                for r in col_rows
                if r[3] is None and (r[2] in BOUNDED or r[2].startswith("decimal("))
            }
            counted: set[int] = {
                r[0] for r in col_rows if r[3] is None and r[2] not in _NESTED
            }
            wide_ids: set[int] = set()
            for (col_id,) in rows.misjudged:
                removed_kind = bounded.pop(col_id, None)
                if removed_kind is not None and removed_kind.startswith("decimal("):
                    wide_ids.add(col_id)

            wide_fields = [f for f in fields if f.get("fdl:id") in wide_ids]

            statistics: dict[int, tuple[dict[str, str], dict[str, str], dict[str, int]]] = {}
            for file_id, column_id, min_val, max_val, no_nan, complete, nulls_val in rows.stats:
                lower_map, upper_map, null_map = statistics.setdefault(
                    file_id, ({}, {}, {})
                )
                key = str(column_id)
                col_type = bounded.get(column_id)
                if col_type is not None and no_nan:
                    lo = (
                        bounds.normalize(col_type, min_val, False)
                        if min_val is not None
                        else None
                    )
                    hi = (
                        bounds.normalize(col_type, max_val, True)
                        if max_val is not None
                        else None
                    )
                    if lo is not None and hi is not None:
                        lower_map[key] = lo
                        upper_map[key] = hi
                if column_id in counted and complete is True and nulls_val is not None:
                    null_map[key] = int(nulls_val)

            files: list[DataFile] = []
            for file_id, path, relative, rec_rows, file_bytes in rows.files:
                rel_path = host_path(path, relative)
                entry: dict[str, Any] = {
                    "path": rel_path,
                    "bytes": int(file_bytes),
                    "rows": int(rec_rows),
                }
                lower_map, upper_map, null_map = statistics.pop(file_id, ({}, {}, {}))
                local_file = root / rel_path
                if wide_fields and local_file.is_file():
                    try:
                        if local_file.stat().st_size == int(file_bytes):
                            pq_stats = bounds.ducklake_stats(local_file, wide_fields)
                            if pq_stats.rows == int(rec_rows):
                                lower_map.update(pq_stats.lower)
                                upper_map.update(pq_stats.upper)
                    except (OSError, FdlError):
                        pass
                if lower_map:
                    entry["lower"] = lower_map
                if upper_map:
                    entry["upper"] = upper_map
                if null_map:
                    entry["nulls"] = null_map
                del_entry = delete_files.pop(file_id, None)
                if del_entry is not None:
                    entry["deletes"] = del_entry
                files.append(DataFile.from_dict(entry))

            if delete_files:
                raise FdlError(
                    f"table {name} has delete files without a live data file"
                )

            existing = next((r for r in source if r.get("name") == name), None)
            resource = dict(existing) if existing is not None else {}
            resource["name"] = name
            resource["type"] = "table"
            resource["format"] = "parquet"
            resource.pop("path", None)
            resource["schema"] = {"fields": fields}
            resource["fdl:lastColumnId"] = last_id
            scans[name] = files
            resources.append(resource)

        seen_names = {r["name"] for r in resources}
        for r in source:
            rname = r.get("name", "")
            if rname not in seen_names:
                resources.append(r)
        manifest["resources"] = resources
    finally:
        db.close()


@dataclass
class _TableRows:
    columns: list[tuple[int, str, str, int | None]]
    deletes: list[tuple[Any, ...]]
    files: list[tuple[Any, ...]]
    stats: list[tuple[Any, ...]]
    misjudged: list[tuple[int]]
    inline: list[tuple[str]]
    filled: str | None


def _catalog_rows(
    db: duckdb.DuckDBPyConnection,
    table_ids: list[int],
    live: Callable[[str], str],
    snapshot: int,
    has_defaults: bool,
) -> Iterator[_TableRows]:
    if not table_ids:
        return

    # The historical count includes dropped and nested columns. A zero count
    # rules out every candidate before planning the correlated history joins.
    filled = dict(db.execute(
        f"""SELECT c.table_id, first(c.column_name ORDER BY c.column_order)
            FROM m.ducklake_column c
            WHERE {live('c')} AND c.initial_default IS NOT NULL
              AND (SELECT min(k.begin_snapshot) FROM m.ducklake_column k
                   WHERE k.table_id = c.table_id AND k.column_id = c.column_id)
                > (SELECT min(t.begin_snapshot) FROM m.ducklake_table t
                   WHERE t.table_id = c.table_id)
              AND EXISTS (FROM m.ducklake_data_file d WHERE d.table_id = c.table_id AND {live('d')})
            GROUP BY c.table_id"""
    ).fetchall()) if has_defaults else {}

    def grouped(query: str) -> dict[int, list[tuple[Any, ...]]]:
        result: dict[int, list[tuple[Any, ...]]] = {}
        db.execute(query)
        while chunk := db.fetchmany(2048):
            for row in chunk:
                result.setdefault(row[0], []).append(row[1:])
        return result

    inline = grouped(
        """WITH candidates AS (
               SELECT table_id, table_name FROM m.ducklake_inlined_data_tables
               UNION ALL
               SELECT table_id, 'ducklake_inlined_delete_' || table_id FROM m.ducklake_table
           )
           SELECT DISTINCT c.table_id, c.table_name
           FROM candidates c JOIN duckdb_tables() t USING (table_name)
           WHERE t.database_name = 'm'"""
    )
    misjudged = grouped(f"SELECT DISTINCT table_id, column_id FROM ({MISJUDGED})")

    # Bound the number of tables whose raw file statistics are held at once.
    batch_size = 32
    for start in range(0, len(table_ids), batch_size):
        batch = table_ids[start : start + batch_size]
        ids = ", ".join(str(int(i)) for i in batch)
        columns = grouped(
            f"""SELECT table_id, column_id, column_name, column_type, parent_column
                FROM m.ducklake_column k WHERE table_id IN ({ids}) AND {live('k')}
                ORDER BY table_id, column_order"""
        )
        # DuckLake can leave a live deletion after replacing a whole file.
        # Only ignore a deletion when that file is provably retired.
        deletes = grouped(
            f"""SELECT table_id, data_file_id, path, path_is_relative, delete_count, file_size_bytes
                FROM m.ducklake_delete_file x WHERE table_id IN ({ids}) AND {live('x')}
                  AND NOT EXISTS (
                      SELECT 1 FROM m.ducklake_data_file d
                      WHERE d.table_id = x.table_id AND d.data_file_id = x.data_file_id
                        AND d.end_snapshot <= {snapshot}
                  )"""
        )
        files = grouped(
            f"""SELECT table_id, data_file_id, path, path_is_relative, record_count, file_size_bytes
                FROM m.ducklake_data_file d WHERE table_id IN ({ids}) AND {live('d')}
                ORDER BY table_id, file_order NULLS LAST, data_file_id"""
        )
        stats = grouped(
            f"""SELECT s.table_id, s.data_file_id, s.column_id, s.min_value, s.max_value,
                       s.contains_nan IS NOT TRUE,
                       s.value_count + s.null_count = d.record_count, s.null_count
                FROM m.ducklake_file_column_stats s
                JOIN m.ducklake_data_file d USING (table_id, data_file_id)
                WHERE d.table_id IN ({ids}) AND {live('d')}
                ORDER BY s.table_id, s.data_file_id, s.column_id"""
        )
        for table_id in batch:
            yield _TableRows(
                columns.pop(table_id, []), deletes.pop(table_id, []), files.pop(table_id, []),
                stats.pop(table_id, []), misjudged.get(table_id, []), inline.get(table_id, []),
                filled.get(table_id),
            )


def _inlined(db: duckdb.DuckDBPyConnection, table_id: int, rows: list[tuple[str]]) -> bool:
    deletions = f"ducklake_inlined_delete_{table_id}"
    for (tbl_name,) in rows:
        if tbl_name == deletions:
            where = "true"
        else:
            end_row = db.execute(
                """SELECT column_name FROM duckdb_columns()
                   WHERE database_name = 'm' AND table_name = ?
                     AND column_name IN ('end_snapshot', '_ducklake_end_snapshot')
                   ORDER BY column_index LIMIT 1""",
                [tbl_name],
            ).fetchone()
            if end_row is None:
                continue
            where = f"{sql_ident(end_row[0])} IS NULL"
        cnt_row = db.execute(
            f"SELECT 1 FROM m.{sql_ident(tbl_name)} WHERE {where} LIMIT 1"
        ).fetchone()
        if cnt_row is not None and cnt_row[0] > 0:
            return True
    return False


def _nested(
    rows: list[tuple[int, str, str, int | None]],
    col_id: int,
    kind: str,
) -> dict[str, Any]:
    if kind not in _NESTED:
        # Only top-level geometry columns carry CRS information in FDL.
        iceberg_type = "binary" if kind == "geometry" else _types(kind)[1]
        return {"fdl:type": iceberg_type}

    children: list[tuple[str, dict[str, Any]]] = []
    for child_id, child_name, child_kind, parent in rows:
        if parent != col_id:
            continue
        try:
            node = _nested(rows, child_id, child_kind)
        except FdlError as exc:
            raise FdlError(f"in {child_name!r}: {exc}") from exc
        node["fdl:id"] = child_id
        children.append((child_name, node))

    out: dict[str, Any] = {"fdl:type": kind}
    if kind == "list" and len(children) == 1:
        out["fdl:element"] = children[0][1]
    elif kind == "map" and len(children) == 2:
        out["fdl:key"] = children[0][1]
        out["fdl:value"] = children[1][1]
    elif kind == "struct" and len(children) >= 1:
        struct_fields = []
        for cname, cnode in children:
            cnode["name"] = cname
            struct_fields.append(cnode)
        out["fdl:fields"] = struct_fields
    else:
        raise FdlError(f"unexpected columns inside a {kind}")
    return out


def _types(kind: str) -> tuple[str, str]:
    mapping: dict[str, tuple[str, str]] = {
        "boolean": ("boolean", "boolean"),
        "int8": ("integer", "int"),
        "int16": ("integer", "int"),
        "int32": ("integer", "int"),
        "uint8": ("integer", "int"),
        "uint16": ("integer", "int"),
        "int64": ("integer", "long"),
        "uint32": ("integer", "long"),
        "float32": ("number", "float"),
        "float64": ("number", "double"),
        "varchar": ("string", "string"),
        "date": ("date", "date"),
        "time": ("time", "time"),
        "timestamp": ("datetime", "timestamp"),
        "timestamp_us": ("datetime", "timestamp"),
        "timestamptz": ("datetime", "timestamptz"),
        "uuid": ("string", "uuid"),
        "json": ("any", "string"),
        "geometry": ("any", "geometry"),
        "blob": ("any", "binary"),
    }
    if kind in mapping:
        return mapping[kind]
    if kind.startswith("decimal("):
        return ("number", kind)
    if kind in ("int128", "uint64", "uint128"):
        raise FdlError(f"Iceberg has no type for {kind}: cast it to BIGINT or DECIMAL")
    raise FdlError(f"DuckLake type {kind!r} is not supported")


def positions(file: Path) -> list[int]:
    """Return sorted distinct deleted row positions in a DuckLake delete file."""
    import duckdb

    from fdl import profile

    db = duckdb.connect()
    try:
        profile.load(db, "parquet")
        rows = db.execute(
            f"SELECT DISTINCT pos FROM read_parquet({sql_path(file)}) ORDER BY pos"
        ).fetchall()
        out: list[int] = []
        for (pos,) in rows:
            val = int(pos)
            if val < 0:
                raise FdlError(f"negative delete position {val} in {file}")
            out.append(val)
        return out
    finally:
        db.close()

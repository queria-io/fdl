"""`fdl table add` and `fdl table remove`: import a single file as a table with DuckDB."""

from __future__ import annotations

import codecs
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import tempfile
from typing import TYPE_CHECKING, Any

from fdl import bounds, disk, ducklake, parquet, project as project_mod
from fdl.errors import FdlError
from fdl.manifest import qualified
from fdl.project import Project
from fdl.sql import sql_ident, sql_path, sql_string

if TYPE_CHECKING:
    import duckdb


Typed = tuple[str, str]

_CSV_SUFFIXES = (".csv", ".tsv", ".csv.gz", ".tsv.gz", ".csv.zst", ".tsv.zst")


@dataclass
class FileInfo:
    """Size, hash, row count, and normalized column bounds/nulls of a local Parquet file."""

    bytes: int
    sha256: str
    rows: int
    lower: dict[str, str] = field(default_factory=dict)
    upper: dict[str, str] = field(default_factory=dict)
    nulls: dict[str, int] = field(default_factory=dict)


class TypeNode:
    """Recursive schema representation for a column imported by `fdl table add`."""

    def package_type(self) -> str:
        raise NotImplementedError

    def cast(self) -> str | None:
        return None


@dataclass(frozen=True)
class PrimitiveTypeNode(TypeNode):
    pkg_type: str
    iceberg_type: str
    sql_cast: str | None = None

    def package_type(self) -> str:
        return self.pkg_type

    def cast(self) -> str | None:
        return self.sql_cast


@dataclass(frozen=True)
class ListTypeNode(TypeNode):
    element: TypeNode

    def package_type(self) -> str:
        return "array"


@dataclass(frozen=True)
class MapTypeNode(TypeNode):
    key: TypeNode
    value: TypeNode

    def package_type(self) -> str:
        return "object"


@dataclass(frozen=True)
class StructTypeNode(TypeNode):
    fields: list[tuple[str, TypeNode]]

    def package_type(self) -> str:
        return "object"


@dataclass(frozen=True)
class _Column:
    name: str
    node: TypeNode


def typed(value: str) -> Typed:
    """Parse a `COLUMN=TYPE` override into `(column, duckdb_type)`."""
    if "=" not in value:
        raise FdlError("expected COLUMN=TYPE")
    column, name = value.rsplit("=", 1)
    if (
        not column
        or not name
        or not all(c.isascii() and (c.isalnum() or c in "_(), []\"'") for c in name)
    ):
        raise FdlError("expected COLUMN=TYPE")
    return (column, _duckdb_type(name))


def _duckdb_type(name: str) -> str:
    low = name.lower()
    if low == "string":
        return "VARCHAR"
    if low == "integer":
        return "BIGINT"
    if low == "number":
        return "DOUBLE"
    if low == "datetime":
        return "TIMESTAMP"
    return name


def _table_name(name: str) -> str:
    parts = name.split(".")
    if len(parts) > 2 or not all(project_mod.identifier(part) for part in parts):
        raise FdlError(
            f"invalid table name {name!r}: give one with --name, as <table> or <schema>.<table>, "
            "with lowercase letters, digits and '_', not starting with a digit"
        )
    return qualified(name)


def add(
    project: Project,
    file: Path,
    name: str | None = None,
    encoding: str | None = None,
    types: Sequence[Typed] = (),
) -> list[str]:
    """Import a local file (CSV/TSV/JSON/Parquet) into the project's DuckLake.

    Returns human-readable lines to print.
    """
    import duckdb

    from fdl import profile

    if not file.is_file():
        raise FdlError(f"{file} is not a file")
    if file.stat().st_size == 0:
        raise FdlError(f"{file} is empty")

    if name is None:
        stem = file.stem
        if not stem:
            raise FdlError("cannot derive a table name from the file name")
        raw_name = stem.lower().replace(".", "_").replace(" ", "_").replace("-", "_")
    else:
        raw_name = name
    full_name = _table_name(raw_name)

    decoded_tmp: Path | None = None
    db = duckdb.connect()
    try:
        for ext in ("json", "parquet"):
            profile.load(db, ext)
        if encoding is not None:
            decoded_tmp = _decode(file, encoding)
            input_path = decoded_tmp
        else:
            input_path = file.resolve()

        catalog = _catalog(project)
        target = _target(full_name)
        previous: dict[str, str] = {}
        try:
            # Validate the input before creating a new working catalog.
            attached = catalog.path.is_file()
            if attached:
                _attach(db, catalog)
                db.begin()
                previous = _existing(db, full_name)
            strings = [key for key, kind in previous.items() if kind == "VARCHAR"]
            in_sql = _input_sql(db, input_path, types, strings)
            columns = _describe(db, in_sql)
            col_names = {c.name for c in columns}
            for tname, _ in types:
                if tname not in col_names:
                    raise FdlError(f"no column {tname!r} in {file}")

            select_parts = []
            for col in columns:
                q = sql_ident(col.name)
                cast_to = col.node.cast()
                select_parts.append(f"CAST({q} AS {cast_to}) AS {q}" if cast_to else q)
            query = f"SELECT {', '.join(select_parts)} FROM {in_sql}"
            if not attached:
                _attach(db, catalog)
                db.begin()
                previous = _existing(db, full_name)
            if previous:
                _replace(db, target, previous, query)
            else:
                namespace = sql_ident(full_name.split(".")[0])
                db.execute(f"CREATE SCHEMA IF NOT EXISTS lake.{namespace}")
                db.execute(f"CREATE TABLE {target} AS {query}")
            db.commit()
        except FdlError:
            raise
        except Exception as exc:
            raise _explain(exc) from exc

        title = "replaced table" if previous else "added table"
        width = max((len(c.name) for c in columns), default=0)
        lines = [f"{title} {full_name}"]
        for col in columns:
            lines.append(f"  {col.name:<{width}}  {col.node.package_type()}")
        return lines
    finally:
        db.close()
        if decoded_tmp is not None:
            decoded_tmp.unlink(missing_ok=True)


def _catalog(project: Project) -> ducklake.Catalog:
    project.source()  # Reject legacy inputs before changing the working catalog.
    catalog = ducklake.catalog(project) or ducklake.Catalog(
        project.root / ducklake.MANAGED, project.root / "tables"
    )
    root = project.root.resolve()
    # The standard tables/ directory can be a mount or link to a data disk.
    if not catalog.path.resolve().is_relative_to(root):
        raise FdlError(f"cannot edit DuckLake outside the project: {catalog.path}")
    if catalog.data != project.root / "tables" and not catalog.data.resolve().is_relative_to(root):
        raise FdlError(f"cannot edit DuckLake outside the project: {catalog.data}")
    return catalog


def _attach(db: duckdb.DuckDBPyConnection, catalog: ducklake.Catalog) -> None:
    from fdl import profile

    profile.load(db, "ducklake")
    catalog.path.parent.mkdir(parents=True, exist_ok=True)
    db.execute(
        f"ATTACH {sql_string('ducklake:' + disk.slashed(catalog.path.resolve()))} AS lake "
        f"(DATA_PATH {sql_string(disk.slashed(catalog.data.resolve()) + '/')}, "
        "OVERRIDE_DATA_PATH true, DATA_INLINING_ROW_LIMIT 0)"
    )


def _target(name: str) -> str:
    schema, table = name.split(".")
    return f"lake.{sql_ident(schema)}.{sql_ident(table)}"


def _existing(db: duckdb.DuckDBPyConnection, name: str) -> dict[str, str]:
    row = db.execute(
        "SELECT table_type FROM information_schema.tables "
        "WHERE table_catalog = 'lake' AND table_schema = ? AND table_name = ?",
        name.split("."),
    ).fetchone()
    if row is None:
        return {}
    if row[0] != "BASE TABLE":
        raise FdlError(f"{name} is not a table")
    return dict(_names_and_types(db, _target(name)))


def _replace(
    db: duckdb.DuckDBPyConnection, target: str, previous: dict[str, str], query: str,
) -> None:
    incoming = dict(_names_and_types(db, f"({query})"))
    if incoming == previous:
        # Reimporting the same rows must not churn the Iceberg file set.
        # Include a present flag to distinguish a missing row from an all-null row.
        names = ", ".join(sql_ident(col) for col in previous)
        change = db.execute(
            f"SELECT 1 FROM (SELECT row(true, {names}) AS r FROM {target}) a "
            f"POSITIONAL JOIN (SELECT row(true, {names}) AS r FROM ({query})) b "
            "WHERE a.r IS DISTINCT FROM b.r LIMIT 1"
        ).fetchone()
        if change is None:
            return

    # Recreating the table would reset its identity and reuse old field IDs.
    # Keep the existing columns in place and let DuckLake allocate all new IDs.
    db.execute(f"DELETE FROM {target}")
    for name, kind in incoming.items():
        if name not in previous:
            db.execute(f"ALTER TABLE {target} ADD COLUMN {sql_ident(name)} {kind}")
        elif previous[name] != kind:
            db.execute(f"ALTER TABLE {target} ALTER COLUMN {sql_ident(name)} TYPE {kind}")
    for name in previous:
        if name not in incoming:
            db.execute(f"ALTER TABLE {target} DROP COLUMN {sql_ident(name)}")
    db.execute(f"INSERT INTO {target} BY NAME {query}")


def remove(project: Project, table: str) -> str:
    """Drop a working table. Existing committed data files stay in place."""
    import duckdb

    name = _table_name(table)
    catalog = _catalog(project)
    if not catalog.path.is_file():
        raise FdlError(f"no table {table} in DuckLake")
    with duckdb.connect() as db:
        try:
            _attach(db, catalog)
            db.begin()
            if not _existing(db, name):
                raise FdlError(f"no table {table} in DuckLake")
            db.execute(f"DROP TABLE {_target(name)}")
            db.commit()
        except duckdb.Error as exc:
            raise _explain(exc) from exc
    return name


@contextmanager
def file_info_reader() -> Iterator[Callable[[Path, list[dict[str, Any]]], FileInfo]]:
    """Share one connection across local files. Catalog-only drafts need none."""
    db = None

    def read(path: Path, fields: list[dict[str, Any]]) -> FileInfo:
        nonlocal db
        if db is None:
            db = parquet.open_reader()
        return file_info(path, fields, db)

    try:
        yield read
    finally:
        if db is not None:
            db.close()


def file_info(
    path: Path, fields: list[dict[str, Any]], db: duckdb.DuckDBPyConnection | None = None
) -> FileInfo:
    """Return size, SHA-256, row count, and normalized bounds/nulls of a local Parquet file."""
    if not path.is_file():
        raise FdlError(f"data file {path} is missing")
    size = path.stat().st_size
    stats = bounds.parquet_stats(path, fields, db)
    return FileInfo(
        bytes=size,
        sha256=disk.sha256_file(path),
        rows=stats.rows,
        lower=stats.lower,
        upper=stats.upper,
        nulls=stats.nulls,
    )


def _input_sql(
    db: duckdb.DuckDBPyConnection,
    file: Path,
    types: Sequence[Typed],
    strings: Sequence[str],
) -> str:
    path_sql = sql_path(file)
    lower_name = str(file).lower()
    is_csv = any(lower_name.endswith(end) for end in _CSV_SUFFIXES)
    found = _names_and_types(db, path_sql)

    def kept(typed_list: Sequence[Typed]) -> list[Typed]:
        by_col: dict[str, str] = {}
        for col, ty in typed_list:
            if col not in by_col:
                by_col[col] = ty
        return [(col, by_col[col]) for col, _ in found if col in by_col]

    known: list[Typed] = list(types) + [(col, "VARCHAR") for col in strings]
    if not is_csv:
        casts = [
            f"CAST({sql_ident(c)} AS {t}) AS {sql_ident(c)}" for c, t in kept(known)
        ]
        if not casts:
            return path_sql
        return f"(SELECT * REPLACE ({', '.join(casts)}) FROM {path_sql})"

    sniff_row = db.execute(f"SELECT HasHeader FROM sniff_csv({path_sql})").fetchone()
    header = bool(sniff_row[0]) if sniff_row is not None else True

    def read_csv_expr(typed_list: Sequence[Typed]) -> str:
        if not typed_list:
            return path_sql
        type_map = ", ".join(f"{sql_string(c)}: {sql_string(t)}" for c, t in typed_list)
        header_sql = "true" if header else "false"
        return f"read_csv({path_sql}, header = {header_sql}, types = {{{type_map}}})"

    known_cols = {c for c, _ in known}
    integers = [
        (col, "VARCHAR") for col, ty in found if ty == "BIGINT" and col not in known_cols
    ]
    codes: list[Typed] = []
    if integers:
        src = read_csv_expr(integers)
        for col, _ in integers:
            row = db.execute(
                f"SELECT coalesce(bool_or(regexp_matches({sql_ident(col)}, '^0[0-9]')), false) FROM {src}"
            ).fetchone()
            if row is not None and row[0]:
                codes.append((col, "VARCHAR"))

    return read_csv_expr(kept(known + codes))


def _decode(file: Path, label: str) -> Path:
    try:
        info = codecs.lookup(label)
    except LookupError as exc:
        raise FdlError(f"unknown encoding {label!r}: use a name such as shift_jis") from exc
    raw = file.read_bytes()
    try:
        text = raw.decode(info.name, errors="strict")
    except UnicodeDecodeError as exc:
        raise FdlError(f"{file} is not {info.name}") from exc
    suffix = file.suffix or ".csv"
    fd, tmp_name = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
    except Exception:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return Path(tmp_name)


def _explain(error: Exception) -> FdlError:
    if isinstance(error, FdlError):
        return error
    text = str(error)
    if "not utf-8 encoded" in text:
        return FdlError(
            "the file is not UTF-8: name its encoding, for example with `--encoding shift_jis`"
        )
    problem = text.split("\n\n", 1)[0]
    if problem.endswith("Error code 1: Unknown error code"):
        problem = problem[: -len("Error code 1: Unknown error code")]
    return FdlError(problem.rstrip(" :\n"))


def _names_and_types(db: duckdb.DuckDBPyConnection, input_expr: str) -> list[tuple[str, str]]:
    rows = db.execute(f"DESCRIBE SELECT * FROM {input_expr}").fetchall()
    return [(str(r[0]), str(r[1])) for r in rows]


def _describe(db: duckdb.DuckDBPyConnection, input_expr: str) -> list[_Column]:
    columns: list[_Column] = []
    for name, duck in _names_and_types(db, input_expr):
        node = parse_type(duck)
        if node is None:
            raise FdlError(
                f"column {name!r} has type {duck}, which FDL cannot distribute yet"
            )
        columns.append(_Column(name=name, node=node))
    if not columns:
        raise FdlError("the file has no columns")
    return columns


def parse_type(duck: str) -> TypeNode | None:
    """Parse a DuckDB type string into a recursive `TypeNode`, or None if unsupported."""
    raw = duck.strip()
    if raw.endswith("[]"):
        inner = parse_type(raw[:-2])
        return ListTypeNode(inner) if inner is not None else None
    upper = raw.upper()
    if upper.startswith("MAP(") and raw.endswith(")"):
        parts = _split_top_level(raw[4:-1], ",")
        if len(parts) != 2:
            return None
        k = parse_type(parts[0])
        v = parse_type(parts[1])
        return MapTypeNode(k, v) if (k is not None and v is not None) else None
    if upper.startswith("STRUCT(") and raw.endswith(")"):
        parts = _split_top_level(raw[7:-1], ",")
        if not parts:
            return None
        fields: list[tuple[str, TypeNode]] = []
        for part in parts:
            parsed = _split_struct_field(part)
            if parsed is None:
                return None
            fname, fkind = parsed
            fnode = parse_type(fkind)
            if fnode is None:
                return None
            fields.append((fname, fnode))
        return StructTypeNode(fields)
    prim = _map_primitive(upper)
    if prim is None:
        return None
    return PrimitiveTypeNode(pkg_type=prim[0], iceberg_type=prim[1], sql_cast=prim[2])


def _split_top_level(text: str, delim: str) -> list[str]:
    parts: list[str] = []
    depth = 0
    quote: str | None = None
    start = 0
    i = 0
    n = len(text)
    while i < n:
        c = text[i]
        if quote is not None:
            if c == quote:
                if i + 1 < n and text[i + 1] == quote:
                    i += 2
                    continue
                quote = None
            i += 1
            continue
        if c in ('"', "'"):
            quote = c
        elif c in ("(", "["):
            depth += 1
        elif c in (")", "]"):
            depth = max(0, depth - 1)
        elif c == delim and depth == 0:
            parts.append(text[start:i].strip())
            start = i + 1
        i += 1
    tail = text[start:].strip()
    if tail:
        parts.append(tail)
    return parts


def _split_struct_field(entry: str) -> tuple[str, str] | None:
    s = entry.strip()
    if s.startswith('"'):
        name_chars: list[str] = []
        i = 1
        n = len(s)
        while i < n:
            c = s[i]
            if c == '"':
                if i + 1 < n and s[i + 1] == '"':
                    name_chars.append('"')
                    i += 2
                    continue
                name = "".join(name_chars)
                ty = s[i + 1 :].strip()
                return (name, ty) if (name and ty) else None
            name_chars.append(c)
            i += 1
        return None
    for idx, c in enumerate(s):
        if c.isspace():
            name = s[:idx]
            ty = s[idx:].strip()
            return (name, ty) if (name and ty) else None
    return None


def _map_primitive(t: str) -> tuple[str, str, str | None] | None:
    mapping: dict[str, tuple[str, str, str | None]] = {
        "BOOLEAN": ("boolean", "boolean", None),
        "TINYINT": ("integer", "int", "INTEGER"),
        "SMALLINT": ("integer", "int", "INTEGER"),
        "UTINYINT": ("integer", "int", "INTEGER"),
        "USMALLINT": ("integer", "int", "INTEGER"),
        "INTEGER": ("integer", "int", None),
        "UINTEGER": ("integer", "long", "BIGINT"),
        "BIGINT": ("integer", "long", None),
        "FLOAT": ("number", "float", None),
        "DOUBLE": ("number", "double", None),
        "VARCHAR": ("string", "string", None),
        "JSON": ("any", "string", "VARCHAR"),
        "DATE": ("date", "date", None),
        "TIME": ("time", "time", None),
        "TIMESTAMP": ("datetime", "timestamp", None),
        "TIMESTAMP_S": ("datetime", "timestamp", "TIMESTAMP"),
        "TIMESTAMP_MS": ("datetime", "timestamp", "TIMESTAMP"),
        "TIMESTAMP WITH TIME ZONE": ("datetime", "timestamptz", None),
        "GEOMETRY": ("any", "geometry", None),
        "BLOB": ("any", "binary", None),
        "UUID": ("string", "uuid", None),
    }
    if t in mapping:
        return mapping[t]
    if t.startswith("GEOMETRY("):
        return ("any", "geometry", None)
    if t.startswith("DECIMAL(") and t.endswith(")"):
        inner = t[len("DECIMAL(") : -1]
        if "," not in inner:
            return None
        p_str, s_str = inner.split(",", 1)
        try:
            p = int(p_str.strip())
            s = int(s_str.strip())
        except ValueError:
            return None
        if 0 <= p <= 38 and s >= 0:
            return ("number", f"decimal({p},{s})", None)
    return None

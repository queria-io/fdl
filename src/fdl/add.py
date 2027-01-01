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

from fdl import bounds, disk, parquet, project as project_mod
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

    def has_geometry(self) -> bool:
        return False

    def cast(self) -> str | None:
        return None

    def assign_ids(self, col_id: int, next_id: list[int], nested: bool) -> tuple[dict[str, Any], str]:
        raise NotImplementedError


@dataclass(frozen=True)
class PrimitiveTypeNode(TypeNode):
    pkg_type: str
    iceberg_type: str
    sql_cast: str | None = None

    def package_type(self) -> str:
        return self.pkg_type

    def has_geometry(self) -> bool:
        return self.iceberg_type == "geometry"

    def cast(self) -> str | None:
        return self.sql_cast

    def assign_ids(self, col_id: int, next_id: list[int], nested: bool) -> tuple[dict[str, Any], str]:
        # Only top-level geometry columns carry CRS information in FDL.
        iceberg = "binary" if nested and self.iceberg_type == "geometry" else self.iceberg_type
        node: dict[str, Any] = {"fdl:id": col_id, "fdl:type": iceberg}
        if not nested:
            node["type"] = self.pkg_type
        return node, str(col_id)


@dataclass(frozen=True)
class ListTypeNode(TypeNode):
    element: TypeNode

    def package_type(self) -> str:
        return "array"

    def assign_ids(self, col_id: int, next_id: list[int], nested: bool) -> tuple[dict[str, Any], str]:
        elem_id = _alloc(next_id)
        elem_node, elem_fid = self.element.assign_ids(elem_id, next_id, True)
        node: dict[str, Any] = {
            "fdl:id": col_id,
            "fdl:type": "list",
            "fdl:element": elem_node,
        }
        if not nested:
            node["type"] = "array"
        fid = f"{{__duckdb_field_id: {col_id}, element: {elem_fid}}}"
        return node, fid


@dataclass(frozen=True)
class MapTypeNode(TypeNode):
    key: TypeNode
    value: TypeNode

    def package_type(self) -> str:
        return "object"

    def assign_ids(self, col_id: int, next_id: list[int], nested: bool) -> tuple[dict[str, Any], str]:
        k_id = _alloc(next_id)
        v_id = _alloc(next_id)
        k_node, k_fid = self.key.assign_ids(k_id, next_id, True)
        v_node, v_fid = self.value.assign_ids(v_id, next_id, True)
        node: dict[str, Any] = {
            "fdl:id": col_id,
            "fdl:type": "map",
            "fdl:key": k_node,
            "fdl:value": v_node,
        }
        if not nested:
            node["type"] = "object"
        fid = f"{{__duckdb_field_id: {col_id}, key: {k_fid}, value: {v_fid}}}"
        return node, fid


@dataclass(frozen=True)
class StructTypeNode(TypeNode):
    fields: list[tuple[str, TypeNode]]

    def package_type(self) -> str:
        return "object"

    def assign_ids(self, col_id: int, next_id: list[int], nested: bool) -> tuple[dict[str, Any], str]:
        child_nodes: list[dict[str, Any]] = []
        fid_parts = [f"__duckdb_field_id: {col_id}"]
        for name, child in self.fields:
            cid = _alloc(next_id)
            cnode, cfid = child.assign_ids(cid, next_id, True)
            cnode["name"] = name
            child_nodes.append(cnode)
            fid_parts.append(f"{sql_string(name)}: {cfid}")
        node: dict[str, Any] = {
            "fdl:id": col_id,
            "fdl:type": "struct",
            "fdl:fields": child_nodes,
        }
        if not nested:
            node["type"] = "object"
        fid = "{" + ", ".join(fid_parts) + "}"
        return node, fid


def _alloc(next_id: list[int]) -> int:
    val = next_id[0]
    next_id[0] += 1
    return val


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
    """Import a local file (CSV/TSV/JSON/Parquet) into the project as a Parquet table.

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

        source = project.source()
        resources = source.get("resources")
        if not isinstance(resources, list):
            raise FdlError("datapackage.json has no resources array")

        existing: int | None = None
        for idx, res in enumerate(resources):
            if isinstance(res, dict) and isinstance(res.get("name"), str):
                if qualified(res["name"]) == full_name:
                    existing = idx
                    break

        strings = _string_columns(resources[existing]) if existing is not None else []
        try:
            in_sql = _input_sql(db, input_path, types, strings)
            columns = _describe(db, in_sql)
        except Exception as exc:
            raise _explain(exc) from exc

        col_names = {c.name for c in columns}
        for tname, _ in types:
            if tname not in col_names:
                raise FdlError(f"no column {tname!r} in {file}")

        previous_ids = _field_ids(resources[existing]) if existing is not None else {}
        last_issued = 0
        if existing is not None:
            raw_last = resources[existing].get("fdl:lastColumnId")
            if isinstance(raw_last, int):
                last_issued = raw_last
        max_prev = _max_field_id(resources[existing]) if existing is not None else 0
        next_id = [max(max_prev, last_issued) + 1]

        fields: list[dict[str, Any]] = []
        fid_entries: list[str] = []
        for col in columns:
            col_id = previous_ids.get(col.name)
            if col_id is None:
                col_id = _alloc(next_id)
            fld, fid = col.node.assign_ids(col_id, next_id, False)
            fld["name"] = col.name
            fields.append(fld)
            fid_entries.append(f"{sql_string(col.name)}: {fid}")

        folder = f"tables/{full_name.replace('.', '/')}"
        target_dir = project.root / folder
        target_dir.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target_dir) as tmpdir:
            output = Path(tmpdir) / "data.parquet"
            select_parts = []
            for col in columns:
                q = sql_ident(col.name)
                cast_to = col.node.cast()
                if cast_to is not None:
                    select_parts.append(f"CAST({q} AS {cast_to}) AS {q}")
                else:
                    select_parts.append(q)
            select_sql = ", ".join(select_parts)
            field_ids_sql = ", ".join(fid_entries)
            geo_opt = (
                ", GEOPARQUET_VERSION 'BOTH'"
                if any(col.node.has_geometry() for col in columns)
                else ""
            )
            try:
                db.execute(
                    f"COPY (SELECT {select_sql} FROM {in_sql}) TO {sql_path(output)} "
                    f"(FORMAT parquet, FIELD_IDS {{{field_ids_sql}}}{geo_opt})"
                )
            except Exception as exc:
                raise _explain(exc) from exc
            relative = f"{folder}/{disk.sha256_file(output)}.parquet"
            os.replace(output, project.root / relative)

        resource: dict[str, Any] = (
            dict(resources[existing])
            if existing is not None and isinstance(resources[existing], dict)
            else {}
        )
        resource["name"] = full_name
        resource["path"] = [relative]
        resource["format"] = "parquet"
        resource["mediatype"] = "application/vnd.apache.parquet"
        schema: dict[str, Any] = {"fields": fields}
        prev_schema = resource.get("schema")
        if isinstance(prev_schema, dict):
            for key in ("primaryKey", "uniqueKeys", "foreignKeys"):
                if key in prev_schema:
                    schema[key] = prev_schema[key]
        resource["schema"] = schema
        resource["fdl:lastColumnId"] = next_id[0] - 1
        if existing is not None:
            resources[existing] = resource
        else:
            resources.append(resource)
        project.write_source(source)

        title = "replaced table" if existing is not None else "added table"
        width = max((len(c.name) for c in columns), default=0)
        lines = [f"{title} {full_name}"]
        for col in columns:
            lines.append(f"  {col.name:<{width}}  {col.node.package_type()}")
        return lines
    finally:
        db.close()
        if decoded_tmp is not None:
            decoded_tmp.unlink(missing_ok=True)


def remove(project: Project, table: str) -> str:
    """`fdl table remove`: remove a table entry from `datapackage.json`."""
    name = qualified(table)
    source = project.source()
    resources = source.get("resources")
    if not isinstance(resources, list):
        raise FdlError("datapackage.json has no resources array")
    pos: int | None = None
    for idx, res in enumerate(resources):
        if isinstance(res, dict) and isinstance(res.get("name"), str):
            if qualified(res["name"]) == name:
                pos = idx
                break
    if pos is None:
        raise FdlError(
            f"no table {table} in datapackage.json. Tables of a DuckLake catalog are dropped there"
        )
    resources.pop(pos)
    project.write_source(source)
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


def _string_columns(resource: Any) -> list[str]:
    if not isinstance(resource, dict):
        return []
    schema = resource.get("schema")
    if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
        return []
    out: list[str] = []
    for f in schema["fields"]:
        if (
            isinstance(f, dict)
            and f.get("type") == "string"
            and f.get("fdl:type") == "string"
            and isinstance(f.get("name"), str)
        ):
            out.append(f["name"])
    return out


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


def _field_ids(resource: Any) -> dict[str, int]:
    if not isinstance(resource, dict):
        return {}
    schema = resource.get("schema")
    if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
        return {}
    out: dict[str, int] = {}
    for f in schema["fields"]:
        if isinstance(f, dict) and isinstance(f.get("name"), str) and isinstance(f.get("fdl:id"), int):
            out[f["name"]] = f["fdl:id"]
    return out


def _max_field_id(value: Any) -> int:
    best = 0
    if isinstance(value, dict):
        fid = value.get("fdl:id")
        if isinstance(fid, int):
            best = max(best, fid)
        for v in value.values():
            best = max(best, _max_field_id(v))
    elif isinstance(value, list):
        for v in value:
            best = max(best, _max_field_id(v))
    return best

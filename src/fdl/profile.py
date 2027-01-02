"""Profiles: a summary of each table for readers that show or index it.

A profile holds the row count, statistics of each column, the first rows
and, for a table with a geometry column, a sample of its shapes. It is made
from the data, which wins where the two differ, and readers work without it.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum
import hashlib
import json
import math
import os
from pathlib import Path
import sys
from typing import TYPE_CHECKING, Any

from fdl import manifest
from fdl.credentials import AwsCredential, current_credentials, duckdb_secret
from fdl.disk import slashed
from fdl.ducklake import Catalog
from fdl.errors import FdlError
from fdl.manifest import PROFILE, Snapshot, Tables
from fdl.project import STATE_DIR, Project
from fdl.sql import sql_ident, sql_path, sql_string
from fdl.store import LocalStore, S3Store, Store

if TYPE_CHECKING:
    import duckdb


HEAD_ROWS = 10
GEOMETRY_SAMPLE = 500
SIMPLIFY_TOLERANCE = 0.0001
HISTOGRAM_BUCKETS = 20
ALL_VALUES = 2000
TOP_VALUES = 10
EXACT_DISTINCT_ROWS = 1_000_000
COLUMNS_PER_QUERY = 100

CA_BUNDLES: tuple[str, ...] = (
    "/etc/ssl/certs/ca-certificates.crt",
    "/etc/pki/ca-trust/extracted/pem/tls-ca-bundle.pem",
    "/etc/pki/tls/certs/ca-bundle.crt",
    "/etc/ssl/ca-bundle.pem",
    "/etc/ssl/cert.pem",
)


def local(project: Project, path: str) -> Path:
    """Where a profile is kept on the author's machine until it is pushed."""
    return project.root / STATE_DIR / path


def attach(
    project: Project,
    resources: list[dict[str, Any]],
    parent: Snapshot | None,
    sources: Sources,
) -> None:
    """Add `fdl:profile` to tables, reusing parent profiles when unchanged."""
    previous: list[dict[str, Any]] = []
    if parent is not None:
        raw_prev = parent.get("resources")
        if isinstance(raw_prev, list):
            previous = [r for r in raw_prev if isinstance(r, dict)]

    for resource in resources:
        name = resource.get("name") if isinstance(resource.get("name"), str) else ""
        if not manifest.is_table(resource):
            continue
        kept: Any = None
        for p in previous:
            if (
                p.get("name") == resource.get("name")
                and data(p) == data(resource)
                and parent is not None
                and manifest.unchanged(parent.tables, sources.tables, name)
            ):
                kept = p.get(PROFILE)
                break
        if kept is not None:
            resource[PROFILE] = json.loads(json.dumps(kept))
            continue
        try:
            source = sources.of(resource)
            profile_obj = source.profile(resource)
            resource[PROFILE] = _store(project, profile_obj)
        except Exception as exc:
            print(f"warning: no profile for table {name}: {exc}", file=sys.stderr)
            continue


def data(resource: dict[str, Any]) -> list[tuple[Any, ...]]:
    """Physical columns relevant to reuse of a checked scan."""
    schema = resource.get("schema")
    fields = schema.get("fields") if isinstance(schema, dict) else None
    if not isinstance(fields, list):
        return []
    out: list[tuple[Any, ...]] = []
    for f in fields:
        if isinstance(f, dict):
            out.append(
                (
                    f.get("name"),
                    f.get("type"),
                    f.get("fdl:type"),
                    f.get("fdl:element"),
                    f.get("fdl:fields"),
                    f.get("fdl:key"),
                    f.get("fdl:value"),
                )
            )
        else:
            out.append((None, None, None, None, None, None, None))
    return out


def _store(project: Project, profile: dict[str, Any]) -> dict[str, Any]:
    raw = json.dumps(profile, separators=(",", ":"), ensure_ascii=False).encode("utf-8")
    digest = hashlib.sha256(raw).hexdigest()
    path = f"profiles/{digest}.json"
    file = local(project, path)
    file.parent.mkdir(parents=True, exist_ok=True)
    file.write_bytes(raw)
    return {"path": path, "bytes": len(raw), "hash": f"sha256:{digest}"}


class _Kind(Enum):
    NUMERIC = "numeric"
    TEMPORAL = "temporal"
    BOOLEAN = "boolean"
    TEXT = "text"
    GEOMETRY = "geometry"
    OTHER = "other"


@dataclass(frozen=True)
class _Column:
    name: str
    iceberg_type: str
    kind: _Kind

    @classmethod
    def from_field(cls, field: dict[str, Any]) -> _Column:
        iceberg_type = field.get("fdl:type")
        if not isinstance(iceberg_type, str):
            raise FdlError("column without fdl:type")
        name = field.get("name")
        if not isinstance(name, str):
            raise FdlError("column without name")
        if iceberg_type == "boolean":
            kind = _Kind.BOOLEAN
        elif iceberg_type in ("int", "long", "float", "double") or iceberg_type.startswith(
            "decimal("
        ):
            kind = _Kind.NUMERIC
        elif iceberg_type in ("date", "time", "timestamp", "timestamptz"):
            kind = _Kind.TEMPORAL
        elif (iceberg_type == "string" and field.get("type") == "string") or iceberg_type == "uuid":
            kind = _Kind.TEXT
        elif iceberg_type == "geometry":
            kind = _Kind.GEOMETRY
        else:
            kind = _Kind.OTHER
        return cls(name=name, iceberg_type=iceberg_type, kind=kind)


def _directory(path: Path | str) -> str:
    return slashed(path).rstrip("/") + "/"


def _is_here(scans: Tables, project: Project, resource: dict[str, Any]) -> bool:
    name = resource.get("name")
    if not isinstance(name, str) or name not in scans:
        return False
    files = scans[name]
    for df in files:
        if not (project.root / df.file.path).is_file():
            return False
        if df.deletes is not None and not (project.root / df.deletes.file.path).is_file():
            return False
    return True


def _scan_memory_mib() -> int | None:
    value = os.environ.get("FDL_SCAN_MEMORY_MIB")
    if not value:
        return None
    if not value.isascii() or not value.isdecimal() or len(value) > 9 or int(value) < 128:
        raise FdlError("FDL_SCAN_MEMORY_MIB must be an integer of at least 128")
    return int(value)


class Sources:
    """Manages local and store-backed DuckDB connections for commit profiling and key checks."""

    def __init__(
        self,
        project: Project,
        ducklake: Catalog | None = None,
        store: Store | None = None,
    ) -> None:
        self.tables: Tables = {}
        self._project = project
        self.mirror: Path | None = None
        self._ducklake = ducklake
        self._store = store
        self._credential: AwsCredential | None = None
        _scan_memory_mib()  # Reject invalid configuration before optional scans.
        self._here: Source | None = None
        self._here_err: Exception | None = None
        self._stored: Source | None = None
        self._stored_err: Exception | None = None

    def close(self) -> None:
        for source in (self._here, self._stored):
            if source is not None:
                source.db.close()

    def use_mirror(self) -> None:
        assert self.mirror is not None
        self._store = LocalStore(self.mirror)

    def _sign_in(self) -> None:
        if isinstance(self._store, S3Store):
            if self._store.is_gateway:
                raise FdlError("restore missing files locally before scanning a gateway dataset")
            cred = current_credentials()
            cur_key = (
                (self._credential.access_key_id, self._credential.session_token)
                if self._credential is not None
                else None
            )
            new_key = (cred.access_key_id, cred.session_token)
            if cur_key != new_key:
                self._stored = None
                self._stored_err = None
                self._credential = cred

    def set_tables(self, tables: Tables) -> None:
        self.tables = tables

    def can_read(self, resource: dict[str, Any]) -> bool:
        return _is_here(self.tables, self._project, resource) or (
            self._ducklake is not None and self._store is not None
        )

    def same_location(self, left: dict[str, Any], right: dict[str, Any]) -> bool:
        return _is_here(self.tables, self._project, left) == _is_here(
            self.tables, self._project, right
        )

    def of(self, resource: dict[str, Any]) -> Source:
        here = _is_here(self.tables, self._project, resource)
        if self._store is not None and not here:
            self._sign_in()

        if self._ducklake is not None and self._store is not None and not here:
            if self._stored is None and self._stored_err is None:
                try:
                    self._stored = Source.open_stored(
                        self._project, self._ducklake, self._store, self._credential
                    )
                except Exception as exc:
                    self._stored_err = exc
            if self._stored_err is not None:
                raise FdlError(str(self._stored_err)) from self._stored_err
            assert self._stored is not None
            self._stored.tables = self.tables
            return self._stored

        if self._here is None and self._here_err is None:
            try:
                self._here = Source.open(self._project, self._ducklake)
            except Exception as exc:
                self._here_err = exc
        if self._here_err is not None:
            raise FdlError(str(self._here_err)) from self._here_err
        assert self._here is not None
        self._here.tables = self.tables
        return self._here


class Source:
    """A DuckDB connection configured to query a snapshot's local or stored tables."""

    def __init__(
        self,
        db: duckdb.DuckDBPyConnection,
        project: Project,
        ducklake: bool,
        spatial: bool,
    ) -> None:
        self.tables: Tables = {}
        self.db = db
        self._project = project
        self._ducklake = ducklake
        self._spatial = spatial

    @classmethod
    def open(cls, project: Project, catalog: Catalog | None) -> Source:
        import duckdb

        cat_path = catalog.path if catalog is not None else None
        cat_data: Path | str | None = catalog.data if catalog is not None else None
        return cls._attach(project, duckdb.connect(), cat_path, cat_data)

    @classmethod
    def open_stored(
        cls,
        project: Project,
        catalog: Catalog,
        store: Store,
        credential: AwsCredential | None,
    ) -> Source:
        import duckdb

        rel = slashed(catalog.data.relative_to(project.root)).strip("/")
        if isinstance(store, LocalStore):
            db = duckdb.connect()
            data_loc: Path | str = store.root / rel if rel else store.root
        elif isinstance(store, S3Store):
            if credential is None:
                raise FdlError("no credentials for the store")
            db = connect_s3(duckdb_secret(credential))
            base = (
                f"s3://{store.bucket}/{store.prefix}/"
                if store.prefix
                else f"s3://{store.bucket}/"
            )
            data_loc = f"{base}{rel}/" if rel else base
        else:
            raise FdlError(f"unsupported store type: {type(store).__name__}")
        return cls._attach(project, db, catalog.path, data_loc)

    @classmethod
    def _attach(
        cls,
        project: Project,
        db: duckdb.DuckDBPyConnection,
        catalog_path: Path | None,
        catalog_data: Path | str | None,
    ) -> Source:
        budget = _scan_memory_mib()
        if budget is not None:
            # Let DuckDB partition and spill exact key groups. Limit the number
            # of per-thread hash tables without increasing the thread count.
            threads = db.execute("SELECT current_setting('threads')").fetchone()[0]
            db.execute(f"SET threads = {min(threads, 4)}")
            db.execute(f"SET memory_limit = '{budget}MiB'")
        if catalog_path is not None and catalog_data is not None:
            load(db, "ducklake")
            db.execute(
                f"ATTACH {sql_string(f'ducklake:{slashed(catalog_path)}')} AS lake "
                f"(READ_ONLY, DATA_PATH {sql_string(_directory(catalog_data))}, OVERRIDE_DATA_PATH true)"
            )
        for ext in ("json", "parquet"):
            load(db, ext)
        try:
            load(db, "spatial")
            spatial = True
        except FdlError:
            spatial = False
        if catalog_path is not None and catalog_data is not None:
            restrict(db, catalog_data)
        return cls(db=db, project=project, ducklake=catalog_path is not None, spatial=spatial)

    def relation(self, resource: dict[str, Any]) -> str:
        """Return the DuckDB SQL table expression for `resource`."""
        name = resource.get("name")
        if not isinstance(name, str):
            raise FdlError("resource without name")
        if self._ducklake and "." in name:
            schema_name, table_name = name.split(".", 1)
            if self._in_catalog(schema_name, table_name):
                return f"lake.{sql_ident(schema_name)}.{sql_ident(table_name)}"
        files = manifest.scan(self.tables, name)
        if not files:
            raise FdlError("the table has no data files")
        paths: list[str] = []
        for df in files:
            if df.deletes is not None:
                raise FdlError("deleted rows can be read only through DuckLake")
            paths.append(sql_path(self._project.root / df.file.path))
        return f"read_parquet([{', '.join(paths)}])"

    def _in_catalog(self, schema_name: str, table_name: str) -> bool:
        row = self.db.execute(
            "SELECT count(*) > 0 FROM duckdb_tables() "
            "WHERE database_name = 'lake' AND schema_name = ? AND table_name = ?",
            [schema_name, table_name],
        ).fetchone()
        return bool(row[0]) if row is not None else False

    def json(self, sql: str) -> Any:
        """Execute a single-column JSON-text SQL query and parse the result."""
        row = self.db.execute(sql).fetchone()
        if row is None or row[0] is None:
            return None
        return json.loads(row[0])

    def profile(self, resource: dict[str, Any]) -> dict[str, Any]:
        """Compute the profile JSON object for a table resource."""
        rel = self.relation(resource)
        res_schema = resource.get("schema")
        raw_fields = res_schema.get("fields") if isinstance(res_schema, dict) else None
        if not isinstance(raw_fields, list):
            raise FdlError("no columns")
        columns = [_Column.from_field(f) for f in raw_fields]
        count_row = self.db.execute(f"SELECT count(*) FROM {rel}").fetchone()
        rows = int(count_row[0]) if count_row is not None else 0

        statistics: list[dict[str, Any]] = []
        for start in range(0, len(columns), COLUMNS_PER_QUERY):
            part = columns[start : start + COLUMNS_PER_QUERY]
            expressions = [_aggregate(c, rows) for c in part]
            found = self.json(
                f"SELECT to_json([{', '.join(expressions)}])::VARCHAR FROM {rel}"
            )
            for idx, col in enumerate(part):
                statistics.append(self._column(rel, col, rows, found[idx]))

        shown: list[str] = []
        for col in columns:
            if col.kind in (_Kind.GEOMETRY, _Kind.OTHER):
                continue
            q = sql_ident(col.name)
            val = (
                f"CASE WHEN isfinite({q}) THEN {q} END"
                if col.iceberg_type in ("float", "double")
                else q
            )
            shown.append(f"{sql_string(col.name)}: {val}")

        head: Any = None
        if shown:
            head = self.json(
                f"SELECT to_json(list({{{', '.join(shown)}}}))::VARCHAR "
                f"FROM (FROM {rel} LIMIT {HEAD_ROWS})"
            )
        if head is None:
            head = []

        profile_obj: dict[str, Any] = {"rows": rows, "columns": statistics, "head": head}
        if self._spatial:
            geom_col = next((c for c in columns if c.kind == _Kind.GEOMETRY), None)
            if geom_col is not None:
                try:
                    profile_obj["geometry"] = self._geometry(rel, geom_col.name)
                except Exception as exc:
                    print(
                        f"warning: no shapes for {resource.get('name')}: {exc}",
                        file=sys.stderr,
                    )
        return profile_obj

    def _column(
        self, relation: str, col: _Column, rows: int, found: dict[str, Any]
    ) -> dict[str, Any]:
        out: dict[str, Any] = {"name": col.name, "type": col.iceberg_type}
        if col.kind == _Kind.GEOMETRY:
            return out
        present = found.get("present")
        if not isinstance(present, int):
            raise FdlError("no statistics")
        out["null_count"] = rows - present

        keys: tuple[str, ...]
        if col.kind == _Kind.NUMERIC:
            keys = ("min", "max", "mean", "std")
        elif col.kind == _Kind.TEMPORAL and col.iceberg_type == "time":
            keys = ("min", "max")
        elif col.kind == _Kind.TEMPORAL:
            keys = ("min", "max", "span_days")
        elif col.kind == _Kind.BOOLEAN:
            keys = ("true_count", "false_count")
        else:
            keys = ()
        for k in keys:
            out[k] = found.get(k)

        if col.kind == _Kind.NUMERIC:
            quartiles = found.get("quartiles")
            for idx, k in enumerate(("q1", "median", "q3")):
                out[k] = (
                    quartiles[idx]
                    if isinstance(quartiles, list) and idx < len(quartiles)
                    else None
                )

        if col.kind in (_Kind.NUMERIC, _Kind.TEMPORAL, _Kind.TEXT):
            estimate = int(found.get("distinct") or 0)
            self._values(relation, col, estimate, out)

        if col.kind == _Kind.NUMERIC:
            out["histogram"] = self._histogram(
                relation, col.name, found.get("min"), found.get("max")
            )
        return out

    def _values(
        self, relation: str, col: _Column, distinct: int, out: dict[str, Any]
    ) -> None:
        q = sql_ident(col.name)
        # Preserve the existing string tie-break, including both signed zeros.
        group = "1"
        if col.kind == _Kind.NUMERIC:
            group = q
            if col.iceberg_type in ("float", "double"):
                group += f", signbit({q})"
        found = self.db.execute(
            f"SELECT {q}::VARCHAR, count(*) FROM {relation} WHERE {q} IS NOT NULL "
            f"GROUP BY {group} ORDER BY 2 DESC, 1 LIMIT {ALL_VALUES + 1}"
        ).fetchall()
        if len(found) <= ALL_VALUES:
            distinct_count = len(found)
        else:
            found = found[:TOP_VALUES]
            distinct_count = max(distinct, ALL_VALUES + 1)
        out["distinct_count"] = distinct_count
        out["values"] = [{"value": str(val), "count": int(cnt)} for val, cnt in found]

    def _histogram(
        self, relation: str, name: str, min_val: Any, max_val: Any
    ) -> list[dict[str, Any]]:
        if (
            not isinstance(min_val, (int, float))
            or isinstance(min_val, bool)
            or not isinstance(max_val, (int, float))
            or isinstance(max_val, bool)
        ):
            return []
        lo = float(min_val)
        hi = float(max_val)
        width = (hi - lo) / HISTOGRAM_BUCKETS if hi > lo else 1.0
        if not math.isfinite(width) or abs(width) < sys.float_info.min:
            return []
        v = f"{sql_ident(name)}::DOUBLE"
        buckets = self.db.execute(
            f"SELECT greatest(least(floor(({v} - ?) / ?)::BIGINT, {HISTOGRAM_BUCKETS - 1}), 0), "
            f"count(*) FROM {relation} WHERE isfinite({v}) GROUP BY 1 ORDER BY 1",
            [lo, width],
        ).fetchall()
        return [
            {
                "start": lo + int(b) * width,
                "end": lo + (int(b) + 1) * width,
                "count": int(cnt),
            }
            for b, cnt in buckets
        ]

    def _geometry(self, relation: str, name: str) -> dict[str, Any]:
        q = sql_ident(name)
        out = self.json(
            f"""SELECT to_json({{
                'column': {sql_string(name)}, 'count': count({q}),
                'bbox': CASE WHEN min(ST_XMin({q})) IS NOT NULL THEN
                    [min(ST_XMin({q})), min(ST_YMin({q})), max(ST_XMax({q})), max(ST_YMax({q}))] END,
                'types': coalesce(list_sort(list(DISTINCT ST_GeometryType({q})::VARCHAR)
                    FILTER ({q} IS NOT NULL)), [])
            }})::VARCHAR FROM {relation}"""
        )
        rows = self.db.execute(
            f"SELECT ST_AsGeoJSON(ST_Simplify(g, {SIMPLIFY_TOLERANCE}))::VARCHAR FROM "
            f"(SELECT {q} AS g FROM {relation} WHERE {q} IS NOT NULL) "
            f"USING SAMPLE reservoir({GEOMETRY_SAMPLE} ROWS)"
        ).fetchall()
        features: list[dict[str, Any]] = []
        for (raw_shape,) in rows:
            if raw_shape is None:
                continue
            shape = json.loads(raw_shape)
            parts = shape.get("geometries") if isinstance(shape, dict) else None
            geoms = parts if isinstance(parts, list) else [shape]
            for geom in geoms:
                features.append({"type": "Feature", "geometry": geom, "properties": {}})
        out["sample"] = {"type": "FeatureCollection", "features": features}
        return out


def connect_s3(secret: str) -> duckdb.DuckDBPyConnection:
    """Open an in-memory DuckDB connection configured for S3 reads."""
    import duckdb

    db = duckdb.connect()
    load(db, "httpfs")
    bundles = ", ".join(sql_string(p) for p in CA_BUNDLES)
    db.execute(f"SET allowed_paths = [{bundles}]")
    try:
        db.execute(secret)
    except Exception as exc:
        db.close()
        raise FdlError("DuckDB does not take the credentials of the store") from exc
    return db


def restrict(db: duckdb.DuckDBPyConnection, data_path: Path | str) -> None:
    """Restrict a DuckDB connection to only access `data_path`."""
    db.execute(
        f"SET allowed_directories = [{sql_string(_directory(data_path))}]; "
        "SET enable_external_access = false"
    )


def load(db: duckdb.DuckDBPyConnection, extension: str) -> None:
    """Load a DuckDB extension, installing it first if needed."""
    try:
        db.execute(f"LOAD {extension}")
        return
    except Exception:
        pass
    install_err: Exception | None = None
    try:
        db.execute(f"INSTALL {extension}")
    except Exception as exc:
        install_err = exc
    try:
        db.execute(f"LOAD {extension}")
    except Exception as load_err:
        err = install_err or load_err
        raise FdlError(f"cannot load the DuckDB extension {extension}: {err}") from err


def _aggregate(col: _Column, rows: int) -> str:
    if col.kind == _Kind.GEOMETRY:
        # _geometry computes its own count. Avoid decoding other geometry columns.
        return "to_json({'present': count(*)})"
    q = sql_ident(col.name)
    distinct = (
        f"count(DISTINCT {q})"
        if rows <= EXACT_DISTINCT_ROWS
        else f"approx_count_distinct({q})"
    )
    if col.kind == _Kind.NUMERIC:
        v = f"CASE WHEN isfinite({q}::DOUBLE) THEN {q}::DOUBLE END"
        rest = (
            f", 'distinct': {distinct}, 'min': min({v}), 'max': max({v}), "
            f"'mean': avg({v}), 'std': stddev_samp({v}), "
            f"'quartiles': approx_quantile({v}, [0.25, 0.5, 0.75])"
        )
    elif col.kind == _Kind.TEMPORAL:
        span = (
            "NULL"
            if col.iceberg_type == "time"
            else f"datediff('day', min({q})::TIMESTAMP, max({q})::TIMESTAMP)"
        )
        rest = (
            f", 'distinct': {distinct}, 'min': min({q})::VARCHAR, "
            f"'max': max({q})::VARCHAR, 'span_days': {span}"
        )
    elif col.kind == _Kind.BOOLEAN:
        rest = (
            f", 'true_count': count(*) FILTER ({q}), "
            f"'false_count': count(*) FILTER (NOT {q})"
        )
    elif col.kind == _Kind.TEXT:
        rest = f", 'distinct': {distinct}"
    else:
        rest = ""
    return f"to_json({{'present': count({q}){rest}}})"

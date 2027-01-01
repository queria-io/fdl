"""Unit tests for bounds, geometry, ducklake, add, keys, and profile modules."""

from __future__ import annotations

import copy
import io
import json
from pathlib import Path
import struct
import typing

import duckdb
import fastavro
import pytest

from fdl import add, bounds, ducklake, geometry, keys, manifest, profile, project as project_mod
from fdl.errors import FdlError
from fdl.manifest import UNCHECKED, DataFile, Snapshot, StoredFile
from fdl.project import Project
from fdl.sql import sql_string
from fdl.store import LocalStore


# ---------------------------------------------------------------------------
# bounds.py
# ---------------------------------------------------------------------------


def test_direct_reading_needs_the_current_columns(tmp_path: Path) -> None:
    path = tmp_path / "t.parquet"
    with duckdb.connect() as db:
        db.execute(
            f"""COPY (SELECT 1::INTEGER AS i, 2::BIGINT AS l, 1.5::DECIMAL(4, 1) AS d, 'x' AS s,
            TIMESTAMP '2026-01-01' AS t, TIMESTAMPTZ '2026-01-01' AS z, uuid() AS u, [1] AS a,
            {{'k': 1}} AS o, MAP {{'k': 1}} AS m, true AS b, DATE '2026-01-01' AS y, 1.0::FLOAT AS f,
            1.0::DOUBLE AS g, TIME '01:00' AS c, '\x01'::BLOB AS n) TO '{path}' (FORMAT parquet)"""
        )
    kinds = {
        "i": "int", "l": "long", "d": "decimal(4, 1)", "s": "string", "t": "timestamp",
        "z": "timestamptz", "u": "uuid", "a": "list", "o": "struct", "m": "map", "b": "boolean",
        "y": "date", "f": "float", "g": "double", "c": "time", "n": "binary",
    }
    fields = [{"name": n, "fdl:id": i, "fdl:type": k} for i, (n, k) in enumerate(kinds.items(), 1)]
    assert bounds.matches_schema(path, fields)
    assert not bounds.matches_schema(path, fields[:-1])
    for index, field in enumerate(fields):
        other = "string" if field["fdl:type"] != "string" else "long"
        assert not bounds.matches_schema(
            path, [*fields[:index], {**field, "fdl:type": other}, *fields[index + 1 :]]
        ), field
        assert not bounds.matches_schema(
            path, [*fields[:index], {**field, "name": "renamed"}, *fields[index + 1 :]]
        )
    assert not bounds.matches_schema(path, [{**fields[0], "fdl:type": "long"}, *fields[1:]])
    assert not bounds.matches_schema(tmp_path / "missing.parquet", fields)


def test_bounds_normalizes_temporal_and_scalar() -> None:
    assert bounds.normalize("boolean", "0", False) == "false"
    assert bounds.normalize("boolean", "1", True) == "true"
    assert bounds.normalize("boolean", "FALSE", False) == "false"
    assert bounds.normalize("boolean", "TRUE", True) == "true"
    assert bounds.normalize("int", "-42", False) == "-42"
    assert bounds.normalize("date", "2026-12-25", False) == "2026-12-25"
    assert bounds.normalize("time", "09:30:00", False) == "09:30:00.000000"
    assert bounds.normalize("time", "09:30:00.1234567", False) == "09:30:00.123456"
    assert bounds.normalize("time", "09:30:00.1234567", True) == "09:30:00.123457"
    assert bounds.normalize("timestamp", "2026-12-25 09:30:00", False) == "2026-12-25T09:30:00.000000"
    assert (
        bounds.normalize("timestamptz", "2026-12-25 10:20:00.123+09", False)
        == "2026-12-25T01:20:00.123000Z"
    )
    assert (
        bounds.normalize("timestamptz", "2026-12-25T10:20:00.1234567+09:00", True)
        == "2026-12-25T01:20:00.123457Z"
    )
    assert bounds.normalize("float", "NaN", False) is None
    assert bounds.normalize("double", "inf", True) is None
    assert bounds.normalize("double", "-0.0", False) == "0.0"


def test_bounds_decimal_encoding_and_normalization() -> None:
    assert bounds.bound_to_bytes("decimal(9,2)", "1.27", False) == bytes([0x7F])
    assert bounds.bound_to_bytes("decimal(9,2)", "1.28", False) == bytes([0x00, 0x80])
    assert bounds.bound_to_bytes("decimal(9,2)", "-1.28", False) == bytes([0x80])
    assert bounds.bound_to_bytes("decimal(9,2)", "-1.29", False) == bytes([0xFF, 0x7F])
    assert bounds.bound_to_bytes("decimal(9,2)", "0.00", False) == bytes([0x00])

    most = "9" * 28 + "." + "9" * 10
    unscaled = 10**38 - 1
    assert bounds.bound_to_bytes("decimal(38,10)", most, False) == unscaled.to_bytes(
        16, "big", signed=True
    )
    least = f"-{most}"
    assert bounds.bound_to_bytes("decimal(38,10)", least, False) == (-unscaled).to_bytes(
        16, "big", signed=True
    )

    for kind, raw, expected in [
        ("decimal(9,2)", "-0.5", "-0.50"),
        ("decimal(9,2)", "12", "12.00"),
        ("decimal(9,2)", "1.2300", "1.23"),
        ("decimal(3,0)", "999", "999"),
        ("decimal(2,2)", ".25", "0.25"),
        ("decimal(38,10)", least, least),
        ("decimal(9,2)", "1.234", None),
        ("decimal(3,0)", "1000", None),
        ("decimal(9,2)", "1e3", None),
        ("decimal(9,2)", "", None),
    ]:
        assert bounds.normalize(kind, raw, False) == expected, raw


def test_bounds_restore_metrics_and_iceberg_roundtrip() -> None:
    lower_bytes = {
        11: struct.pack("<q", -1),
        9: struct.pack("<q", -(1 << 63)),
        4: struct.pack("<d", -0.0),
        5: b'a"b',
        7: (-1).to_bytes(1, "big", signed=True),
    }
    upper_bytes = {
        2: struct.pack("<i", -1),
        6: struct.pack("<q", 1),
        10: struct.pack("<q", 1),
        9: struct.pack("<q", (1 << 63) - 1),
    }
    field_types = {
        2: "date",
        4: "double",
        5: "string",
        6: "time",
        7: "decimal(20,20)",
        9: "long",
        10: "timestamp",
        11: "timestamptz",
    }
    file_entry = {
        "lower_bounds": lower_bytes,
        "upper_bounds": upper_bytes,
        "null_value_counts": {9: 0, 6: 12},
    }
    obj: dict[str, typing.Any] = {}
    bounds.restore_metrics(file_entry, obj, field_types)
    assert obj["lower"] == {
        "4": "0.0",
        "5": 'a"b',
        "7": "-0.00000000000000000001",
        "9": "-9223372036854775808",
        "11": "1969-12-31T23:59:59.999999Z",
    }
    assert list(obj["lower"].keys()) == ["4", "5", "7", "9", "11"]
    assert obj["upper"] == {
        "2": "1969-12-31",
        "6": "00:00:00.000001",
        "9": "9223372036854775807",
        "10": "1970-01-01T00:00:00.000001",
    }
    assert obj["nulls"] == {"6": 12, "9": 0}
    assert bounds.bound_text(bounds.Datum("float", float("nan"))) is None
    assert bounds.bound_text(bounds.Datum("double", float("inf"))) is None
    # Zero float/double widening: lower -> -0.0, upper -> +0.0
    assert bounds.bound_to_bytes("double", "0.0", False) == struct.pack("<d", -0.0)
    assert bounds.bound_to_bytes("double", "0.0", True) == struct.pack("<d", 0.0)


def test_bounds_parquet_stats_decimals_and_ducklake_by_id(tmp_path: Path) -> None:
    p = tmp_path / "t.parquet"
    con = duckdb.connect()
    con.execute(
        f"""COPY (
                SELECT 1.5::DECIMAL(9, 2) AS a, 150::INTEGER AS b,
                       -1.5::DECIMAL(38, 2) AS c
            ) TO {sql_string(str(p))} (FORMAT parquet, FIELD_IDS {{a: 1, b: 2, c: 3}})"""
    )
    con.close()

    fields_ok = [
        {"fdl:id": 1, "name": "a", "fdl:type": "decimal(9,2)"},
        {"fdl:id": 2, "name": "b", "fdl:type": "int"},
        {"fdl:id": 3, "name": "c", "fdl:type": "decimal(38,2)"},
    ]
    st = bounds.parquet_stats(p, fields_ok)
    assert st.rows == 1
    assert st.lower == {"1": "1.50", "2": "150", "3": "-1.50"}
    assert st.upper == st.lower

    fields_mismatch = [
        {"fdl:id": 1, "name": "a", "fdl:type": "decimal(9,3)"},
        {"fdl:id": 2, "name": "b", "fdl:type": "decimal(9,2)"},
        {"fdl:id": 3, "name": "c", "fdl:type": "decimal(38,2)"},
    ]
    st2 = bounds.parquet_stats(p, fields_mismatch)
    assert st2.lower == {"3": "-1.50"}

    # ducklake_stats matches by field ID even when logical column name changed
    renamed_fields = [
        {"fdl:id": 1, "name": "renamed_a", "fdl:type": "decimal(9,2)"},
        {"fdl:id": 3, "name": "renamed_c", "fdl:type": "decimal(38,2)"},
    ]
    st3 = bounds.ducklake_stats(p, renamed_fields)
    assert st3.lower == {"1": "1.50", "3": "-1.50"}


# ---------------------------------------------------------------------------
# geometry.py
# ---------------------------------------------------------------------------


def test_geometry_crs_name() -> None:
    assert geometry.crs_name(None) == "OGC:CRS84"
    assert geometry.crs_name("EPSG:4612") == "EPSG:4612"
    proj = (
        '{"datum":{"id":{"authority":"EPSG","code":2}},'
        '"id":{"authority":"EPSG","code":4612}}'
    )
    assert geometry.crs_name(proj) == "EPSG:4612"
    assert geometry.crs_name('{"id":{"authority":"OGC","code":"CRS84"}}') == "OGC:CRS84"
    for invalid in ("{}", "unknown", "EPSG:1)", "{"):
        with pytest.raises(FdlError):
            geometry.crs_name(invalid)


def test_geometry_resolve_and_patch_manifest(tmp_path: Path) -> None:
    store = LocalStore(tmp_path)
    pq_path = tmp_path / "data" / "shapes.parquet"
    pq_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect()
    con.execute(
        f"""COPY (
                SELECT 1 AS id, 'POINT(139.7 35.6)'::GEOMETRY AS geom
            ) TO {sql_string(str(pq_path))}
            (FORMAT parquet, FIELD_IDS {{id: 1, geom: 2}}, GEOPARQUET_VERSION 'BOTH')"""
    )
    con.close()

    iceberg_schema = {
        "type": "struct",
        "schema-id": 0,
        "fields": [
            {"id": 1, "name": "id", "required": False, "type": "int"},
            {"id": 2, "name": "geom", "required": False, "type": "binary"},
        ],
    }
    resource = {
        "name": "main.shapes",
        "schema": {
            "fields": [
                {"name": "id", "fdl:id": 1, "fdl:type": "int"},
                {"name": "geom", "fdl:id": 2, "fdl:type": "geometry"},
            ]
        },
    }
    df = DataFile(
        file=StoredFile(path="data/shapes.parquet", bytes=pq_path.stat().st_size),
        rows=1,
    )
    resolved = geometry.Geometry.resolve(iceberg_schema, resource, lambda _: store, [df])
    meta: dict[str, typing.Any] = {"schemas": [{}], "last-column-id": 0}
    resolved.apply(meta, 2)
    assert meta["schemas"][0]["fields"][1]["type"] == "geometry(OGC:CRS84)"
    assert meta["last-column-id"] == 2

    # Empty files table defaults to OGC:CRS84
    empty_resolved = geometry.Geometry.resolve(iceberg_schema, resource, lambda _: store, [])
    assert empty_resolved.schema["fields"][1]["type"] == "geometry(OGC:CRS84)"

    # Patch Avro manifest header schema while keeping records intact
    avro_path = tmp_path / "manifest.avro"
    record_schema = fastavro.parse_schema(
        {
            "type": "record",
            "name": "manifest_entry",
            "fields": [{"name": "status", "type": "int"}],
        }
    )
    with avro_path.open("wb") as f:
        fastavro.writer(
            f,
            record_schema,
            [{"status": 1}],
            metadata={"schema": json.dumps(iceberg_schema)},
        )
    new_len = resolved.patch_manifest(avro_path)
    assert new_len == avro_path.stat().st_size
    with avro_path.open("rb") as f:
        reader = fastavro.reader(f)
        patched_schema = json.loads(reader.metadata["schema"])
        records = list(reader)
    assert patched_schema["fields"][1]["type"] == "geometry(OGC:CRS84)"
    assert records == [{"status": 1}]


# ---------------------------------------------------------------------------
# ducklake.py
# ---------------------------------------------------------------------------


def _create_mock_ducklake_catalog(tmp_path: Path) -> Path:
    cat_path = tmp_path / "catalog.ducklake"
    data_dir = tmp_path / "tables" / "main" / "items"
    data_dir.mkdir(parents=True, exist_ok=True)
    pq_file = data_dir / "part0.parquet"
    del_file = data_dir / "del0.parquet"

    con = duckdb.connect()
    con.execute(
        f"""COPY (
                SELECT 1::INTEGER AS id, 12.34::DECIMAL(38,2) AS big_dec
            ) TO {sql_string(str(pq_file))} (FORMAT parquet, FIELD_IDS {{id: 1, big_dec: 2}})"""
    )
    con.execute(
        f"""COPY (
                SELECT 5::BIGINT AS pos UNION ALL SELECT 2::BIGINT AS pos UNION ALL SELECT 2::BIGINT AS pos
            ) TO {sql_string(str(del_file))} (FORMAT parquet)"""
    )
    con.close()

    cat = duckdb.connect(str(cat_path))
    cat.execute("CREATE TABLE ducklake_snapshot (snapshot_id BIGINT)")
    cat.execute("INSERT INTO ducklake_snapshot VALUES (1)")
    cat.execute("CREATE TABLE ducklake_metadata (key VARCHAR, value VARCHAR, scope VARCHAR)")
    cat.execute("INSERT INTO ducklake_metadata VALUES ('data_path', '/lake/', NULL)")
    cat.execute(
        """CREATE TABLE ducklake_schema (
               schema_id BIGINT, schema_name VARCHAR, path VARCHAR, path_is_relative BOOLEAN,
               begin_snapshot BIGINT, end_snapshot BIGINT
           )"""
    )
    cat.execute("INSERT INTO ducklake_schema VALUES (1, 'main', 'main/', true, 1, NULL)")
    cat.execute(
        """CREATE TABLE ducklake_table (
               table_id BIGINT, schema_id BIGINT, table_name VARCHAR, path VARCHAR, path_is_relative BOOLEAN,
               begin_snapshot BIGINT, end_snapshot BIGINT
           )"""
    )
    cat.execute("INSERT INTO ducklake_table VALUES (10, 1, 'items', 'items/', true, 1, NULL)")
    cat.execute(
        """CREATE TABLE ducklake_view (
               view_id BIGINT, schema_id BIGINT, view_name VARCHAR,
               begin_snapshot BIGINT, end_snapshot BIGINT
           )"""
    )
    cat.execute(
        """CREATE TABLE ducklake_column (
               table_id BIGINT, column_id BIGINT, column_name VARCHAR, column_type VARCHAR,
               parent_column BIGINT, column_order BIGINT, initial_default VARCHAR,
               begin_snapshot BIGINT, end_snapshot BIGINT
           )"""
    )
    cat.execute(
        """INSERT INTO ducklake_column VALUES
           (10, 1, 'id', 'int32', NULL, 1, NULL, 1, NULL),
           (10, 2, 'big_dec', 'decimal(38,2)', NULL, 2, NULL, 1, NULL),
           (10, 3, 'tags', 'list', NULL, 3, NULL, 1, NULL),
           (10, 4, 'element', 'varchar', 3, 4, NULL, 1, NULL)"""
    )
    cat.execute(
        """CREATE TABLE ducklake_data_file (
               data_file_id BIGINT, table_id BIGINT, path VARCHAR, path_is_relative BOOLEAN,
               record_count BIGINT, file_size_bytes BIGINT, file_order BIGINT,
               begin_snapshot BIGINT, end_snapshot BIGINT
           )"""
    )
    cat.execute(
        "INSERT INTO ducklake_data_file VALUES (100, 10, 'part0.parquet', true, 1, ?, 1, 1, NULL)",
        [pq_file.stat().st_size],
    )
    cat.execute(
        """CREATE TABLE ducklake_delete_file (
               data_file_id BIGINT, table_id BIGINT, path VARCHAR, path_is_relative BOOLEAN,
               delete_count BIGINT, file_size_bytes BIGINT,
               begin_snapshot BIGINT, end_snapshot BIGINT
           )"""
    )
    cat.execute(
        "INSERT INTO ducklake_delete_file VALUES (100, 10, 'del0.parquet', true, 2, ?, 1, NULL)",
        [del_file.stat().st_size],
    )
    cat.execute(
        """CREATE TABLE ducklake_file_column_stats (
               data_file_id BIGINT, table_id BIGINT, column_id BIGINT,
               min_value VARCHAR, max_value VARCHAR, contains_nan BOOLEAN,
               value_count BIGINT, null_count BIGINT
           )"""
    )
    cat.execute(
        """INSERT INTO ducklake_file_column_stats VALUES
           (100, 10, 1, '1', '1', false, 1, 0),
           (100, 10, 2, '0.00', '0.00', false, 1, 0)"""
    )
    cat.execute(
        "CREATE TABLE ducklake_inlined_data_tables (table_id BIGINT, table_name VARCHAR)"
    )
    cat.close()
    return cat_path


def test_catalog_batches_preserve_tables_and_exclude_expired_files(tmp_path: Path) -> None:
    path = _create_mock_ducklake_catalog(tmp_path)
    with duckdb.connect(str(path)) as db:
        db.execute("""INSERT INTO ducklake_table
            SELECT i, 1, 't' || i, 't' || i || '/', true, 1, NULL FROM range(20, 55) t(i)""")
        db.execute("""INSERT INTO ducklake_column
            SELECT i, 1, 'id', 'int32', NULL, 1, NULL, 1, NULL FROM range(20, 55) t(i)""")
        db.execute("""INSERT INTO ducklake_data_file
            SELECT i, i, 'live.parquet', true, 1, 10, 1, 1, NULL FROM range(20, 55) t(i)""")
        db.execute("""INSERT INTO ducklake_file_column_stats
            SELECT i, i, 1, i, i, false, 1, 0 FROM range(20, 55) t(i)""")
        db.execute("""INSERT INTO ducklake_data_file
            VALUES (500, 54, 'gone.parquet', true, 1, 10, 2, 0, 1)""")
        db.execute("""INSERT INTO ducklake_file_column_stats
            VALUES (500, 54, 1, '0', '0', false, 1, 0)""")
    scans: manifest.Tables = {}
    ducklake.merge(tmp_path, {"catalog": "catalog.ducklake"}, {}, scans)
    assert len(scans) == 36
    for i in range(20, 55):
        (entry,) = scans[f"main.t{i}"]
        assert entry.lower == entry.upper == {"1": str(i)}
        assert entry.file.path == f"tables/main/t{i}/live.parquet"


def test_ducklake_merge_and_positions(tmp_path: Path) -> None:
    _create_mock_ducklake_catalog(tmp_path)
    manifest_obj: dict[str, typing.Any] = {
        "resources": [
            {"name": "main.items", "title": "Items"},
            {"name": "main.extra", "type": "table", "path": ["extra.parquet"]},
        ]
    }
    scans: manifest.Tables = {}
    ducklake.merge(tmp_path, {"catalog": "catalog.ducklake"}, manifest_obj, scans)

    assert len(manifest_obj["resources"]) == 2
    items_res = manifest_obj["resources"][0]
    assert items_res["name"] == "main.items"
    assert items_res["title"] == "Items"
    assert items_res["fdl:lastColumnId"] == 4
    fields = items_res["schema"]["fields"]
    assert [f["name"] for f in fields] == ["id", "big_dec", "tags"]
    assert fields[2] == {
        "name": "tags",
        "fdl:id": 3,
        "type": "array",
        "fdl:type": "list",
        "fdl:element": {"fdl:id": 4, "fdl:type": "string"},
    }
    df = scans["main.items"][0]
    assert df.file.path == "tables/main/items/part0.parquet"
    assert df.lower == {"1": "1", "2": "12.34"}
    assert df.upper == {"1": "1", "2": "12.34"}
    assert df.nulls == {"1": 0, "2": 0}
    assert df.deletes is not None
    assert df.deletes.file.path == "tables/main/items/del0.parquet"

    assert ducklake.positions(tmp_path / df.deletes.file.path) == [2, 5]


# ---------------------------------------------------------------------------
# add.py
# ---------------------------------------------------------------------------


def test_add_parse_type_and_typed() -> None:
    node = add.parse_type("DECIMAL(10,2)")
    assert isinstance(node, add.PrimitiveTypeNode)
    assert node.iceberg_type == "decimal(10,2)"

    jnode = add.parse_type("JSON")
    assert isinstance(jnode, add.PrimitiveTypeNode)
    assert jnode.pkg_type == "any"
    assert jnode.iceberg_type == "string"
    assert jnode.sql_cast == "VARCHAR"

    assert add.parse_type("HUGEINT") is None

    snode = add.parse_type('STRUCT(a INTEGER, "b c" VARCHAR[])')
    assert isinstance(snode, add.StructTypeNode)
    assert len(snode.fields) == 2
    assert snode.fields[1][0] == "b c"

    mnode = add.parse_type("MAP(VARCHAR, INTEGER[])")
    assert isinstance(mnode, add.MapTypeNode)

    assert add.typed("code=string") == ("code", "VARCHAR")
    assert add.typed("amount=integer") == ("amount", "BIGINT")
    with pytest.raises(FdlError):
        add.typed("no_equals")


def test_add_imports_json_csv_encoding_and_remove(tmp_path: Path) -> None:
    project_mod.init_project(tmp_path, name="nested_test")
    proj = Project.open(tmp_path)

    # JSON with nested list & struct
    json_input = tmp_path / "items.json"
    json_input.write_text(
        '{"id": 1, "tags": ["a", "b"], "meta": {"k": 10}, "day": "2026-12-25"}\n'
        '{"id": 2, "tags": ["c"], "meta": {"k": 20}, "day": "2026-12-26"}\n',
        encoding="utf-8",
    )
    lines = add.add(proj, json_input)
    assert "main.items" in lines[0]
    src = proj.source()
    assert src["resources"] == []
    scans: manifest.Tables = {}
    ducklake.merge(tmp_path, {"catalog": ".fdl/metadata.db"}, src, scans)
    res = src["resources"][0]
    assert res["name"] == "main.items"
    info = bounds.parquet_stats(tmp_path / scans["main.items"][0].file.path, res["schema"]["fields"])
    assert info.rows == 2
    id_key = str(res["schema"]["fields"][0]["fdl:id"])
    assert info.lower[id_key] == "1"
    assert info.upper[id_key] == "2"

    # CSV with leading-zero code + Shift_JIS encoding
    sjis_csv = tmp_path / "codes.csv"
    sjis_csv.write_bytes("code,label\n01,東京\n02,大阪\n".encode("shift_jis"))
    lines2 = add.add(proj, sjis_csv, encoding="shift_jis")
    assert "main.codes" in lines2[0]
    src2 = proj.source()
    ducklake.merge(tmp_path, {"catalog": ".fdl/metadata.db"}, src2, scans)
    codes_res = next(r for r in src2["resources"] if r["name"] == "main.codes")
    assert codes_res["schema"]["fields"][0]["type"] == "string"

    # Remove table
    removed = add.remove(proj, "codes")
    assert removed == "main.codes"
    with pytest.raises(FdlError):
        add.remove(proj, "codes")


# ---------------------------------------------------------------------------
# keys.py
# ---------------------------------------------------------------------------


def _pair_tables() -> list[dict[str, typing.Any]]:
    return [
        {
            "name": "child",
            "type": "table",
            "schema": {
                "fields": [{"name": "x"}, {"name": "y"}],
                "foreignKeys": [
                    {
                        "fields": ["x", "y"],
                        "reference": {"resource": "parent", "fields": ["b", "a"]},
                    }
                ],
            },
        },
        {
            "name": "parent",
            "type": "table",
            "schema": {
                "fields": [{"name": "a"}, {"name": "b"}],
                "uniqueKeys": [["a", "b"]],
            },
        },
    ]


def test_keys_marking_and_reuse() -> None:
    tbl: dict[str, typing.Any] = {}
    for kind in (keys.FOREIGN, keys.PRIMARY, keys.UNIQUE, keys.UNIQUE):
        keys.mark(tbl, kind, True)
    assert tbl[UNCHECKED] == list(keys.KINDS)
    keys.mark(tbl, keys.UNIQUE, False)
    assert tbl[UNCHECKED] == [keys.PRIMARY, keys.FOREIGN]
    keys.mark(tbl, keys.FOREIGN, False)
    keys.mark(tbl, keys.PRIMARY, False)
    assert UNCHECKED not in tbl

    previous = _pair_tables()
    assert not keys.reusable(previous, previous, previous[0], keys.FOREIGN)
    previous[0][UNCHECKED] = [keys.PRIMARY]
    assert not keys.reusable(previous, previous, previous[0], keys.FOREIGN)
    for t in previous:
        t[UNCHECKED] = []

    current = copy.deepcopy(previous)
    assert keys.reusable(current, previous, current[0], keys.FOREIGN)
    fk = current[0]["schema"]["foreignKeys"][0]
    fk["fields"] = ["y", "x"]
    fk["reference"]["fields"] = ["a", "b"]
    assert keys.reusable(current, previous, current[0], keys.FOREIGN)
    fk["fields"] = ["x", "y"]
    assert not keys.reusable(current, previous, current[0], keys.FOREIGN)


def test_keys_nullable_composite_and_cycles(tmp_path: Path) -> None:
    proj = Project(tmp_path)
    sources = profile.Sources(proj)
    sources.set_tables(
        {
            name: [DataFile(file=StoredFile(path=f"{name}.parquet"))]
            for name in ("child", "parent", "a", "b")
        }
    )
    db = duckdb.connect()
    profile.load(db, "parquet")

    def write_pq(name: str, sql: str) -> None:
        path = tmp_path / f"{name}.parquet"
        db.execute(f"COPY ({sql}) TO {sql_string(str(path))} (FORMAT PARQUET)")

    tables = _pair_tables()
    write_pq("child", "SELECT * FROM (VALUES (2,1),(3,NULL),(NULL,4)) t(x,y)")
    keys.check(tables, None, sources)
    assert tables[0][UNCHECKED] == [keys.FOREIGN]
    assert tables[1][UNCHECKED] == [keys.UNIQUE]

    prev = Snapshot(descriptor={"resources": copy.deepcopy(tables)}, tables=copy.deepcopy(sources.tables))
    write_pq("parent", "SELECT * FROM (VALUES (1,2),(1,NULL),(1,NULL)) t(a,b)")
    keys.check(tables, prev, sources)
    assert all(r[UNCHECKED] == [] for r in tables)

    prev = Snapshot(descriptor={"resources": copy.deepcopy(tables)}, tables=copy.deepcopy(sources.tables))
    write_pq("changed", "SELECT * FROM (VALUES (1,3)) t(a,b)")
    sources.tables["parent"][0].file.path = "changed.parquet"
    with pytest.raises(FdlError, match=r"child: foreign key \(x, y\) -> parent \(b, a\) unmatched rows: 1"):
        keys.check(tables, prev, sources)

    write_pq("duplicate", "SELECT * FROM (VALUES (1,2),(1,2)) t(a,b)")
    sources.tables["parent"][0].file.path = "duplicate.parquet"
    with pytest.raises(FdlError, match=r"\(a, b\) repeat, in 2 rows"):
        keys.check(tables, None, sources)

    # Cycles and self-references
    cycle_tables: list[dict[str, typing.Any]] = []
    for name, other in (("a", "b"), ("b", "a")):
        write_pq(name, "SELECT 1 AS id, 1 AS parent_id")
        cycle_tables.append(
            {
                "name": name,
                "type": "table",
                "schema": {
                    "primaryKey": ["id"],
                    "fields": [{"name": "id"}, {"name": "parent_id"}],
                    "foreignKeys": [
                        {"fields": ["parent_id"], "reference": {"fields": ["id"]}},
                        {
                            "fields": ["parent_id"],
                            "reference": {"resource": other, "fields": ["id"]},
                        },
                    ],
                },
            }
        )
    keys.check(cycle_tables, None, sources)
    assert all(r[UNCHECKED] == [] for r in cycle_tables)
    db.close()


# ---------------------------------------------------------------------------
# profile.py
# ---------------------------------------------------------------------------


def test_profile_attach_and_reuse(tmp_path: Path) -> None:
    proj = Project(tmp_path)
    pq_path = tmp_path / "metrics.parquet"
    db = duckdb.connect()
    db.execute(
        f"""COPY (
                SELECT 1::INTEGER AS n, 'a'::VARCHAR AS s, true AS flag, DATE '2026-01-01' AS d
                UNION ALL
                SELECT 2::INTEGER AS n, 'b'::VARCHAR AS s, false AS flag, DATE '2026-01-11' AS d
                UNION ALL
                SELECT NULL::INTEGER AS n, 'a'::VARCHAR AS s, NULL AS flag, NULL AS d
            ) TO {sql_string(str(pq_path))} (FORMAT PARQUET)"""
    )
    db.close()

    resources: list[dict[str, typing.Any]] = [
        {
            "name": "main.metrics",
            "type": "table",
            "schema": {
                "fields": [
                    {"name": "n", "type": "integer", "fdl:type": "int"},
                    {"name": "s", "type": "string", "fdl:type": "string"},
                    {"name": "flag", "type": "boolean", "fdl:type": "boolean"},
                    {"name": "d", "type": "date", "fdl:type": "date"},
                ]
            },
        }
    ]
    sources = profile.Sources(proj)
    sources.set_tables({"main.metrics": [DataFile(file=StoredFile(path="metrics.parquet"))]})

    profile.attach(proj, resources, None, sources)
    ref = resources[0][manifest.PROFILE]
    assert ref["path"].startswith("profiles/")
    prof_file = profile.local(proj, ref["path"])
    assert prof_file.is_file()
    prof = json.loads(prof_file.read_text(encoding="utf-8"))
    assert prof["rows"] == 3
    assert len(prof["head"]) == 3
    cols = {c["name"]: c for c in prof["columns"]}
    assert cols["n"]["null_count"] == 1
    assert cols["n"]["min"] == 1.0
    assert cols["n"]["max"] == 2.0
    assert len(cols["n"]["histogram"]) == 2
    assert cols["s"]["distinct_count"] == 2
    assert cols["s"]["values"][0] == {"value": "a", "count": 2}
    assert cols["flag"]["true_count"] == 1
    assert cols["flag"]["false_count"] == 1
    assert cols["d"]["span_days"] == 10

    # Unchanged parent reuses profile without re-reading
    parent = Snapshot(
        descriptor={"resources": copy.deepcopy(resources)},
        tables=copy.deepcopy(sources.tables),
    )
    next_resources = copy.deepcopy(resources)
    next_resources[0].pop(manifest.PROFILE)
    profile.attach(proj, next_resources, parent, sources)
    assert next_resources[0][manifest.PROFILE] == ref

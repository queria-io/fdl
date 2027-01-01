"""Check actual Iceberg Avro bytes, independently of FDL's bound encoders."""
import json
import os
from pathlib import Path
import struct
import subprocess
import sys

import duckdb
import fastavro
import pytest

from fdl import bounds, geometry
from fdl.errors import FdlError


def test_iceberg_metrics(tmp_path):
    def run(*args):
        return subprocess.run(
            [str(Path(sys.executable).with_name("fdl")), *args], cwd=tmp_path,
            env=dict(os.environ, FDL_AUTHOR_NAME="Test"), text=True,
            check=True, stdout=subprocess.PIPE,
        ).stdout.strip()

    run("init", "--name", "metrics")
    path = tmp_path / "mixed.parquet"
    with duckdb.connect() as db:
        db.execute("""COPY (SELECT
            false AS flag, -2::INTEGER AS i, 9007199254740993::BIGINT AS big,
            -1.25::FLOAT AS f, 1.0000000000000002::DOUBLE AS d,
            '京都' AS txt, DATE '1969-12-31' AS dt, TIME '00:00:01.000001' AS tm,
            TIMESTAMP '1969-12-31 23:59:59.999999' AS ts,
            TIMESTAMPTZ '1970-01-01 09:00:00.000001+09' AS tz,
            -1.23::DECIMAL(9,2) AS n, 99999999999999.1234::DECIMAL(18,4) AS m,
            -123456789012345678901234567890.12345678::DECIMAL(38,8) AS w,
            from_hex('00ff') AS bin, 'dfe3b923-0000-4567-89ab-000000000001'::UUID AS uid,
            'POINT(1 2)'::GEOMETRY AS pt, [1,2] AS items, {'x': 1} AS obj,
            map(['k'],[42]) AS pairs, NULL::INTEGER AS missing
        UNION ALL SELECT """ + ",".join(["NULL"] * 20) + """)
        TO ? (FORMAT PARQUET, GEOPARQUET_VERSION 'BOTH')""", [str(path)])
    run("table", "add", str(path))
    cid = run("commit", "-m", "types")
    folder = next((tmp_path / ".fdl/commits" / cid / "catalog").glob("*/metadata"))
    meta = json.loads((folder / "v1.metadata.json").read_text())
    fields = {f["id"]: f for f in meta["schemas"][0]["fields"]}
    assert len(fields) == 20
    assert next(f["type"] for f in fields.values() if f["name"] == "pt") == "geometry(OGC:CRS84)"
    with (folder / "data.avro").open("rb") as stream:
        data = next(fastavro.reader(stream))["data_file"]

    def metrics(key):
        return {fields[x["key"]]["name"]: x["value"] for x in data[key]}

    expected = {
        "flag": bytes([0]), "i": struct.pack("<i", -2), "big": struct.pack("<q", 9007199254740993),
        "f": struct.pack("<f", -1.25), "d": struct.pack("<d", 1.0000000000000002),
        "txt": "京都".encode(), "dt": struct.pack("<i", -1), "tm": struct.pack("<q", 1000001),
        "ts": struct.pack("<q", -1), "tz": struct.pack("<q", 1),
        "n": bytes([133]), "m": (999999999999991234).to_bytes(8, "big", signed=True),
        "w": (-12345678901234567890123456789012345678).to_bytes(16, "big", signed=True),
    }
    assert data["record_count"] == 2
    assert metrics("lower_bounds") == expected
    assert metrics("upper_bounds") == expected
    counts = {k: 1 for k in [*expected, "pt", "uid", "bin"]}
    assert metrics("null_value_counts") == dict(counts, missing=2)


def test_groups_and_time_rounding(tmp_path):
    path = tmp_path / "groups.parquet"
    with duckdb.connect() as db:
        db.execute("""COPY (SELECT [i] AS nested, i::DECIMAL(38,2) AS amount,
            make_timestamp_ns(i) AS stamp, CASE WHEN i=1 THEN 'Infinity'::DOUBLE ELSE i END AS inf
            FROM range(-2050,2051) t(i)) TO ? (FORMAT PARQUET, ROW_GROUP_SIZE 2048,
            FIELD_IDS 'auto')""", [str(path)])
    fields = [{"name": name, "fdl:id": i, "fdl:type": kind} for i, (name, kind) in enumerate(
        [("nested","list"), ("amount","decimal(38,2)"), ("stamp","timestamp"), ("inf","double")])]
    stats = bounds.parquet_stats(path, fields)
    assert stats.lower == {"1": "-2050.00", "2": "1969-12-31T23:59:59.999997"}
    assert stats.upper == {"1": "2050.00", "2": "1970-01-01T00:00:00.000003"}


@pytest.mark.parametrize("mode", ["NONE", "BOTH", "V1"])
def test_crs_annotation(tmp_path, mode):
    path = tmp_path / "crs.parquet"
    with duckdb.connect() as db:
        db.execute("LOAD spatial")
        db.execute(f"""COPY (SELECT ST_Point(1,2)::GEOMETRY('EPSG:3857') AS geom)
            TO ? (FORMAT PARQUET, FIELD_IDS {{geom: 9}}, GEOPARQUET_VERSION '{mode}')""", [str(path)])
    data = path.read_bytes()
    footer = data[-8-int.from_bytes(data[-8:-4], "little"):-8]
    if mode == "V1":
        with pytest.raises(FdlError, match="annotation"):
            geometry._decode_geometry_fields(footer, "crs", {9})
    else:
        assert geometry._decode_geometry_fields(footer, "crs", {9}) == {9: "geometry(EPSG:3857)"}


def test_converted_input_types(tmp_path):
    """Source types mapped onto Iceberg int, long, string and timestamp."""
    path = tmp_path / "converted.parquet"
    with duckdb.connect() as db:
        db.execute("""COPY (SELECT (-128)::TINYINT AS a, (-32768)::SMALLINT AS b,
            255::UTINYINT AS c, 65535::USMALLINT AS d, 4294967295::UINTEGER AS e,
            TIMESTAMP_S '1970-01-01 00:00:01' AS s,
            TIMESTAMP_MS '1970-01-01 00:00:01.123' AS ms,
            '{"a":1}'::JSON AS j)
            TO ? (FORMAT PARQUET)""", [str(path)])
    kinds = ["int", "int", "int", "int", "long", "timestamp", "timestamp", "string"]
    fields = [{"name": n, "fdl:id": i, "fdl:type": k}
              for i, (n, k) in enumerate(zip(["a","b","c","d","e","s","ms","j"], kinds))]
    stats = bounds.parquet_stats(path, fields)
    assert stats.lower == stats.upper == {
        "0": "-128", "1": "-32768", "2": "255", "3": "65535", "4": "4294967295",
        "5": "1970-01-01T00:00:01.000000", "6": "1970-01-01T00:00:01.123000", "7": '{"a":1}',
    }


def test_file_info_reader_is_lazy_and_closes_on_failure(tmp_path, monkeypatch):
    from fdl import add, parquet

    files = [tmp_path / f"{n}.parquet" for n in (1, 2)]
    with duckdb.connect() as db:
        for n, path in enumerate(files, start=1):
            db.execute(f"COPY (FROM range({n})) TO ? (FORMAT PARQUET)", [str(path)])
    expected = [add.file_info(p, []) for p in files]
    opened = []
    original = parquet.open_reader

    def track():
        opened.append(original())
        return opened[-1]

    monkeypatch.setattr(parquet, "open_reader", track)
    with add.file_info_reader():
        pass
    assert not opened
    with pytest.raises(FdlError, match="missing"):
        with add.file_info_reader() as read:
            assert [read(p, []) for p in files] == expected
            read(tmp_path / "missing.parquet", [])
    assert len(opened) == 1
    with pytest.raises(duckdb.ConnectionException):
        opened[0].execute("SELECT 1")

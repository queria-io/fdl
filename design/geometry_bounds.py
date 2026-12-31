"""Show why FDL writes no bounds for geometry columns (decision #70).

DuckDB 1.5 finds no rows for `g = <point>` once the Iceberg manifest has the
bounds of the column. Run with `fdl` on PATH and port 8000 free:

    uv run --with 'duckdb==1.5.5' --with fastavro design/geometry_bounds.py
"""

import glob
import os
import struct
import subprocess
import tempfile
import time

import duckdb
import fastavro

LOAD = "".join(f"INSTALL {name}; LOAD {name}; " for name in ("spatial", "iceberg", "httpfs"))


def rewrite(path, change):
    with open(path, "rb") as file:
        reader = fastavro.reader(file)
        rows, schema = list(reader), reader.writer_schema
        meta = {k: v for k, v in reader.metadata.items() if not k.startswith("avro.")}
    change(rows)
    with open(path, "wb") as file:
        fastavro.writer(file, schema, rows, metadata=meta)


def add_bounds(rows):
    # The table has one column, with field ID 1, and one point.
    point = [{"key": 1, "value": struct.pack("<dd", 100, 30)}]
    rows[0]["data_file"].update(lower_bounds=point, upper_bounds=point)


def count(metadata, where):
    db = duckdb.connect()
    db.sql(LOAD)
    sql = f"SELECT count(*) FROM iceberg_scan('http://localhost:8000/{metadata}') WHERE {where}"
    return db.execute(sql).fetchone()[0]


os.chdir(tempfile.mkdtemp())
db = duckdb.connect()
db.sql(LOAD)
db.sql("COPY (SELECT ST_Point(100, 30) AS g) TO 'p.parquet'")
for command in ("init", "table add p.parquet", "host add", "commit", "push"):
    subprocess.run(["fdl", *command.split()], check=True, stdout=subprocess.DEVNULL)
server = subprocess.Popen(["fdl", "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
try:
    time.sleep(2)
    (folder,) = glob.glob("catalog/*/main.p/metadata", root_dir="site")
    print("DuckDB", duckdb.__version__)
    for label in ("without bounds", "with bounds"):
        if label == "with bounds":
            data = f"site/{folder}/data.avro"
            rewrite(data, add_bounds)
            size = os.path.getsize(data)
            rewrite(f"site/{folder}/snap-1.avro", lambda rows: rows[0].update(manifest_length=size))
        for where in ("g = ST_Point(100, 30)", "ST_Intersects(g, ST_Point(100, 30))"):
            rows = count(f"{folder}/v1.metadata.json", where)
            print(f"{label}: {where}: {rows} row(s), expected 1")
finally:
    server.terminate()

"""Bidirectional interoperability tests between Rust FDL CLI (0.51.0) and Python FDL CLI.

Set `FDL_RUST_BIN=/path/to/rust/fdl` to execute these tests.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

import duckdb
import pytest

PY_FDL = str(Path(sys.executable).with_name("fdl"))
RS_FDL = os.environ.get("FDL_RUST_BIN", "")

pytestmark = pytest.mark.skipif(
    not RS_FDL or not Path(RS_FDL).is_file(),
    reason="set FDL_RUST_BIN to a Rust fdl binary to run bidirectional interop tests",
)


def _run(binary: str, cwd: Path, *args: str) -> str:
    env = dict(os.environ, FDL_AUTHOR_NAME="Test")
    return subprocess.check_output(
        [binary, *args], cwd=cwd, env=env, encoding="utf-8", timeout=90
    ).strip()


def test_python_to_rust_full_lifecycle(tmp_path: Path) -> None:
    work, site = tmp_path / "project", tmp_path / "site"
    work.mkdir()
    site.mkdir()

    _run(PY_FDL, work, "init", "--name", "interop")
    _run(PY_FDL, work, "host", "add", str(site), "--url", "https://example.org/interop/")
    dp = json.loads((work / "datapackage.json").read_text())
    _run(PY_FDL, work, "config", "ducklake", "metadata.db")
    dp["licenses"] = ["CC0-1.0"]
    (work / "datapackage.json").write_text(json.dumps(dp))

    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{work}/metadata.db' AS lake "
            f"(DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)"
        )
        db.execute("CREATE TABLE lake.main.items AS SELECT * FROM (VALUES (1),(2),(3)) t(id)")
        db.execute("DELETE FROM lake.main.items WHERE id = 2")
        db.execute("DETACH lake")

    c1 = _run(PY_FDL, work, "commit", "-m", "v1 by python")
    _run(PY_FDL, work, "publish", c1)

    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{work}/metadata.db' AS lake "
            f"(DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)"
        )
        db.execute("DELETE FROM lake.main.items WHERE id = 3")
        db.execute("DETACH lake")

    c2 = _run(PY_FDL, work, "commit", "-m", "v2 by python")
    _run(PY_FDL, work, "publish", c2)

    # Rust reads its writer settings from the source package. Only adapt the
    # checkout when switching CLIs. Leave the published descriptors untouched.
    dp["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    (work / "datapackage.json").write_text(json.dumps(dp))
    _run(RS_FDL, work, "host", "add", str(site), "--url", "https://example.org/interop/")
    assert "1.0.1" in _run(RS_FDL, work, "status")
    assert "1.0.1" in _run(RS_FDL, work, "log")
    assert "https://example.org/interop/rest" in _run(RS_FDL, work, "url")
    assert "2 to 1 rows" in _run(RS_FDL, work, "diff", "1.0.0", "1.0.1")
    assert "2 to 1 rows" in _run(RS_FDL, work, "diff", c1, c2)

    c3 = _run(RS_FDL, work, "restore", "1.0.0", "-m", "restored by rust")
    assert "1.0.2" in _run(RS_FDL, work, "publish", c3)
    assert "expire 1.0.0" in _run(RS_FDL, work, "expire", "1.0.0", "--yes")

    (site / "datapackage.json").unlink()
    assert "made the list of 3 versions again" in _run(RS_FDL, work, "repair")
    dp.pop("fdl:ducklake", None)
    dp.pop("fdl:publish", None)
    if "fdl:id" in dp:
        dp["id"] = dp.pop("fdl:id")
    (work / "datapackage.json").write_text(json.dumps(dp))
    assert "1.0.2" in _run(PY_FDL, work, "log")


def test_rust_to_python_continuation(tmp_path: Path) -> None:
    work, site = tmp_path / "project", tmp_path / "site"
    work.mkdir()
    site.mkdir()

    _run(RS_FDL, work, "init", "--name", "interop2")
    _run(RS_FDL, work, "host", "add", str(site), "--url", "https://example.org/interop2/")
    dp = json.loads((work / "datapackage.json").read_text())
    dp["fdl:ducklake"] = {"catalog": "metadata.db", "path": "tables/"}
    dp["licenses"] = ["CC0-1.0"]
    (work / "datapackage.json").write_text(json.dumps(dp))

    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{work}/metadata.db' AS lake "
            f"(DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)"
        )
        db.execute("CREATE TABLE lake.main.items AS SELECT * FROM (VALUES (1),(2),(3)) t(id)")
        db.execute("DELETE FROM lake.main.items WHERE id = 2")
        db.execute("DETACH lake")

    c1 = _run(RS_FDL, work, "commit", "-m", "v1 by rust")
    _run(RS_FDL, work, "publish", c1)

    orig_bytes = (site / f"datapackage-{c1}.json").read_bytes()
    rust_source = (work / "datapackage.json").read_bytes()
    dp.pop("fdl:ducklake", None)
    dp.pop("fdl:publish", None)
    if "fdl:id" in dp:
        dp["id"] = dp.pop("fdl:id")
    (work / "datapackage.json").write_text(json.dumps(dp))
    _run(PY_FDL, work, "host", "add", str(site), "--url", "https://example.org/interop2/")
    _run(PY_FDL, work, "config", "ducklake", "metadata.db", "--path", "tables/")
    # Python CLI repeats push & publish of Rust-published commit preserving exact bytes
    _run(PY_FDL, work, "push", c1)
    _run(PY_FDL, work, "publish", c1)
    assert (site / f"datapackage-{c1}.json").read_bytes() == orig_bytes

    # Python CLI commits and publishes v2 on top of Rust's v1
    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{work}/metadata.db' AS lake "
            f"(DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)"
        )
        db.execute("DELETE FROM lake.main.items WHERE id = 3")
        db.execute("DETACH lake")

    c2 = _run(PY_FDL, work, "commit", "-m", "v2 by python")
    assert "1.0.1" in _run(PY_FDL, work, "publish", c2)
    assert "2 to 1 rows" in _run(PY_FDL, work, "diff", "1.0.0", "1.0.1")
    (work / "datapackage.json").write_bytes(rust_source)
    assert "2 to 1 rows" in _run(RS_FDL, work, "diff", "1.0.0", "1.0.1")


def test_both_commands_publish_the_same_manifest(tmp_path: Path) -> None:
    published = []
    for name, binary in [("python", PY_FDL), ("rust", RS_FDL)]:
        base = tmp_path / name
        work = base / "project"
        if not published:
            work.mkdir(parents=True)
            _run(PY_FDL, work, "init", "--name", "same")
            source = json.loads((work / "datapackage.json").read_text(encoding="utf-8"))
            source.update(title="売上", licenses=["CC0-1.0"])
            (work / "datapackage.json").write_text(json.dumps(source), encoding="utf-8")
            (work / "sales.csv").write_text("id,price,large,whole\n1,0.5,1e21,2.0\n2,1e-7,-1e300,3.0\n", encoding="utf-8")
            _run(PY_FDL, work, "table", "add", "sales.csv")
            with duckdb.connect() as db:
                db.execute(
                    "COPY (SELECT unnest([-3.4e38, 1048576.25])::FLOAT AS f, 1125899906842624.25::DOUBLE AS d, unnest([0.000244140625, 1234567.25])::FLOAT AS h,"
                    f" '売'::VARCHAR AS s, 1.50::DECIMAL(5, 2) AS e) TO '{work}/kinds.parquet'"
                )
            _run(PY_FDL, work, "table", "add", "kinds.parquet")
            _run(PY_FDL, work, "host", "add", "../site", "--url", "https://example.org/same/")
            commit = _run(PY_FDL, work, "commit", "-m", "first")
            shutil.copytree(base, tmp_path / "rust")
        else:
            _run(RS_FDL, work, "host", "add", "../site", "--url", "https://example.org/same/")
        _run(binary, work, "push")
        published.append((base / "site" / f"datapackage-{commit}.json").read_bytes())
    assert published[0] == published[1]

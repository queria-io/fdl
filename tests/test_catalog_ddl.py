"""Writer-side diffs for views and macros, without public SQL descriptors."""

from pathlib import Path
import json
import os
import subprocess
import sys

import fdl
from fdl.project import Project, init_project


def run(root: Path, *args: str, ok: bool = True) -> str:
    result = subprocess.run(
        [str(Path(sys.executable).with_name("fdl")), *args], cwd=root, capture_output=True,
        env=dict(os.environ, FDL_AUTHOR_NAME="Tester"), encoding="utf-8", timeout=60,
    )
    assert (result.returncode == 0) == ok, result.stderr
    return result.stdout.strip() if ok else result.stderr


def test_catalog_only_changes_are_versioned(tmp_path: Path) -> None:
    root, site = tmp_path / "work", tmp_path / "site"
    init_project(root, "shop")
    site.mkdir()
    run(root, "host", "add", str(site))
    with fdl.connect(root) as db:
        db.execute("CREATE TABLE sales AS SELECT 42 AS price")
        db.execute("CREATE VIEW total AS SELECT sum(price) AS amount FROM sales")
        db.execute("CREATE MACRO scale(x, n:=2) AS x*n")
    first = run(root, "commit", "-m", "first")
    run(root, "publish", first)
    with fdl.connect(root) as db:
        db.execute("CREATE OR REPLACE VIEW total AS SELECT sum(price)+1 AS amount FROM sales")
    assert "main.total: view changed" in run(root, "status")
    second = run(root, "commit", "-m", "view only")
    assert "main.total: view changed" in run(root, "diff", first, second)
    run(root, "publish", second)
    assert "main.total: view changed" in run(root, "diff", "1.0.0", "1.0.1")

    with fdl.connect(root) as db:
        db.execute("CREATE OR REPLACE MACRO scale(x, n:=3) AS x*n")
    assert "main.scale: macro changed" in run(root, "status")
    assert "1.0.2" in run(root, "publish", "-m", "default only")
    assert "main.scale: macro changed" in run(root, "diff", "1.0.1", "1.0.2")
    assert "nothing to commit" in run(root, "commit")
    with fdl.connect(root) as db:
        db.execute("DROP VIEW total")
        db.execute("CREATE MACRO rows_of_shop() AS TABLE FROM sales")
    status = run(root, "status")
    assert "main.total: view removed" in status
    assert "main.rows_of_shop: macro added" in status
    assert "uncommitted" in run(root, "restore", "1.0.0", "-m", "rollback", ok=False)
    run(root, "publish", "-m", "table macro")
    run(root, "restore", "1.0.0", "-m", "rollback")
    with fdl.connect(root) as db:
        assert db.execute("SELECT scale(amount) FROM total").fetchone() == (84,)
    assert "nothing to commit" in run(root, "status")
    for path in site.glob("datapackage-*.json"):
        assert "scale" not in json.dumps(json.loads(path.read_bytes()))


def test_missing_or_damaged_catalog_does_not_hide_changes(tmp_path: Path) -> None:
    init_project(tmp_path, "shop")
    with fdl.connect(tmp_path) as db:
        db.execute("CREATE TABLE sales AS SELECT 42 AS price")
    first = run(tmp_path, "commit", "-m", "first")
    with fdl.connect(tmp_path) as db:
        db.execute("CREATE VIEW total AS SELECT sum(price) FROM sales")
    old = tmp_path / ".fdl" / "commits" / f"{first}.db"
    old.write_bytes(old.read_bytes() + b"extra")
    assert "SHA-256 mismatch" in run(tmp_path, "commit", ok=False)
    old.unlink()
    assert "cannot compare DuckLake definitions" in run(tmp_path, "status")
    assert "cannot compare DuckLake definitions" in run(tmp_path, "commit", ok=False)
    assert Project(tmp_path).head() == first

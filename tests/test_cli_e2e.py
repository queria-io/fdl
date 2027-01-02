"""End-to-end CLI tests covering lifecycle, catalog-only manifests, offline diff, restore, expire, repair, and command parsing."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

import duckdb
import pytest

FDL_BIN = str(Path(sys.executable).with_name("fdl"))


def run_fdl(cwd: Path, *args: str, env_extra: dict[str, str] | None = None, check: bool = True) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ, FDL_AUTHOR_NAME="Test Author")
    if env_extra:
        env.update(env_extra)
    return subprocess.run(
        [FDL_BIN, *args],
        cwd=cwd,
        env=env,
        capture_output=True,
        encoding="utf-8",
        check=check,
        timeout=60,
    )


def test_unknown_commands_use_the_parser(tmp_path: Path) -> None:
    help_text = run_fdl(tmp_path, "--help").stdout
    for command in ("table", "lock", "dep", "preview", "fetch", "unknown"):
        assert not any(line.lstrip().startswith(command + " ") for line in help_text.splitlines())
    for args in ("table add file.csv", "table remove sales", "lock", "lock --verify", "dep list", "preview", "fetch --pushed", "unknown --help"):
        res = run_fdl(tmp_path, *args.split(), check=False)
        assert res.returncode == 2
        assert "fdl [-h]" in res.stderr
    assert not list(tmp_path.iterdir())


def test_nested_help_without_project(tmp_path: Path) -> None:
    for command in ("add", "remove", "check", "ducklake fetch"):
        res = run_fdl(tmp_path, *command.split(), "--help")
        assert f"fdl {command} [-h]" in res.stdout


def test_full_lifecycle_table_add_offline_diff_restore_expire_repair(tmp_path: Path) -> None:
    work = tmp_path / "proj"
    site = tmp_path / "site"
    work.mkdir()
    site.mkdir()

    run_fdl(work, "init", "--name", "shop")
    run_fdl(work, "host", "add", str(site), "--url", "https://example.org/shop/")

    # Add license in datapackage.json
    dp = json.loads((work / "datapackage.json").read_text())
    dp["licenses"] = ["CC0-1.0"]
    (work / "datapackage.json").write_text(json.dumps(dp, indent=2))

    # Import CSV table
    csv1 = work / "sales.csv"
    csv1.write_text("id,amount\n1,100\n2,200\n", encoding="utf-8")
    run_fdl(work, "add", str(csv1))

    # Check descriptions
    chk = run_fdl(work, "check")
    assert "descriptions checked" in chk.stdout

    # Commit 1 (no fdl:files, no path on table)
    c1 = run_fdl(work, "commit", "-m", "initial").stdout.strip()
    local_dp1 = json.loads((work / ".fdl" / "commits" / c1 / "datapackage.json").read_text())
    tbl1 = next(r for r in local_dp1["resources"] if r.get("type") == "table")
    assert "fdl:files" not in tbl1
    assert "path" not in tbl1
    assert (work / ".fdl" / "commits" / c1 / "catalog" / "main.sales" / "metadata" / "v1.metadata.json").is_file()

    # Update CSV and commit 2 (still unpushed!)
    csv1.write_text("id,amount,note\n1,100,a\n2,200,b\n3,300,c\n", encoding="utf-8")
    run_fdl(work, "add", "--replace", str(csv1))
    c2 = run_fdl(work, "commit", "-m", "add note column").stdout.strip()

    # Offline diff between two unpushed local commits
    diff_out = run_fdl(work, "diff", c1, c2).stdout
    assert "minor  main.sales.note: column added" in diff_out
    assert "patch  main.sales: data changed, 2 to 3 rows" in diff_out

    # Push & publish c1 as 1.0.0
    run_fdl(work, "push", c1)
    pub1 = run_fdl(work, "publish", c1).stdout
    assert "published" in pub1 and "1.0.0" in pub1

    # Published manifest must also keep the fields that current readers use
    pub_dp1 = json.loads((site / f"datapackage-{c1}.json").read_text())
    pub_tbl1 = next(r for r in pub_dp1["resources"] if r.get("type") == "table")
    assert "path" not in pub_tbl1 and "fdl:files" not in pub_tbl1

    # Publish c2 as 1.1.0 (minor: column added)
    pub2 = run_fdl(work, "publish", c2).stdout
    assert "1.1.0" in pub2

    # Log & URL & Export
    log_out = run_fdl(work, "log").stdout
    assert "1.1.0" in log_out and "1.0.0" in log_out
    url_out = run_fdl(work, "url").stdout
    assert json.loads(url_out) == {
        "version": "1.1.0", "commit": c2,
        "manifest": f"https://example.org/shop/datapackage-{c2}.json",
        "catalog": f"https://example.org/shop/rest/{c2}",
    }
    assert run_fdl(work, "url", "--sql", check=False).returncode != 0
    exp_out = run_fdl(work, "export", "--to", "default").stdout
    assert json.loads(exp_out)["fdl:commit"] == c2

    # Restore 1.0.0 -> new commit -> publish as 2.0.0 (major: note column removed)
    c3 = run_fdl(work, "restore", "1.0.0", "-m", "rollback note").stdout.strip()
    pub3 = run_fdl(work, "publish", c3).stdout
    assert "2.0.0" in pub3

    # Expire 1.0.0 (dry-run then --yes); 2.0.0 restored from 1.0.0 must keep shared data files!
    exp_dry = run_fdl(work, "host", "expire", "1.0.0").stdout
    assert "nothing is deleted yet" in exp_dry
    exp_yes = run_fdl(work, "host", "expire", "1.0.0", "--yes").stdout
    assert "expire 1.0.0" in exp_yes
    assert not (site / f"datapackage-{c1}.json").exists()
    assert not (site / "catalog" / c1).exists()
    assert (site / f"datapackage-{c3}.json").is_file()

    # Repair version list after removing datapackage.json
    (site / "datapackage.json").unlink()
    rep = run_fdl(work, "host", "repair").stdout
    assert "made the list of 3 versions again" in rep
    repaired = json.loads((site / "datapackage.json").read_text())
    assert len(repaired["resources"]) == 3


def test_ducklake_incremental_fetch_and_deletes(tmp_path: Path) -> None:
    work = tmp_path / "proj"
    site = tmp_path / "site"
    work.mkdir()
    site.mkdir()

    run_fdl(work, "init", "--name", "lake-test")
    run_fdl(work, "host", "add", str(site), "--url", "https://example.org/lake/")
    dp = json.loads((work / "datapackage.json").read_text())
    run_fdl(work, "config", "ducklake", "metadata.db")
    dp["licenses"] = ["CC0-1.0"]
    (work / "datapackage.json").write_text(json.dumps(dp, indent=2))

    with duckdb.connect() as db:
        db.execute("LOAD ducklake")
        db.execute(
            f"ATTACH 'ducklake:{work}/metadata.db' AS lake "
            f"(DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)"
        )
        db.execute("CREATE TABLE lake.main.items AS SELECT * FROM (VALUES (1),(2),(3)) t(id)")
        db.execute("DELETE FROM lake.main.items WHERE id = 2")
        db.execute("DETACH lake")

    c1 = run_fdl(work, "commit", "-m", "v1").stdout.strip()
    run_fdl(work, "publish", c1)

    # Local DuckDB Iceberg scan of the local commit snapshot must see only 1 and 3
    meta_loc = work / ".fdl" / "commits" / c1 / "catalog" / "main.items" / "metadata" / "v1.metadata.json"
    with duckdb.connect() as db:
        db.execute("LOAD iceberg")
        rows = db.execute("SELECT id FROM iceberg_scan(?) ORDER BY id", [str(meta_loc)]).fetchall()
        assert rows == [(1,), (3,)]

    # Fetch DuckLake catalog into a fresh checkout
    (work / "metadata.db").unlink()
    fetched = run_fdl(work, "ducklake", "fetch").stdout
    assert "1.0.0" in fetched
    assert (work / "metadata.db").is_file()

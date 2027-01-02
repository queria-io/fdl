"""Publish with the CLI, then read the same catalogs in isolated DuckDB versions."""
import os
from pathlib import Path
import subprocess
import sys

import duckdb


def publish(root: Path, version: str) -> None:
    work = root / "work"
    work.mkdir(parents=True)

    def cli(*args):
        subprocess.run(
            [Path(sys.executable).with_name("fdl"), *args],
            cwd=work, env=dict(os.environ, FDL_AUTHOR_NAME="Test"), check=True, timeout=90,
        )

    cli("init", "--name", "shop")
    cli("host", "add", root / "site", "--url", "https://example.org/shop/")
    catalog = work / ".fdl/metadata.db"
    with duckdb.connect() as db:
        db.execute(
            f"ATTACH 'ducklake:{catalog}' AS lake (DUCKLAKE_VERSION '{version}', "
            f"DATA_PATH '{work}/tables/', DATA_INLINING_ROW_LIMIT 0)"
        )
        db.execute("USE lake")
        db.execute("CREATE TABLE sales AS SELECT i FROM range(5) t(i)")
        db.execute("DELETE FROM sales WHERE i=1")
        db.execute("CREATE VIEW totals AS SELECT sum(i) AS amount FROM sales")
        db.execute("CREATE MACRO twice(x) AS x*2")
        # Keep deletes off this table so the reader can use statistics for MIN/MAX.
        db.execute("CREATE TABLE words AS SELECT repeat('z',1024) || i::varchar AS word FROM range(3) t(i)")
    cli("publish", "--ducklake", "-m", "sample")
    with duckdb.connect(str(catalog), read_only=True) as db:
        assert db.execute("SELECT value FROM ducklake_metadata WHERE key='version'").fetchone() == (version,)
        assert db.execute("SELECT count(*) FROM ducklake_delete_file").fetchone() == (1,)
        if version == "1.1":
            assert db.execute("""
                SELECT 1 FROM ducklake_file_column_stats WHERE NOT min_is_exact AND NOT max_is_exact
            """).fetchone()


def read(root: Path) -> None:
    site = root / "site"
    commit = (root / "work/.fdl/HEAD").read_text().strip()
    path = site / "catalog" / commit / "metadata.db"
    with duckdb.connect(str(path), read_only=True) as db:
        assert db.execute("SELECT value FROM ducklake_metadata WHERE key='version'").fetchone() == ("1.0",)
        assert db.execute("SELECT count(*) FROM ducklake_delete_file").fetchone() == (1,)
        if root.name == "1.1":
            assert db.execute("""
                SELECT min_value, max_value FROM ducklake_file_column_stats
                JOIN ducklake_table USING (table_id) WHERE table_name='words'
            """).fetchall() == [(None, None)]
    with duckdb.connect() as db:
        db.execute("INSTALL ducklake")
        db.execute(
            f"ATTACH 'ducklake:{path}' AS published "
            f"(READ_ONLY, DATA_PATH '{site}/tables/', OVERRIDE_DATA_PATH true)"
        )
        assert db.execute("SELECT i FROM published.main.sales ORDER BY i").fetchall() == [(0,), (2,), (3,), (4,)]
        assert db.execute("SELECT published.main.twice(amount) FROM published.main.totals").fetchone() == (18,)
        prefix = "z" * 1024
        assert db.execute("SELECT min(word), max(word) FROM published.main.words").fetchone() == (
            prefix + "0", prefix + "2"
        )
        assert db.execute("SELECT word FROM published.main.words WHERE word > ?", [prefix + "1"]).fetchall() == [
            (prefix + "2",)
        ]


if __name__ == "__main__":
    for source in ("1.0", "1.1"):
        print(sys.argv[1], "source", source, "DuckDB", duckdb.__version__, flush=True)
        directory = Path(sys.argv[2]).resolve() / source
        if sys.argv[1] == "publish":
            publish(directory, source)
        else:
            read(directory)

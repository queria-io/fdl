"""Install dbt-duckdb==1.12.0 alongside the CLI and run pytest tests/test_private_dbt.py."""
import os
from pathlib import Path
import sys
from textwrap import indent
from threading import Thread

import pytest

import fdl
from fdl.host import Host
from fdl.store import LocalStore
from static_host import create_server
from test_lifecycle_full import fdl as command, run


def test_private_dbt(tmp_path: Path, monkeypatch):
    if os.getenv("FDL_TEST_REQUIRE_TOOLS") == "1":
        import dbt.adapters.duckdb
    else:
        pytest.importorskip("dbt.adapters.duckdb")
    monkeypatch.setenv("DBT_SEND_ANONYMOUS_USAGE_STATS", "false")
    monkeypatch.setenv("DBT_VERSION_CHECK", "false")
    monkeypatch.setenv("DBT_USER_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("PATH", str(Path(sys.executable).parent))
    site = tmp_path / "site"
    site.mkdir()
    server = create_server(Host("test", "http://127.0.0.1:0/", LocalStore(site)))
    url = f"http://127.0.0.1:{server.server_port}/shop/"
    token = "dummy-dbt-token"
    ranges = []

    class Gate(server.RequestHandlerClass):
        def _handle_read(self, *, send_body):
            if self.headers.get("Authorization") != "Bearer " + token:
                return self._send_empty(403)
            if self.path.endswith(".parquet"):
                ranges.append(self.headers.get("Range"))
            super()._handle_read(send_body=send_body)

    server.RequestHandlerClass = Gate
    Thread(target=server.serve_forever, daemon=True).start()
    try:
        source = tmp_path / "source"
        command(source, ["init", "--name", "shop"])
        command(source, ["host", "add", str(site / "shop"), "--url", url])
        (source / "sales.csv").write_text("code,amount\nA,12\nA,30\nB,4\n")
        command(source, ["add", "sales.csv"])
        command(source, ["publish", "-m", "first"])
        root = tmp_path / "consumer"
        command(root, ["init", "--name", "report"])
        monkeypatch.setenv("FDL_DEP_SHOP_TOKEN", token)
        command(root, ["install", url, "--name", "shop"])
        guide = (Path(__file__).parents[1] / "docs/creating/ducklake.md").read_text()
        (root / "fdl_inputs.py").write_text(guide.split("```python\n")[1].split("```")[0])
        profile = guide.split("```yaml\n")[1].split("```")[0]
        (root / "profiles.yml").write_text(
            "report:\n  target: local\n  outputs:\n    local:\n"
            + indent(profile, "      ")
        )
        (root / "dbt_project.yml").write_text("name: report\nprofile: report\nversion: '1.0.0'\n")
        models = root / "models"
        models.mkdir()
        (models / "totals.sql").write_text(guide.split("```sql\n")[1].split("```")[0])
        (models / "counts.sql").write_text(
            "{{ config(materialized='table') }}\nSELECT count(*) AS n FROM shop.main.sales"
        )
        build = ["run", "--", "dbt", "build", "--profiles-dir", ".", "--threads", "2"]
        for iteration in range(2):
            if iteration:
                (source / "add.sql").write_text("INSERT INTO sales VALUES ('A', 100)")
                command(source, ["sql", "add.sql"])
                command(source, ["publish", "-m", "new release"])
                command(root, ["install", "--frozen"])
            ranges.clear()
            result = run(root, build)
            assert token not in result.stdout + result.stderr
            assert result.returncode == 0, result.stdout + result.stderr
            assert len(ranges) >= 2 and all(ranges)
            with fdl.connect(root) as db:
                assert db.execute("FROM main.totals ORDER BY code").fetchall() == [("A", 42), ("B", 4)]
                assert db.execute("FROM main.counts").fetchall() == [(3,)]
        assert run(root, build, env_extra={"FDL_DEP_SHOP_TOKEN": "wrong"}).returncode
        for folder in (root / "logs", root / "target"):
            for path in folder.rglob("*"):
                if path.is_file():
                    assert token.encode() not in path.read_bytes()
    finally:
        server.shutdown()
        server.server_close()

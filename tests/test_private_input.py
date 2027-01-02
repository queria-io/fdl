"""Exercise real DuckDB, two package roots and an independent HTTP recipient."""
from pathlib import Path
from threading import Thread

import os
import shutil
import subprocess
import tempfile
import duckdb
import pytest

import fdl
from fdl.host import Host
from fdl.store import LocalStore
from static_host import create_server
from test_lifecycle_full import fdl as command, run


@pytest.mark.parametrize("shell", [False, True])
def test_private_sql(tmp_path: Path, monkeypatch, shell):
    if shell:
        executable = shutil.which("duckdb")
        if not executable or subprocess.check_output([executable, "-version"], text=True).split()[0] != "v" + duckdb.__version__:
            if os.getenv("FDL_TEST_REQUIRE_TOOLS") == "1":
                pytest.fail("matching DuckDB CLI required")
            pytest.skip("matching DuckDB CLI not installed")
    query = ["duckdb", "--", "-no-agent", "-list", "-noheader", "-f", "read.sql"] if shell else ["sql", "read.sql"]
    site = tmp_path / "site"
    site.mkdir()
    servers = [create_server(Host("test", "http://127.0.0.1:0/", LocalStore(site))) for _ in range(2)]
    base, foreign = [f"http://127.0.0.1:{server.server_port}/" for server in servers]
    seen = []
    redirect = {}
    token = "dummy-orders"
    custom = "dummy-code"
    expected = {"orders": ("Bearer " + token, None), "codes": (None, custom)}

    def gate(handler):
        class Gate(handler):
            def _handle_read(self, *, send_body):
                if self.path == "/outside" and "Cookie" in self.headers:
                    seen.append(("/outside", ("unexpected cookie", None), None))
                auth = self.headers.get("Authorization"), self.headers.get("X-Key")
                path = self.path.split("?")[0]
                seen.append((path, auth, self.headers.get("Range")))
                package = path.split("/")[1]
                if package in expected and auth != expected[package]:
                    return self._send_empty(403)
                for suffix, target in redirect.items():
                    if path.endswith(suffix):
                        return self._send_empty(302, {"Location": target, "Set-Cookie": "sid=test; Path=/"})
                super()._handle_read(send_body=send_body)

        return Gate

    for server in servers:
        server.RequestHandlerClass = gate(server.RequestHandlerClass)
        Thread(target=server.serve_forever, daemon=True).start()
    try:
        root = tmp_path / "user"
        command(root, ["init", "--name", "consumer"])
        config = tmp_path / "credentials.toml"
        config.write_text(f'["{base}codes/"]\nheaders = {{X-Key = "{custom}"}}\n')
        config.chmod(0o600)
        monkeypatch.setenv("FDL_CREDENTIALS_FILE", str(config))
        monkeypatch.setenv("FDL_TOKEN", "never-for-a-dependency")
        for name in expected:
            source = tmp_path / name
            command(source, ["init", "--name", name])
            command(source, ["host", "add", str(site / name), "--url", base + name + "/"])
            (source / "make.sql").write_text(
                "CREATE TABLE items AS SELECT i, i*2 AS amount FROM range(100000) t(i)"
            )
            command(source, ["sql", "make.sql"])
            command(source, ["publish", "-m", "first"])
            if name == "orders":
                (source / "delete.sql").write_text("DELETE FROM items WHERE i=1")
                command(source, ["sql", "delete.sql"])
                command(source, ["publish", "-m", "delete"])
            install = ["install", base + name + "/", "--name", name]
            if name == "orders":
                assert run(root, install).returncode
                assert seen[-1][1] == (None, None)
                monkeypatch.setenv("FDL_DEP_ORDERS_TOKEN", token)
            command(root, install)

        sql = ("SELECT sum(o.amount) FROM orders.main.items o JOIN codes.main.items c "
               "ON o.i = c.i WHERE c.i < 10")
        (root / "read.sql").write_text(sql)
        seen.clear()
        result = command(root, query)
        assert "88" in result
        assert all(headers == expected[path.split("/")[1]] for path, headers, _ in seen)
        assert {p.split("/")[1] for p, _, r in seen if p.endswith(".parquet") and r} == set(expected)
        assert any(p.endswith("deletes.puffin") for p, _, _ in seen)
        for key in (token, custom):
            assert key not in result and key not in (root / "fdl-lock.json").read_text()

        monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
        with fdl.connect(root) as db:
            assert len(list(tmp_path.glob("fdl-input-*"))) == 2
            monkeypatch.setenv("FDL_DEP_ORDERS_TOKEN", "different-project")
            assert db.execute(sql).fetchone() == (88,)
            assert not db.execute("SELECT * FROM duckdb_secrets()").fetchall()
            text = str(db.execute("SELECT sql FROM duckdb_views()").fetchall())
            assert token not in text and custom not in text
        assert not list(tmp_path.glob("fdl-input-*"))
        denied = run(root, query)
        assert denied.returncode and "403" in denied.stderr
        monkeypatch.setenv("FDL_DEP_ORDERS_TOKEN", token)
        for target in [foreign.replace("127.0.0.1", "localhost"), base]:
            for suffix in ["/v1/config", "/metadata/data.avro", ".parquet"]:
                seen.clear()
                redirect[suffix] = target + "outside"
                failed = run(root, query)
                redirect.clear()
                assert failed.returncode
                assert token not in failed.stderr and custom not in failed.stderr
                assert any(p.endswith(suffix) for p, _, _ in seen)
                recipients = [headers for p, headers, _ in seen if p == "/outside"]
                if suffix == ".parquet":
                    assert not recipients
                else:
                    assert recipients and all(h == (None, None) for h in recipients)
    finally:
        for server in servers:
            server.shutdown()
            server.server_close()

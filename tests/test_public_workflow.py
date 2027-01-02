"""Use the introductory sales example with a plain HTTP registry and a fresh project."""
import json
import re
from pathlib import Path
from threading import Thread
import sys

import pytest

from fdl import host, registry, upstream
from fdl.errors import FdlError
from fdl.store import LocalStore
from static_host import create_server
from test_lifecycle_full import fdl, run


@pytest.mark.parametrize("bad", [
    "https:///folder", "https://example.org:0/", "https://example.org:bad/",
    "https://a:b@example.org/", "https://example.org/a%2Fb", "https://example.org/a%5cb",
    "https://example.org/%2E./path", "https://example.org/x\\a", "file://remote/site",
    "https://example.org/?signed=secret", "https://example.org/#secret",
])
def test_roots_are_validated_before_access(bad):
    for resolve in (host.root_url, lambda x: registry.resolve(x, None),
                    lambda x: registry.resolve("org/shop", x), lambda x: upstream.validate_url(x, "pin")):
        with pytest.raises(FdlError) as exc:
            resolve(bad)
        assert "secret" not in str(exc.value)


def test_exit_contract(tmp_path):
    assert run(tmp_path, ["--help"]).returncode == 0
    assert run(tmp_path, ["check"]).returncode == 1
    assert run(tmp_path, ["install", "--fro"]).returncode == 2
    assert run(tmp_path, ["host", "expire", "1.0.0", "--ye"]).returncode == 2
    fdl(tmp_path, ["init", "--name", "shop"])
    assert run(tmp_path, ["run", "--", sys.executable, "-c", "raise SystemExit(17)"]).returncode == 17


def test_first_package_and_private_install(tmp_path: Path):
    site = tmp_path / "registry"
    site.mkdir()
    server = create_server(host.Host("test", "http://127.0.0.1:0/", LocalStore(site)))
    base = f"http://127.0.0.1:{server.server_port}/"
    seen = []
    token = "test-only-credential"
    private = {"FDL_DEP_INVENTORY_TOKEN": token, "FDL_REGISTRY": base}
    class Gate(server.RequestHandlerClass):
        def do_GET(self):
            if self.path.startswith("/org/private/"):
                authorized = self.headers.get("Authorization") == "Bearer " + token
                seen.append(authorized)
                if not authorized:
                    self.send_error(401)
                    return
            super().do_GET()

    server.RequestHandlerClass = Gate
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        shop, client = tmp_path / "shop", tmp_path / "report"
        for root in (shop, client):
            fdl(root, ["init"])
        guide = Path(__file__).resolve().parents[1] / "docs/introduction/quick-start.md"
        en = guide.read_text(encoding="utf-8")
        ja = (guide.parents[1] / "ja/introduction/quick-start.md").read_text(encoding="utf-8")
        blocks = re.compile(r"```(csv|sql|sh)\n(.*?)```", re.S)
        examples = blocks.findall(en)
        assert examples == blocks.findall(ja)
        monthly, build = [code for lang, code in examples if lang == "sql"]
        csv, = [code for lang, code in examples if lang == "csv"]
        # Use the documented query against a local calendar so CI never
        # depends on the public registry or a particular release remaining live.
        calendar = tmp_path / "calendar"
        fdl(calendar, ["init"])
        (calendar / "days.csv").write_text("date,year,month\n2026-12-01,2026,12\n2026-12-02,2026,12\n")
        fdl(calendar, ["add", "days.csv", "--name", "calendar.day"])
        fdl(calendar, ["host", "add", str(site / "org/calendar"), "--url", base + "org/calendar/"])
        fdl(calendar, ["publish", "-m", "Calendar"])
        fdl(shop, ["install", "org/calendar@1.0.0"], env_extra={"FDL_REGISTRY": base})
        fdl(shop, ["install", "--frozen"])
        (tmp_path / "sales.csv").write_text(csv, encoding="utf-8")
        fdl(shop, ["add", "../sales.csv"])
        (shop / "monthly.sql").write_text(monthly, encoding="utf-8")
        assert "3500" in fdl(shop, ["sql", "monthly.sql"])
        fdl(shop, ["check"])
        for name in ("public", "private"):
            key = "org/" + name
            fdl(shop, ["host", "add", str(site / key), "--name", name, "--url", base + key + "/"])
            fdl(shop, ["publish", "--to", name, "-m", "First sales"])
        args = ["install", "org/private", "--name", "inventory"]
        denied = run(client, args, env_extra={"FDL_TOKEN": token, "FDL_REGISTRY": base},
                     env_remove=["FDL_DEP_INVENTORY_TOKEN"])
        assert denied.returncode == 1 and seen == [False]
        assert not (client / "fdl-lock.json").exists()
        fdl(client, args, env_extra=private)
        fdl(client, ["install", "--frozen"], env_extra=private)
        assert all(seen[1:])
        output = fdl(client, ["list", "--json"], env_extra=private)
        assert json.loads(output)["dependencies"]["inventory"]["version"] == "1.0.0"
        for text in (output, denied.stderr, *(p.read_text(encoding="utf-8") for p in client.glob("*.json"))):
            assert token not in text
        fdl(client, ["uninstall", "inventory"])
        warning = run(client, ["install", "org/public", "--name", "lake"], env_extra=private)
        assert warning.returncode == 0 and "--name lake_data" in warning.stderr
        fdl(client, ["uninstall", "lake"])
        fdl(client, ["install", "org/public@1.0.0", "--name", "inventory"], env_extra={"FDL_REGISTRY": base})
        (client / "build.sql").write_text(build, encoding="utf-8")
        assert "3500" in fdl(client, ["sql", "build.sql"])
        fdl(client, ["check"])
        fdl(client, ["export", "-o", "preview.json"])
        assert (client / "preview.json").is_file()
        fdl(client, ["host", "add", str(site / "org/report"), "--url", base + "org/report/"])
        fdl(client, ["publish", "-m", "report"])
        result = json.loads(fdl(client, ["url", "--from", "org/report"], env_extra={"FDL_REGISTRY": base}))
        assert result["version"] == "1.0.0"
    finally:
        server.shutdown()
        server.server_close()
        thread.join()

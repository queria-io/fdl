"""A static registry is just a base URL. Lock and read ordinary releases."""

import json
from pathlib import Path

import pytest

from fdl.errors import FdlError
from fdl.registry import dependency, resolve
from test_v2_features import fdl, file_url, publish_sample, read_json, run


def test_registry_lifecycle(tmp_path: Path) -> None:
    base = tmp_path.resolve()
    consumer = base / "consumer"
    consumer.mkdir()
    fdl(consumer, ["init"])
    sites = []
    commits = []
    for name in ("public", "private"):
        writer = base / name
        writer.mkdir()
        site = base / "registries" / name / "city" / "sales"
        site.mkdir(parents=True)
        sites.append(site)
        commit, _ = publish_sample(writer, site, "id,amount\n1,10\n", name)
        commits.append(commit)
    a, b = [file_url(s.parent.parent) for s in sites]
    env = {"FDL_REGISTRY": a}
    fdl(consumer, ["install", "city/sales@^1.0.0"], env)
    fdl(consumer, ["install", "city/sales", "--name", "other", "--registry", b], env)
    fdl(consumer, ["install", file_url(sites[0]), "--name", "direct"], {"FDL_REGISTRY": "invalid"})
    source, lock = consumer / "datapackage.json", consumer / "fdl-lock.json"
    fdl(consumer, ["install", "city/sales@latest"], env)
    assert read_json(source)["dependencies"]["sales"]["version"] == "^1.0.0"
    before = source.read_bytes(), lock.read_bytes()
    fdl(consumer, ["install", "city/sales@^1"], env)
    assert before == (source.read_bytes(), lock.read_bytes())
    for invalid in ("1", "1.0", "1.*", "1.x", "1.0.*", "^0", "^01", "1.0.0-rc.1"):
        result = run(consumer, ["install", "city/sales@" + invalid], env)
        assert result.returncode and "invalid SemVer requirement" in result.stderr
        assert before == (source.read_bytes(), lock.read_bytes())
    entries = read_json(lock)["dependencies"]
    assert entries["sales"]["commit"] == commits[0] == entries["direct"]["commit"]
    assert entries["other"]["commit"] == commits[1]
    assert entries["sales"]["id"] != entries["other"]["id"]
    assert read_json(source)["dependencies"]["other"]["url"] == file_url(sites[1])

    switched = {"FDL_REGISTRY": b}
    result = run(consumer, ["install", "city/sales"], switched)
    assert result.returncode and "URL changed" in result.stderr
    assert before == (source.read_bytes(), lock.read_bytes())
    new, release = publish_sample(base / "public", sites[0], "id,amount\n1,20\n", "update")
    assert release == "1.0.1"
    fdl(consumer, ["install", "city/sales"], env)
    assert before == (source.read_bytes(), lock.read_bytes())
    fdl(consumer, ["install", "city/sales@1.0.0", "--name", "fixed"], env)
    fdl(consumer, ["install", "city/sales@latest", "--name", "direct"], env)
    assert read_json(lock)["dependencies"]["direct"]["commit"] == new
    assert read_json(lock)["dependencies"]["sales"]["commit"] == commits[0]
    before_install = lock.read_bytes(), lock.stat().st_mtime_ns
    fdl(consumer, ["install"], switched)
    assert (lock.read_bytes(), lock.stat().st_mtime_ns) == before_install
    fdl(consumer, ["update"], switched)
    entries = read_json(lock)["dependencies"]
    assert entries["fixed"]["commit"] == commits[0]
    assert entries["sales"]["commit"] == entries["direct"]["commit"] == new
    assert entries["other"]["commit"] == commits[1]
    assert new in fdl(consumer, ["list", "--json"], {"FDL_REGISTRY": "invalid"})

    # No project or per-registry inventory is required to read.
    for args in (["log"], ["url", "1.0.0"], ["diff", "1.0.0", "1.0.1"], ["export", "1.0.0"]):
        assert fdl(base, [*args, "--from", "city/sales"], env) == fdl(
            base, [*args, "--from", file_url(sites[0])], switched
        )
    fdl(base, ["mirror", "city/sales", "offline", "--interval-ms", "0"], env)
    assert (base / "offline" / "datapackage.json").is_file()

    # Same name and URL, but a different publisher has taken over.
    sites[0].rename(base / "original")
    sites[1].rename(sites[0])
    before = source.read_bytes(), lock.read_bytes()
    for args in (["install", "city/sales"], ["update", "sales"]):
        result = run(consumer, args, env)
        assert result.returncode and "dataset ID changed" in result.stderr
        assert "`fdl uninstall sales`" in result.stderr
        assert "`fdl install`" in result.stderr
        assert before == (source.read_bytes(), lock.read_bytes())


@pytest.mark.parametrize("bad", ["../a", "a/..", "a/%2e", "a/b/c", "/b", "a/?x", "a/b#x", "a/b@"])
def test_invalid_reference(bad: str) -> None:
    with pytest.raises(FdlError):
        dependency(None, bad, None, "https://registry.example/")


@pytest.mark.parametrize("base", [
    "https://user:secret@host/", "https:///bad/", "https://host/a/../b/",
    "https://host:bad", "https://host/?token=secret", "file://remote/share", "s3://bucket",
])
def test_invalid_base(base: str) -> None:
    with pytest.raises(FdlError) as error:
        resolve("city/sales", base)
    assert "secret" not in str(error.value)


def test_selection(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("FDL_REGISTRY", raising=False)
    assert dependency(None, "queria/calendar@1.2.1", None, None) == (
        "calendar", "https://data.queria.io/datasets/queria/calendar/", "1.2.1"
    )
    assert resolve("city/sales", None) == "https://data.queria.io/datasets/city/sales/"
    assert resolve("https://other.example/", None) == "https://other.example/"
    monkeypatch.setenv("FDL_REGISTRY", "")
    with pytest.raises(FdlError, match="FDL_REGISTRY"):
        resolve("city/sales", None)
    root = "https://example.org/base"
    with pytest.raises(FdlError, match="--registry"):
        resolve("https://other.example/", root)
    with pytest.raises(FdlError, match="--version"):
        dependency(None, "city/sales@1", "^2", root)
    assert dependency("a", "city-1/data.v2@latest", None, root) == (
        "a", root + "/city-1/data.v2/", "latest"
    )


def test_http_registry_reads_only_static_objects(tmp_path: Path) -> None:
    from functools import partial
    from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
    from threading import Thread

    base = tmp_path.resolve()
    writer, consumer = base / "writer", base / "consumer"
    site = base / "host" / "data" / "city" / "sales"
    for folder in (writer, consumer, site):
        folder.mkdir(parents=True)
    requests = []

    class Handler(SimpleHTTPRequestHandler):
        def do_GET(self):
            requests.append(self.path)
            super().do_GET()

    with ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(base / "host"))) as server:
        root = f"http://127.0.0.1:{server.server_port}/data"
        thread = Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            fdl(writer, ["init"])
            fdl(writer, ["host", "add", str(site), "--url", root + "/city/sales/"])
            commit, _ = publish_sample(writer, site, "id,amount\n1,42\n", "first")
            fdl(consumer, ["init"])
            fdl(consumer, ["install", "city/sales", "--registry", root])
            assert commit in fdl(consumer, ["list", "--json"])
            query = ["url", "--from", "city/sales", "--registry", root]
            resolved = json.loads(fdl(base, query))
            assert resolved == json.loads(fdl(base, [*query, "1.0.0"]))
            assert resolved["catalog"] == root + "/city/sales/rest/" + commit
            assert requests and all(p.startswith("/data/city/sales/") for p in requests)
            assert "/data/city/sales/datapackage.json" in requests
        finally:
            server.shutdown()
            thread.join()


def test_top_level_dependency_commands(tmp_path: Path) -> None:
    for command in ("add", "remove", "list", "install", "uninstall", "host add", "host list"):
        assert f"fdl {command} " in fdl(tmp_path, [*command.split(), "--help"])
    for args in (["dep", "list"], ["dep", "add", "city/sales"], ["dep", "remove", "sales"]):
        assert run(tmp_path, args).returncode == 2
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize(("source", "alias"), [
    ("city/abc-def", "abc_def"), ("city/123", "_123"),
    ("city/new_token", "new_token_data"), ("city/My.Table", "my_table"),
])
def test_default_alias_is_a_portable_identifier(source, alias):
    assert dependency(None, source, None, None)[0] == alias
    assert dependency("chosen", source, None, None)[0] == "chosen"


def test_offline_check_rejects_missing_and_stale_pins(tmp_path):
    fdl(tmp_path, ["init"])
    source = tmp_path / "datapackage.json"
    doc = read_json(source)
    doc["dependencies"] = {"shop": {"url": "https://example.org/shop/", "version": "^1.0.0"}}
    source.write_text(json.dumps(doc), encoding="utf-8")
    for args in [["check"], ["list", "--json"]]:
        result = run(tmp_path, args, {"FDL_REGISTRY": "invalid"})
        assert result.returncode == 1 and "fdl install" in result.stderr
        assert not (tmp_path / "fdl-lock.json").exists()
    doc.pop("dependencies")
    source.write_text(json.dumps(doc), encoding="utf-8")
    assert json.loads(fdl(tmp_path, ["list", "--json"]))["dependencies"] == {}
    assert not (tmp_path / "fdl-lock.json").exists()


def test_same_name_table_and_dependency_are_independent(tmp_path: Path) -> None:
    root = tmp_path / "consumer"
    writer = tmp_path / "writer"
    site = tmp_path / "site"
    for directory in (root, writer, site):
        directory.mkdir()
    publish_sample(writer, site, "id,amount\n1,10\n", "first")
    fdl(root, ["init"])
    source = root / "datapackage.json"
    lock = root / "fdl-lock.json"
    args = ["install", file_url(site), "--name", "sales"]
    missing_alias = run(root, args[:2])
    assert missing_alias.returncode and "--name" in missing_alias.stderr
    assert not lock.exists()

    local = root / "sales.csv"
    local.write_text("id,amount\n2,20\n", encoding="utf-8")
    fdl(root, ["add", str(local)])
    assert not lock.exists()
    fdl(root, args)
    before = source.read_bytes(), lock.read_bytes()
    fdl(root, ["remove", "sales"])
    assert before == (source.read_bytes(), lock.read_bytes())

    fdl(root, ["add", str(local)])
    fdl(root, ["uninstall", "sales"])
    assert "sales" not in read_json(source).get("dependencies", {})
    assert "sales" not in read_json(lock).get("dependencies", {})
    fdl(root, ["remove", "sales"])
    assert local.is_file()


@pytest.mark.parametrize("args", [
    ["--name", "sales"], ["--version", "1.0.0"], ["--registry", "https://example.org"],
    ["--frozen", "city/sales"], ["sales", "city/sales"],
])
def test_invalid_install_combinations_fail_before_opening_project(tmp_path, args):
    assert run(tmp_path, ["install", *args]).returncode == 2
    assert not list(tmp_path.iterdir())

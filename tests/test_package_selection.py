"""Implicit publication and export must never silently select other contents."""

import json
from pathlib import Path

import pytest

from fdl import export
from fdl.errors import FdlError
from test_cli_e2e import run_fdl


@pytest.fixture
def model(tmp_path: Path) -> tuple[Path, Path, str]:
    work, site = tmp_path / "work", tmp_path / "site"
    work.mkdir()
    site.mkdir()
    run_fdl(work, "init", "--name", "analysis")
    run_fdl(work, "host", "add", str(site), "--url", site.as_uri() + "/")
    path = work / "datapackage.json"
    package = json.loads(path.read_text(encoding="utf-8"))
    package["resources"] = [{"name": "model", "path": "model.sql"}]
    path.write_text(json.dumps(package), encoding="utf-8")
    (work / "model.sql").write_bytes(b"SELECT 1")
    cid = run_fdl(work, "commit", "-m", "frozen").stdout.strip()
    return work, site, cid


@pytest.mark.parametrize("remove", [True, False])
def test_pending_commit_requires_explicit_selection(model, remove: bool) -> None:
    work, site, cid = model
    path = work / "model.sql"
    if remove:
        path.unlink()
    else:
        path.write_bytes(b"SELECT 2")
    for flags in ([], ["-m", "message"], ["--meta-only"], ["--data-only"]):
        rejected = run_fdl(work, "publish", *flags, check=False)
        assert rejected.returncode != 0
        assert (work / ".fdl/HEAD").read_text().strip() == cid
        assert not (site / "datapackage.json").exists()
        assert not (site / f"datapackage-{cid}.json").exists()

    run_fdl(work, "publish", cid)
    frozen = json.loads((site / f"datapackage-{cid}.json").read_bytes())
    resource = next(r for r in frozen["resources"] if r["name"] == "model")
    assert (site / resource["path"]).read_bytes() == b"SELECT 1"


@pytest.mark.parametrize("flags", [[], ["-m", "ignored when reusing a commit"]])
def test_retry_does_not_rewrite_the_pending_commit(model, flags) -> None:
    work, site, cid = model
    run_fdl(work, "publish", *flags)
    listed, = json.loads((site / "datapackage.json").read_bytes())["resources"]
    assert listed["fdl:commit"] == cid
    assert "fdl:message" not in listed
    assert json.loads((site / listed["path"]).read_bytes())["fdl:message"] == "frozen"


def test_export_version_requires_a_host_and_never_overwrites_on_failure(model) -> None:
    work, site, cid = model
    run_fdl(work, "publish", cid)
    output = work / "saved.json"
    output.write_bytes(b"keep")
    for flags in ([], ["--meta-only"], ["--to", "default"], ["--from", site.as_uri() + "/"]):
        rejected = run_fdl(work, "export", "99.99.99", *flags, "-o", str(output), check=False)
        assert rejected.returncode != 0 and not rejected.stdout
        assert output.read_bytes() == b"keep"
    with pytest.raises(FdlError, match="requires"):
        export.export(work, export.Options(version="99.99.99", out_dir=work / "bundle"))
    assert not (work / "bundle").exists()
    assert json.loads(run_fdl(work, "export", "--to", "default", "1.0.0").stdout)["fdl:commit"] == cid

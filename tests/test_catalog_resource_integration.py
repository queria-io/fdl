"""File resources and Iceberg tables use different paths in the same release."""

from pathlib import Path

import duckdb

from test_lifecycle_full import (
    ducklake, fdl, file_url, local_host, read_json, resource, sha256_hex, write_json,
)


def test_retained_release_keeps_iceberg_deletes_and_its_named_file(tmp_path: Path) -> None:
    root = ducklake(
        tmp_path, 0,
        "CREATE TABLE l.main.sales AS SELECT unnest([1, 2, 3]) AS amount; "
        "DELETE FROM l.main.sales WHERE amount = 2",
    )
    site = tmp_path / "site"
    local_host(root, file_url(site))
    source = root / "datapackage.json"
    package = read_json(source)
    package["resources"] = [{"name": "report", "path": "report.sql"}]
    write_json(source, package)
    model = root / "report.sql"

    def publish(content: bytes) -> str:
        model.write_bytes(content)
        fdl(root, ["publish"])
        release = read_json(site / "datapackage.json")["resources"][-1]
        descriptor = read_json(site / release["path"])
        table = resource(descriptor, "main.sales")
        assert "path" not in table and "fdl:files" not in table
        report = resource(descriptor, "report")
        assert report["path"] == f"assets/{sha256_hex(content)}"
        assert (site / report["path"]).read_bytes() == content
        return release["fdl:version"]

    original = b"SELECT SUM(amount) FROM main.sales"
    replacement = b"SELECT AVG(amount) FROM main.sales"
    first = publish(original)
    second = publish(replacement)
    restored = fdl(root, ["restore", first, "-m", "Recover the total"]).strip()
    assert model.read_bytes() == original
    fdl(root, ["push"])
    fdl(root, ["publish"])
    fdl(root, ["host", "expire", first, second, "--yes"])

    assert not (site / "assets" / sha256_hex(replacement)).exists()
    retained = read_json(site / f"datapackage-{restored}.json")
    assert (site / resource(retained, "report")["path"]).read_bytes() == original
    metadata = site / "catalog" / restored / "main.sales" / "metadata" / "v1.metadata.json"
    with duckdb.connect() as db:
        db.execute("LOAD iceberg")
        visible = db.execute("SELECT amount FROM iceberg_scan(?) ORDER BY amount", [str(metadata)])
        assert visible.fetchall() == [(1,), (3,)]

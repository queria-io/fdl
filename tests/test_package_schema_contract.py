"""Published schema documents validate live outputs without network access."""

from copy import deepcopy

from test_lifecycle_full import fdl, file_url, read_json
from test_v2_schemas import CATALOG, DATASET, LOCK, MANIFEST, compile_schema


def test_declared_locked_and_published_dependency(tmp_path):
    site, writer, consumer = tmp_path / "site", tmp_path / "source", tmp_path / "analysis"
    fdl(writer, ["init"])
    fdl(writer, ["host", "add", str(site), "--url", file_url(site)])
    (writer / "items.csv").write_text("id\n1\n", encoding="utf-8")
    fdl(writer, ["add", str(writer / "items.csv")])
    fdl(writer, ["publish"])
    fdl(consumer, ["init"])
    fdl(consumer, ["install", file_url(site), "--name", "items"])
    cid = fdl(consumer, ["commit"]).strip()
    source = read_json(consumer / "datapackage.json")
    lock = read_json(consumer / "fdl-lock.json")
    manifest = read_json(consumer / ".fdl" / "commits" / cid / "datapackage.json")
    compile_schema(CATALOG).validate(read_json(site / "datapackage.json"))
    for raw, doc in [(DATASET, source), (LOCK, lock), (MANIFEST, manifest)]:
        validator = compile_schema(raw)
        validator.validate(doc)
        assert doc["$schema"] == validator.schema["$id"]
        assert not validator.is_valid({**doc, "$schema": "https://datapackage.org/profiles/2.0/datapackage.json"})
        for bad in ["owner/package", "https://user:secret@host/", "https://example.org/?key=x",
                    "https://host/#a", "https://host/\n", "https://host/\\x/"]:
            modified = deepcopy(doc)
            modified["dependencies"][0 if raw == MANIFEST else "items"]["url"] = bad
            assert not validator.is_valid(modified), bad
    pin = lock["dependencies"]["items"]
    assert pin["requested"] == source["dependencies"]["items"]
    released, = manifest["dependencies"]
    assert released == {"name": "items", **{k: v for k, v in pin.items() if k != "requested"}}
    for raw, doc, item in [(LOCK, lock, pin), (MANIFEST, manifest, released)]:
        original = item.copy()
        for key, value in [("version", "^1.0.0"), ("hash", pin["hash"] + "\n"),
                           ("url", pin["url"].rstrip("/"))]:
            item[key] = value
            assert not compile_schema(raw).is_valid(doc), key
            item.update(original)

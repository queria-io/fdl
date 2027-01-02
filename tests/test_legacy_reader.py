"""The catalog can preserve historical releases without relaxing modern descriptors."""

import json
from pathlib import Path
from typing import Any

import pytest
from test_v2_schemas import CATALOG, compile_schema

from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.manifest import CATALOG_SCHEMA
from fdl.read import Dataset
from fdl.versions import Listed

ID = "019a3c4e-7b2a-7000-8000-000000000001"
HEADER = {"name": "shop", "id": ID, "$schema": CATALOG_SCHEMA, "profile": "data-package-catalog"}


def row(i: int, version: str, *, old: bool = False) -> dict[str, Any]:
    commit = f"019b57a2-0000-7000-8000-{i:012d}"
    return {
        "name": version,
        "fdl:commit": commit,
        "path": f"datapackage-{commit}.json",
        "profile": "data-package",
        "format": "json",
        "fdl:published": "2026-12-26T01:19:50Z",
        "hash": "sha256:" + "a" * 64,
        **({"fdl:version": version, "fdl:catalog": f"catalog/{commit}/"} if old else {}),
    }


def test_mixed_reader_and_catalog(monkeypatch: pytest.MonkeyPatch) -> None:
    old = row(1, "1.0.0", old=True)
    old["path"] = f"commits/{old['fdl:commit']}.json"
    rows = [old, row(2, "1.2.1", old=True), row(3, "2.0.0"), row(4, "2.0.1")]
    site = {}
    for i, entry in enumerate(rows):
        body = {
            "fdl:id" if i == 0 else "id": ID,
            "name": "shop",
            "fdl:commit": entry["fdl:commit"],
            "resources": [{"name": "main.test", "type": "table"}],
        }
        if "fdl:version" in entry:
            body["resources"][0]["fdl:files"] = []
        raw = json.dumps(body).encode()
        entry["hash"] = "sha256:" + sha256_bytes(raw)
        site[entry["path"]] = raw
        site[f"rest/{entry['fdl:commit']}/v1/config"] = b"{}"
    index = {**HEADER, "resources": rows}
    site["datapackage.json"] = json.dumps(index).encode()
    compile_schema(CATALOG).validate(index)
    dataset = Dataset(served_url="https://example.org/shop/")
    monkeypatch.setattr(dataset, "find", site.get)
    assert dataset.urls()["version"] == "2.0.1"
    assert [v.legacy for v in Listed.read(index)] == [True, True, False, False]
    for entry in rows:
        assert dataset.manifest(entry["name"])["id"] == ID
        assert dataset.urls(entry["name"])["manifest"] == dataset.url + entry["path"]
    assert "id" not in json.loads(site[old["path"]])


def test_inactive_history_counts_toward_first_new_major() -> None:
    gone = row(2, "2.0.0", old=True)
    for k in ("hash", "fdl:published", "fdl:catalog"):
        del gone[k]
    gone["fdl:withdrawn"] = "retired"
    old = [row(1, "1.0.0", old=True), gone]
    before = Listed.read({"name": "shop", "resources": old})
    assert Listed.latest(before).number == before[0].number
    with pytest.raises(FdlError, match="withdrawn"):
        Listed.find(before, "2.0.0")
    bad = {**HEADER, "resources": [*old, row(3, "2.1.0")]}
    with pytest.raises(FdlError, match="next major"):
        Listed.read(bad)
    after = {**HEADER, "resources": [*old, row(3, "3.0.0")]}
    compile_schema(CATALOG).validate(after)
    assert str(Listed.latest(Listed.read(after)).number) == "3.0.0"
    for k in ("id", "$schema", "profile"):
        with pytest.raises(FdlError):
            Listed.read({key: value for key, value in after.items() if key != k})


def test_reject_ambiguous_history() -> None:
    a, b, c = row(1, "1.2.1", old=True), row(2, "2.0.0"), row(3, "2.0.1")
    for rows in (
        [b, a], [a, c], [a, b, row(4, "2.2.0"), c], [a, b, c | {"name": "2.0.0"}],
        [a, b, b | {"name": "2.0.1"}], [a, b | {"fdl:withdrawn": "bad"}],
        [a | {"fdl:expiring": True}, b], [a | {"fdl:withdrawn": False}, b],
        [a | {"name": "1.2.0"}, b], [a | {"path": "../metadata.json"}, b],
        [a | {"fdl:catalog": "catalog/other/"}, b], [a | {"hash": ""}, b],
    ):
        with pytest.raises(FdlError):
            Listed.read({**HEADER, "resources": rows})


def test_verify_legacy_identity_without_relaxing_modern_validation() -> None:
    entry = row(1, "1.0.0", old=True)
    base = {"fdl:id": ID, "name": "shop", "fdl:commit": entry["fdl:commit"], "resources": []}
    for change in (
        {"id": entry["fdl:commit"]}, {"fdl:id": entry["fdl:commit"]},
        {"name": "other"}, {"fdl:commit": ID}, {"resources": [False]},
        {"resources": [{"type": "table", "name": "main.test"}]},
        {"resources": [{"name": "main.test", "fdl:files": [False]}]},
    ):
        raw = json.dumps(base | change).encode()
        entry["hash"] = "sha256:" + sha256_bytes(raw)
        with pytest.raises(FdlError):
            Listed.read({**HEADER, "resources": [entry]})[0].verified(raw)
    raw = json.dumps(base).encode()
    with pytest.raises(FdlError, match="SHA-256"):
        Listed.read({**HEADER, "resources": [entry]})[0].verified(raw)
    new = row(1, "1.0.0") | {"hash": "sha256:" + sha256_bytes(raw)}
    with pytest.raises(FdlError, match="unsupported legacy manifest"):
        Listed.read({**HEADER, "resources": [new]})[0].verified(raw)


def test_calendar_sdk_fixture() -> None:
    index = json.loads((Path(__file__).parent / "fixtures/calendar-history.json").read_bytes())
    assert index["id"] == "01a2afc1-ca78-762b-bc7b-8c94ce12dc82"
    compile_schema(CATALOG).validate(index)
    entries = Listed.read(index)
    assert [str(row.number) for row in entries] == ["1.0.0", "1.1.0", "1.2.0", "1.2.1", "2.0.0", "2.0.1"]
    assert [row.legacy for row in entries] == [True] * 4 + [False] * 2
    assert [row.path.startswith("commits/") for row in entries] == [True] * 3 + [False] * 3
    for length in (4, 5, 6):
        prefix = Listed.read({**index, "resources": index["resources"][:length]})
        assert Listed.latest(prefix) == entries[length - 1]
        for entry in entries[:length]:
            assert Listed.find(prefix, entry.commit) == Listed.find(prefix, str(entry.number)) == entry


def test_contradictory_retirement_markers() -> None:
    entry = row(1, "1.0.0", old=True)
    entry.update({"fdl:withdrawn": "retired", "fdl:expired": "2026-12-31T01:00:00Z"})
    index = {**HEADER, "resources": [entry]}
    assert not compile_schema(CATALOG).is_valid(index)
    with pytest.raises(FdlError, match="fdl:withdrawn"):
        Listed.read(index)

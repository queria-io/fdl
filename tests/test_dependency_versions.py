"""Use the same release candidates as FDL JS test/dependency-versions.json."""
import json
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator

from fdl.errors import FdlError
from fdl.registry import dependency
from fdl.semver import Version
from fdl.upstream import declared, validate_lock_entry

CASES = json.loads(Path(__file__).with_name("dependency-versions.json").read_text())
URL = "https://data.queria.io/datasets/example/sales/"


def declaration(term):
    return {"url": URL, "version": term}


def validate(requested, version):
    validate_lock_entry("dependencies", "sales", {
        "requested": requested, "version": version, "url": URL,
        "id": "019a0000-0000-7000-8000-000000000001",
        "commit": "019a0000-0000-7000-8000-000000000002",
        "hash": "sha256:" + "0" * 64,
    })


@pytest.mark.parametrize(("term", "expected"), CASES["accepted"].items())
def test_dependency_candidates(term, expected):
    assert dependency(None, "example/sales@" + term, None, "https://data.queria.io/datasets/") == ("sales", URL, term)
    requested = declaration(term)
    req = declared({"dependencies": {"sales": requested}}, "dependencies")["sales"].req
    assert [v for v in CASES["versions"] if req.matches(Version.parse(v))] == expected
    for version in CASES["versions"]:
        if version in expected:
            validate(requested, version)
        else:
            with pytest.raises(FdlError):
                validate(requested, version)
@pytest.mark.parametrize("term", CASES["rejected"])
def test_invalid_stored_requirement(term):
    requested = declaration(term)
    with pytest.raises(FdlError):
        declared({"dependencies": {"sales": requested}}, "dependencies")
    with pytest.raises(FdlError):
        validate(requested, "1.0.0")
@pytest.mark.parametrize("version", ["1.0.0-rc.1", "1.0.0+build", "1.0.0 ", "9007199254740992.0.0"])
def test_invalid_lock_version(version):
    with pytest.raises(FdlError):
        validate(declaration("*"), version)


def test_dataset_and_lock_requirement_syntax():
    schemas = Path(__file__).resolve().parents[1] / "src/fdl/schemas/v2"
    dataset = json.loads((schemas / "dataset.json").read_text(encoding="utf-8"))
    lock = json.loads((schemas / "lock.json").read_text(encoding="utf-8"))
    for schema in (
        dataset["$defs"]["dependencyMap"]["additionalProperties"],
        lock["$defs"]["lockedBase"]["properties"]["requested"],
    ):
        validator = Draft202012Validator(schema)
        for term in CASES["accepted"]:
            validator.validate(declaration(term))
            assert not validator.is_valid("example/sales@" + term)
        for term in CASES["rejected"]:
            # The numeric bound is enforced by both readers after parsing.
            if term == "9007199254740992.0.0":
                continue
            assert not validator.is_valid(declaration(term)), term

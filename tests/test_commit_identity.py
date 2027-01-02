from hashlib import sha256
from pathlib import Path

import pytest

from fdl.commit import _add_hashes, _keep_decimal_bounds
from fdl.manifest import DataFile, Snapshot, StoredFile, unchanged
from fdl.project import Project


def digest(data: bytes) -> str:
    return f"sha256:{sha256(data).hexdigest()}"


@pytest.mark.parametrize("replace", ["data", "delete", None])
def test_local_identity_before_reuse(tmp_path: Path, replace: str | None) -> None:
    table = {"name": "t", "type": "table", "schema": {"fields": [
        {"fdl:id": 1, "fdl:type": "decimal(8,2)"}
    ]}}
    old = DataFile(StoredFile("data", 3, digest(b"old")), 2, lower={"1": "1.00"}, upper={"1": "2.00"},
                   deletes=DataFile(StoredFile("delete", 3, digest(b"old")), 1))
    parent = Snapshot({"resources": [table]}, {"t": [old]})
    cur = DataFile(StoredFile("data", 3), 2, deletes=DataFile(StoredFile("delete", 3), 1))
    scans = {"t": [cur]}
    for name in ("data", "delete"):
        (tmp_path / name).write_bytes(b"new" if name == replace else b"old")
    assert _add_hashes(Project(tmp_path), scans, parent, None, None) == 0
    _keep_decimal_bounds(parent.descriptor, scans, parent)
    assert unchanged(parent.tables, scans, "t") == (replace is None)
    assert cur.lower == (None if replace == "data" else old.lower)
    assert cur.upper == (None if replace == "data" else old.upper)


def test_remote_identity_requires_matching_length(tmp_path: Path) -> None:
    old = DataFile(StoredFile("data", 3, digest(b"old")), 2)
    parent = Snapshot({"resources": [{"name": "t", "type": "table"}]}, {"t": [old]})
    for size in (3, 4):
        cur = DataFile(StoredFile("data", size), 2)
        missing = _add_hashes(Project(tmp_path), {"t": [cur]}, parent, None, None)
        assert missing == int(size != 3)
        assert cur.file.hash == (old.file.hash if size == 3 else None)


def test_prior_file_must_not_mask_local_size_change(tmp_path: Path) -> None:
    from fdl.errors import FdlError

    old = DataFile(StoredFile("data", 3, digest(b"old")), 2)
    parent = Snapshot({"resources": [{"name": "t", "type": "table"}]}, {"t": [old]})
    (tmp_path / "data").write_bytes(b"longer")
    with pytest.raises(FdlError, match="another size"):
        _add_hashes(Project(tmp_path), {"t": [DataFile(StoredFile("data", 3), 2)]}, parent, None, None)


def test_managed_ducklake_replaced_parquet_is_a_data_change(tmp_path: Path) -> None:
    from test_lifecycle_full import fdl

    # Use two valid DuckLake Parquet files with identical sizes, schema, row
    # counts and bounds but a different middle value.
    def write_table(name: str, middle: int) -> Path:
        root = tmp_path / name
        root.mkdir()
        fdl(root, ["init", "--name", "shop"])
        csv = root / "sales.csv"
        csv.write_text(f"id\n1\n{middle}\n9\n", encoding="utf-8")
        fdl(root, ["add", str(csv)])
        return next(root.rglob("*.parquet"))

    original = write_table("original", 5)
    replacement = write_table("replacement", 3)
    root = tmp_path / "original"
    before = fdl(root, ["commit"]).strip()
    content = replacement.read_bytes()
    assert len(content) == original.stat().st_size
    assert content != original.read_bytes()
    original.write_bytes(content)
    assert "data changed" in fdl(root, ["status"])
    after = fdl(root, ["commit"]).strip()
    assert before != after
    project = Project.open(root)
    assert project.commit_manifest(after).tables["main.sales"][0].file.hash == digest(content)

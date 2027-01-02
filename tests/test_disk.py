"""File hashing for local publication."""

import hashlib

import pytest

from fdl import disk
from fdl.errors import FdlError


@pytest.mark.parametrize("size", [0, 1, 1024 * 1024 + 7])
def test_file_hash_matches_full_content(tmp_path, size):
    path = tmp_path / "sample"
    data = bytes(range(256)) * (size // 256) + bytes(range(size % 256))
    path.write_bytes(data)
    assert disk.sha256_file(path) == hashlib.sha256(data).hexdigest()


def test_hash_missing_file(tmp_path):
    with pytest.raises(FdlError, match="cannot open"):
        disk.sha256_file(tmp_path / "missing")

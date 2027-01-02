"""Dependency order and bounded parallelism for S3 catalog writes."""

import json
from threading import Barrier

import pytest

from fdl import rest
from fdl.errors import FdlError
from fdl.store import Store


@pytest.mark.parametrize("conflict", [False, True])
def test_namespace_responses_run_together_before_index(conflict: bool) -> None:
    catalog = rest.Catalog()
    for ns in ("a", "b"):
        catalog.add(f"{ns}.t", f"https://example.org/{ns}", {"comment": "表"})
    written = {}
    namespaces = Barrier(4)  # Two responses per namespace.

    class Remote(Store):
        is_s3 = True

        def create(self, key, data):
            body = json.loads(data)
            if "namespace" in body or "identifiers" in body:
                assert len([k for k in written if k.endswith("/tables/t")]) == 2
                namespaces.wait(timeout=5)
                if conflict and key == "rest/id/v1/namespaces/b":
                    return False
            elif "namespaces" in body:
                assert len(written) == 6
            elif "endpoints" in body:
                assert len(written) == 7
            written[key] = data
            return True

        def read(self, key):
            return None

    store = Remote()
    if conflict:
        with pytest.raises(FdlError, match="missing .* after conditional write"):
            catalog.write(store, "id")
        assert not any(k.endswith(("/namespaces", "/config")) for k in written)
    else:
        catalog.write(store, "id")
        assert written == {
            key: json.dumps(value, separators=(",", ":"), ensure_ascii=False).encode()
            for key, value in catalog.objects(store, "id")
        }


def test_catalog_retry_across_batches() -> None:
    from types import SimpleNamespace

    catalog = rest.Catalog()
    for i in range(37):
        catalog.add(f"n{i}.t", f"https://example.org/{i}", None)

    class Remote(Store):
        is_s3 = True

        def __init__(self):
            self.saved = {}

        def create(self, key, data):
            if key in self.saved:
                return False
            self.saved[key] = data
            return True

        def read(self, key):
            return SimpleNamespace(bytes=self.saved[key])

    store = Remote()
    catalog.write(store, "id")
    expected = {key: json.dumps(value, separators=(",", ":")).encode()
                for key, value in catalog.objects(store, "id")}
    assert store.saved == expected
    catalog.write(store, "id")
    assert store.saved == expected
    store.saved["rest/id/v1/namespaces/n36/tables"] = b"{}"
    del store.saved["rest/id/v1/config"]
    with pytest.raises(FdlError, match="conflicting catalog response"):
        catalog.write(store, "id")
    assert "rest/id/v1/config" not in store.saved

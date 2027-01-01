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
    namespaces = Barrier(8)  # Two namespaces, two responses, two paths each.

    class Remote(Store):
        is_s3 = True

        def create(self, key, data):
            body = json.loads(data)
            if "namespace" in body or "identifiers" in body:
                assert len([k for k in written if k.endswith("/tables/t")]) == 4
                namespaces.wait(timeout=5)
                if conflict and key == "rest/id/v1/namespaces/b":
                    return False
            elif "namespaces" in body:
                assert len(written) >= 12
            elif "endpoints" in body:
                assert len(written) == 14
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

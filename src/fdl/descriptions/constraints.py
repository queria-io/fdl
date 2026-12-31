"""Resolve keys after collecting the descriptions of all tables."""

from __future__ import annotations

import copy
import json
import sys
from typing import Any

from fdl.errors import FdlError
from fdl.manifest import ENTITY, primary_key, qualified

KEYS: tuple[tuple[str, str], ...] = (
    ("unique_keys", "uniqueKeys"),
    ("foreign_keys", "foreignKeys"),
)

_KEY_TYPES = frozenset(
    {
        "int",
        "long",
        "integer",
        "boolean",
        "string",
        "uuid",
        "date",
        "time",
        "datetime",
        "timestamp",
        "timestamptz",
    }
)


def _array(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _json_compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False, sort_keys=True)


def inline(resource: dict[str, Any], desc: dict[str, Any], at: str, report: Any) -> None:
    """Extract inline schema uniqueKeys/foreignKeys into a table description."""
    schema = resource.get("schema")
    if not isinstance(schema, dict):
        return
    for key, standard in KEYS:
        if standard not in schema:
            continue
        lst = copy.deepcopy(schema[standard])
        if key in desc:
            report.errors.append(f"{at}: both {key} and schema/{standard} supplied")
        if standard == "foreignKeys" and isinstance(lst, list):
            for fk in lst:
                if not isinstance(fk, dict):
                    continue
                if isinstance(fk.get("fields"), str):
                    fk["fields"] = [fk["fields"]]
                ref = fk.get("reference")
                if isinstance(ref, dict):
                    if isinstance(ref.get("fields"), str):
                        ref["fields"] = [ref["fields"]]
                    if ref.get("resource") == "":
                        ref.pop("resource", None)
        desc[key] = lst


def normalize(
    record: dict[str, Any],
    name: str,
    spelling: dict[str, str],
) -> None:
    """Normalize column and table casing in unique_keys and foreign_keys."""

    def _correct(columns: Any, table: str) -> None:
        if not isinstance(columns, list):
            return
        for i, c in enumerate(columns):
            if isinstance(c, str):
                actual = spelling.get(f"{table}.{c}".lower())
                if actual is not None:
                    columns[i] = actual

    for key in _array(record.get("unique_keys")):
        _correct(key, name)

    for fk in _array(record.get("foreign_keys")):
        if not isinstance(fk, dict):
            continue
        if "fields" in fk:
            _correct(fk["fields"], name)
        ref = fk.get("reference")
        if not isinstance(ref, dict):
            continue
        target = name
        raw = ref.get("resource")
        if isinstance(raw, str) and raw:
            target = qualified(raw).lower()
            if target == name:
                ref.pop("resource", None)
            else:
                ref["resource"] = target
        if "fields" in ref:
            _correct(ref["fields"], target)


def _names(value: Any) -> frozenset[str]:
    return frozenset(item for item in _array(value) if isinstance(item, str))


def signature(key: Any, table: str) -> str:
    """Canonical signature for a unique key or foreign key.

    Order does not matter for uniqueness, but each foreign key pair is positional.
    """
    if isinstance(key, list):
        return _json_compact(sorted(_names(key)))
    ref = key.get("reference") if isinstance(key, dict) else None
    ref_resource = ref.get("resource") if isinstance(ref, dict) else None
    target = qualified(ref_resource if isinstance(ref_resource, str) else table)
    left = _array(key.get("fields") if isinstance(key, dict) else None)
    right = _array(ref.get("fields") if isinstance(ref, dict) else None)
    pairs: dict[str, str] = {}
    for a, b in zip(left, right):
        if isinstance(a, str) and isinstance(b, str):
            pairs[a] = b
    return _json_compact([target, dict(sorted(pairs.items()))])


def apply(dataset: dict[str, Any], tables: dict[str, dict[str, Any]]) -> None:
    """Move primary_key, unique_keys, foreign_keys, and column entities into resources and validate."""
    resources = dataset.get("resources")
    if not isinstance(resources, list):
        return
    for r in resources:
        qname = qualified(r["name"])
        r["name"] = qname
        table = tables[qname]
        if "primary_key" in table:
            r["schema"]["primaryKey"] = table.pop("primary_key")
        r.pop("primary_key", None)
        for key, standard in KEYS:
            if key in table:
                lst = table.pop(key)
                if key == "foreign_keys" and isinstance(lst, list):
                    for fk in lst:
                        if isinstance(fk, dict) and isinstance(fk.get("reference"), dict):
                            ref = fk["reference"]
                            target = ref.get("resource")
                            if isinstance(target, str):
                                qtarget = qualified(target)
                                if qtarget == qname:
                                    ref.pop("resource", None)
                                else:
                                    ref["resource"] = qtarget
                r["schema"][standard] = lst
        fields = r["schema"]["fields"]
        for col in _array(table.get("columns")):
            if isinstance(col, dict) and "entity" in col:
                for f in fields:
                    if isinstance(f, dict) and f.get("name") == col.get("name"):
                        f["entity"] = copy.deepcopy(col["entity"])
                        break
    validate_keys(resources)


def _column(r: dict[str, Any], key: Any) -> tuple[str, Any]:
    name = _json_compact(r.get("name"))
    key_str = _json_compact(key)
    fields = _array(r.get("schema", {}).get("fields") if isinstance(r.get("schema"), dict) else None)
    col = next((c for c in fields if isinstance(c, dict) and c.get("name") == key), None)
    if col is None:
        raise FdlError(f"{name}: unknown key column {key_str}")
    raw_kind = col.get("fdl:type") if "fdl:type" in col else col.get("type")
    kind = raw_kind if isinstance(raw_kind, str) else ""
    if not (kind in _KEY_TYPES or kind.startswith("decimal(")):
        raise FdlError(f"{name}.{key_str}: unsupported key type {kind}")
    # The width of an integer does not matter to a comparison.
    if kind in ("int", "long"):
        kind = "integer"
    entity = col.get(ENTITY) if ENTITY in col else col.get("entity")
    return kind, entity


def _indexed(resources: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for r in resources:
        if isinstance(r, dict) and "schema" in r and isinstance(r.get("name"), str):
            out[r["name"]] = r
    return dict(sorted(out.items()))


def _foreign_key(
    indexed: dict[str, dict[str, Any]],
    name: str,
    r: dict[str, Any],
    fk: dict[str, Any],
) -> None:
    to = fk.get("reference") if isinstance(fk, dict) else None
    ref_resource = to.get("resource") if isinstance(to, dict) else None
    target = ref_resource if isinstance(ref_resource, str) else name
    parent = indexed.get(target)
    if parent is None:
        raise FdlError(f"{name}: unknown foreign key target {target}")
    left = _array(fk.get("fields") if isinstance(fk, dict) else None)
    right = _array(to.get("fields") if isinstance(to, dict) else None)
    if not left or len(left) != len(right):
        raise FdlError(f"{name}: unequal foreign key column counts in {_json_compact(fk)}")
    for a, b in zip(left, right):
        t, e = _column(r, a)
        u, f = _column(parent, b)
        if t != u:
            raise FdlError(
                f"{name}.{_json_compact(a)} ({t}) and {target}.{_json_compact(b)} ({u}): incompatible key types"
            )
        if isinstance(e, str) and isinstance(f, str) and e != f:
            print(
                f"warning: {name}.{_json_compact(a)} and {target}.{_json_compact(b)} "
                f"have different entities {_json_compact(e)} and {_json_compact(f)}",
                file=sys.stderr,
            )
    pk = primary_key(parent)
    parent_uks = _array(
        parent.get("schema", {}).get("uniqueKeys")
        if isinstance(parent.get("schema"), dict)
        else None
    )
    to_fields = to.get("fields") if isinstance(to, dict) else None
    target_names = _names(to_fields)
    if not any(_names(k) == target_names for k in (*parent_uks, pk)):
        raise FdlError(
            f"{name}: {target} has no primary or unique key on {_json_compact(to_fields)}"
        )


def drop_unfit_keys(resources: list[dict[str, Any]]) -> None:
    """Drop the unique and foreign keys that do not fit the tables, such as those of
    a column or a table that restored data lacks.
    """
    # Foreign keys come last, since they need the keys that are left.
    for kind in ("uniqueKeys", "foreignKeys"):
        idx = _indexed(resources)
        kept_per_resource: list[list[Any]] = []
        for r in resources:
            schema = r.get("schema") if isinstance(r, dict) else None
            keys = _array(schema.get(kind) if isinstance(schema, dict) else None)
            kept: list[Any] = []
            for key in keys:
                if kind == "uniqueKeys":
                    pk = primary_key(r)
                    if _names(key) == _names(pk):
                        continue
                    ok = True
                    for c in _array(key):
                        try:
                            _column(r, c)
                        except FdlError:
                            ok = False
                            break
                    if ok:
                        kept.append(copy.deepcopy(key))
                else:
                    rname = r.get("name") if isinstance(r.get("name"), str) else ""
                    try:
                        _foreign_key(idx, rname, r, key)
                        kept.append(copy.deepcopy(key))
                    except FdlError:
                        pass
            kept_per_resource.append(kept)

        for r, kept in zip(resources, kept_per_resource):
            schema = r.get("schema") if isinstance(r, dict) else None
            if not isinstance(schema, dict):
                continue
            if not kept:
                schema.pop(kind, None)
            else:
                schema[kind] = kept


def validate_keys(resources: list[dict[str, Any]]) -> None:
    """Validate all uniqueKeys and foreignKeys across table resources."""
    idx = _indexed(resources)
    for name, r in idx.items():
        schema = r.get("schema", {})
        pk = primary_key(r)
        pk_names = _names(pk)
        seen: set[frozenset[str]] = set()
        for uk in _array(schema.get("uniqueKeys")):
            uk_names = _names(uk)
            if uk_names == pk_names:
                raise FdlError(
                    f"{name}: unique key {_json_compact(uk)} repeats the primary key"
                )
            if uk_names in seen:
                raise FdlError(f"{name}: duplicate unique key {_json_compact(uk)}")
            seen.add(uk_names)
            for c in _array(uk):
                _column(r, c)
        refs: set[str] = set()
        for fk in _array(schema.get("foreignKeys")):
            _foreign_key(idx, name, r, fk)
            sig = signature(fk, name)
            if sig in refs:
                raise FdlError(f"{name}: duplicate foreign key {_json_compact(fk)}")
            refs.add(sig)

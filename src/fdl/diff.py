"""Compare two commit manifests to determine semver level and human-readable diffs."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum
import json
from typing import Any

from fdl import manifest
from fdl.manifest import (
    CIRCUMSTANCES,
    DEPENDENCIES,
    PROFILE,
    UNCHECKED,
    Snapshot,
    qualified,
)


class Level(IntEnum):
    PATCH = 0
    MINOR = 1
    MAJOR = 2


@dataclass
class Change:
    level: Level
    at: str
    what: str

    def __str__(self) -> str:
        lvl = {Level.PATCH: "patch", Level.MINOR: "minor", Level.MAJOR: "major"}[self.level]
        target = self.at if self.at else "dataset"
        return f"{lvl}  {target}: {self.what}"


PHYSICAL_TABLE = (
    "type",
    "fdl:lastColumnId",
    "name",
    "schema",
    "path",
    "format",
    "mediatype",
    PROFILE,
    UNCHECKED,
)

PHYSICAL_FIELD = (
    "name",
    "type",
    "fdl:id",
    "fdl:type",
    "fdl:fields",
    "fdl:element",
    "fdl:key",
    "fdl:value",
)

_NESTED = (
    ("fdl:element", "element"),
    ("fdl:key", "key"),
    ("fdl:value", "value"),
)


def normalize_keys(schema: dict[str, Any]) -> None:
    """Canonicalize uniqueKeys and foreignKeys in-place for comparison copies."""
    if isinstance(schema.get("uniqueKeys"), list):
        ukeys = schema["uniqueKeys"]
        for fields in ukeys:
            if isinstance(fields, list):
                fields.sort(key=lambda v: (1, v) if isinstance(v, str) else (0, ""))
        ukeys.sort(key=lambda v: json.dumps(v, sort_keys=True, separators=(",", ":")))

    if isinstance(schema.get("foreignKeys"), list):
        fkeys = schema["foreignKeys"]
        for key in fkeys:
            if not isinstance(key, dict):
                continue
            fields = key.get("fields")
            ref = key.get("reference")
            target = ref.get("fields") if isinstance(ref, dict) else None
            if isinstance(fields, list) and isinstance(target, list) and len(fields) == len(target):
                pairs = sorted(
                    zip(fields, target),
                    key=lambda pair: (1, pair[0]) if isinstance(pair[0], str) else (0, ""),
                )
                key["fields"] = [a for a, _ in pairs]
                ref["fields"] = [b for _, b in pairs]

        def _fk_sort_key(key: Any) -> tuple[str, str, str]:
            if not isinstance(key, dict):
                return ("null", "null", "null")
            ref = key.get("reference")
            ref_dict = ref if isinstance(ref, dict) else {}
            return (
                json.dumps(key.get("fields"), sort_keys=True, separators=(",", ":")),
                json.dumps(ref_dict.get("resource"), sort_keys=True, separators=(",", ":")),
                json.dumps(ref_dict.get("fields"), sort_keys=True, separators=(",", ":")),
            )

        fkeys.sort(key=_fk_sort_key)


@dataclass
class TableData:
    paths: set[str] = field(default_factory=set)
    vectors: dict[str, bytes] = field(default_factory=dict)
    rows: int = 0

    @classmethod
    def read(cls, snapshot: Snapshot, resource: dict[str, Any]) -> TableData:
        data = cls()
        name = resource.get("name", "")
        for df in manifest.scan(snapshot.tables, name):
            data.rows += df.rows or 0
            data.paths.add(
                json.dumps(
                    [df.file.path, df.file.hash, df.file.bytes, df.rows],
                    separators=(",", ":"),
                )
            )
            if df.vector is not None and df.deletes is None:
                data.rows -= df.vector_rows
                data.paths.add(json.dumps([df.file.path, df.vector_rows]))
                data.vectors[df.file.path] = df.vector
            if df.deletes is not None:
                del_rows = df.deletes.rows or 0
                data.rows -= min(del_rows, data.rows)
                data.paths.add(
                    json.dumps(
                        [df.file.path, df.deletes.file.path, df.deletes.file.hash, df.deletes.rows],
                        separators=(",", ":"),
                    )
                )
                if df.vector is not None:
                    data.vectors[df.file.path] = df.vector
        return data


def _named(items: Any) -> list[tuple[str, dict[str, Any]]]:
    if not isinstance(items, list):
        return []
    out: list[tuple[str, dict[str, Any]]] = []
    for item in items:
        if isinstance(item, dict) and isinstance(item.get("name"), str):
            out.append((item["name"], item))
    return out


def _find(items: list[tuple[str, dict[str, Any]]], name: str) -> dict[str, Any] | None:
    for n, obj in items:
        if n == name:
            return obj
    return None


def _tables(desc: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
    return [(qualified(r.get("name", "")), r) for r in manifest.tables(desc)]


def compare(before: Snapshot, after: Snapshot) -> list[Change]:
    return compare_with(
        before.descriptor,
        after.descriptor,
        lambda _name, tbl: TableData.read(before, tbl),
        lambda _name, tbl: TableData.read(after, tbl),
    )


_MISSING = object()


def compare_with(
    before: dict[str, Any],
    after: dict[str, Any],
    old_data: Callable[[str, dict[str, Any]], TableData],
    new_data: Callable[[str, dict[str, Any]], TableData],
) -> list[Change]:
    changes: list[Change] = []

    def add(lvl: Level, at: str, what: str) -> None:
        changes.append(Change(lvl, at, what))

    def diff_descriptions(at: str, a: dict[str, Any], b: dict[str, Any], skip: set[str]) -> None:
        for key in sorted(set(a.keys()) | set(b.keys())):
            if key not in skip and a.get(key, _MISSING) != b.get(key, _MISSING):
                severity = Level.PATCH if key in {"title", "description"} else Level.MINOR
                add(severity, at, f"{key} changed")

    def diff_keys(at: str, a_schema: dict[str, Any], b_schema: dict[str, Any]) -> None:
        if a_schema.get("primaryKey", _MISSING) != b_schema.get("primaryKey", _MISSING):
            severity = Level.MAJOR if a_schema.get("primaryKey") else Level.MINOR
            add(severity, at, "primaryKey changed")
        norm_pair: list[dict[str, Any]] = []
        for s in (a_schema, b_schema):
            copy_s: dict[str, Any] = {}
            for kind in ("uniqueKeys", "foreignKeys"):
                if kind in s:
                    copy_s[kind] = json.loads(json.dumps(s[kind]))
            normalize_keys(copy_s)
            norm_pair.append(copy_s)
        old_k, new_k = norm_pair
        for kind, label in (("uniqueKeys", "unique key"), ("foreignKeys", "foreign key")):
            raw_a = old_k.get(kind)
            raw_b = new_k.get(kind)
            a_list = raw_a if isinstance(raw_a, list) else []
            b_list = raw_b if isinstance(raw_b, list) else []
            for item in a_list:
                if item not in b_list:
                    add(
                        Level.MAJOR,
                        at,
                        f"{label} removed: {json.dumps(item, separators=(',', ':'), ensure_ascii=False)}",
                    )
            for item in b_list:
                if item not in a_list:
                    add(
                        Level.MINOR,
                        at,
                        f"{label} added: {json.dumps(item, separators=(',', ':'), ensure_ascii=False)}",
                    )

    def diff_types(at: str, a: dict[str, Any], b: dict[str, Any]) -> None:
        ta, tb = a.get("fdl:type"), b.get("fdl:type")
        if ta != tb:
            sa = ta if isinstance(ta, str) else "unknown"
            sb = tb if isinstance(tb, str) else "unknown"
            add(Level.MAJOR, at, f"type changed from {sa} to {sb}")
            return
        for key, label in _NESTED:
            na, nb = a.get(key), b.get(key)
            if isinstance(na, dict) and isinstance(nb, dict):
                diff_types(f"{at}.{label}", na, nb)
        diff_fields(at, a.get("fdl:fields"), b.get("fdl:fields"))

    def diff_fields(at: str, a_fields: Any, b_fields: Any) -> None:
        before_f = _named(a_fields)
        after_f = _named(b_fields)
        for fname, fa in before_f:
            fat = f"{at}.{fname}"
            fb = _find(after_f, fname)
            if fb is None:
                add(Level.MAJOR, fat, "column removed")
            else:
                diff_types(fat, fa, fb)
                diff_descriptions(fat, fa, fb, set(PHYSICAL_FIELD))
        for fname, _ in after_f:
            if _find(before_f, fname) is None:
                add(Level.MINOR, f"{at}.{fname}", "column added")

    root_skip = set(CIRCUMSTANCES) | {"$schema", "resources", "fdl:schemas", DEPENDENCIES}
    diff_descriptions("", before, after, root_skip)

    old_schemas = _named(before.get("fdl:schemas"))
    new_schemas = _named(after.get("fdl:schemas"))
    for sname in sorted({n for n, _ in old_schemas} | {n for n, _ in new_schemas}):
        sa = _find(old_schemas, sname) or {}
        sb = _find(new_schemas, sname) or {}
        diff_descriptions(f"schema {sname}", sa, sb, {"name"})

    old_deps = _named(before.get(DEPENDENCIES))
    new_deps = _named(after.get(DEPENDENCIES))
    for dname in sorted({n for n, _ in old_deps} | {n for n, _ in new_deps}):
        at = f"dependency {dname}"
        da = _find(old_deps, dname)
        db = _find(new_deps, dname)
        if da is not None and db is not None:
            if da.get("id", _MISSING) != db.get("id", _MISSING):
                add(Level.MINOR, at, "another dataset")
            elif da.get("commit") != db.get("commit") or da.get("version") != db.get("version"):
                va = da.get("version") if isinstance(da.get("version"), str) else ""
                vb = db.get("version") if isinstance(db.get("version"), str) else ""
                add(Level.PATCH, at, f"version {va} to {vb}")
            elif da != db:
                add(Level.PATCH, at, "pin changed")
        elif da is None:
            add(Level.MINOR, at, "added")
        else:
            add(Level.MINOR, at, "removed")

    def _non_asset_docs(m: dict[str, Any]) -> list[tuple[str, dict[str, Any]]]:
        return [
            (d.get("name", ""), d)
            for d in manifest.documents(m)
            if not manifest.is_asset(d)
        ]

    old_docs = _non_asset_docs(before)
    new_docs = _non_asset_docs(after)
    for dname in sorted({n for n, _ in old_docs} | {n for n, _ in new_docs}):
        da = _find(old_docs, dname)
        db = _find(new_docs, dname)
        label = "resource" if manifest.SOURCE_PATH in (db or da or {}) else "document"
        if da is not None and db is not None:
            if label == "resource":
                # The relative source path is only a hint for restoring a checkout.
                da = {k: v for k, v in da.items() if k != manifest.SOURCE_PATH}
                db = {k: v for k, v in db.items() if k != manifest.SOURCE_PATH}
            if da != db:
                add(Level.MINOR if label == "resource" else Level.PATCH, f"{label} {dname}", "changed")
        elif da is None:
            add(Level.MINOR, f"{label} {dname}", "added")
        else:
            add(Level.MAJOR if label == "resource" else Level.MINOR, f"{label} {dname}", "removed")

    old_tables = _tables(before)
    new_tables = _tables(after)
    for tname, ta in old_tables:
        tb = _find(new_tables, tname)
        if tb is None:
            add(Level.MAJOR, tname, "table removed")
            continue
        sa = ta.get("schema") if isinstance(ta.get("schema"), dict) else {}
        sb = tb.get("schema") if isinstance(tb.get("schema"), dict) else {}
        diff_fields(tname, sa.get("fields"), sb.get("fields"))
        diff_keys(tname, sa, sb)
        diff_descriptions(tname, ta, tb, set(PHYSICAL_TABLE))
        da = old_data(tname, ta)
        db = new_data(tname, tb)
        vec_changed = any(
            path in db.vectors and db.vectors[path] != blob
            for path, blob in da.vectors.items()
        )
        if da.paths != db.paths or da.rows != db.rows or vec_changed:
            if da.rows == db.rows:
                msg = f"data changed, still {db.rows} rows"
            else:
                msg = f"data changed, {da.rows} to {db.rows} rows"
            add(Level.PATCH, tname, msg)

    for tname, tb in new_tables:
        if _find(old_tables, tname) is None:
            rows = new_data(tname, tb).rows
            add(Level.MINOR, tname, f"table added, {rows} rows")

    return changes


def level(changes: list[Change]) -> Level:
    if not changes:
        return Level.PATCH
    return max(c.level for c in changes)


def losses(before: Snapshot, after: Snapshot) -> list[str]:
    """Detect suspicious row or column value losses between two snapshots."""
    old_tables = _tables(before.descriptor)
    new_tables = _tables(after.descriptor)
    found: list[str] = []
    for name, ta in old_tables:
        tb = _find(new_tables, name)
        if tb is None:
            continue
        rows = TableData.read(before, ta).rows
        left = TableData.read(after, tb).rows
        if left < (rows + 1) // 2:
            found.append(f"table {name} went from {rows} to {left} rows")
        had = _has_values(before, ta)
        has = _has_values(after, tb)
        for col, some in had.items():
            if some and left > 0 and has.get(col) is False:
                found.append(f"column {col} of table {name} no longer has any value")
    return found


def _has_values(snapshot: Snapshot, resource: dict[str, Any]) -> dict[str, bool]:
    files = manifest.scan(snapshot.tables, resource.get("name", ""))
    out: dict[str, bool] = {}
    schema = resource.get("schema") if isinstance(resource.get("schema"), dict) else {}
    for col_name, fld in _named(schema.get("fields")):
        fid = fld.get("fdl:id")
        if fid is None:
            continue
        fid_str = str(fid)
        each: list[bool | None] = []
        for df in files:
            nulls = df.nulls.get(fid_str)
            if not isinstance(nulls, int) or isinstance(nulls, bool) or nulls < 0 or df.rows is None:
                each.append(None)
                continue
            vals = max(0, df.rows - nulls)
            del_rows = df.deletes.rows if df.deletes and df.deletes.rows is not None else df.vector_rows
            if vals == 0 or vals > del_rows:
                each.append(vals > 0)
            else:
                each.append(None)
        if True in each:
            out[col_name] = True
        elif each and None not in each:
            out[col_name] = False
    return out

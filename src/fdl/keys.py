"""Validate primary, unique, and foreign keys of one snapshot against its logical tables."""

from __future__ import annotations

from collections.abc import Callable
import copy
import json
import sys
from typing import Any

from fdl import manifest
from fdl.errors import FdlError
from fdl.manifest import UNCHECKED, Snapshot
from fdl.profile import Source, Sources, data
from fdl.sql import sql_ident

PRIMARY = "primary_key"
UNIQUE = "unique_keys"
FOREIGN = "foreign_keys"
KINDS: tuple[str, str, str] = (PRIMARY, UNIQUE, FOREIGN)
_EXAMPLES = 3
_SPLIT = 8
_MAX_PARTS = _SPLIT**3

_UNAVAILABLE_PREFIXES = (
    "IO Error:",
    "HTTP Error:",
    "Permission Error:",
    "deleted rows can be read only through DuckLake",
    "the table has no data files",
)


def _list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _unchecked(table: dict[str, Any], kind: str) -> bool:
    return kind in _list(table.get(UNCHECKED))


def _canonical_json(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), sort_keys=True, ensure_ascii=False)


def _normalize_keys(schema: dict[str, Any]) -> None:
    """Normalize uniqueKeys and foreignKeys on a comparison copy of a schema dict."""
    ukeys = schema.get("uniqueKeys")
    if isinstance(ukeys, list):
        for fields in ukeys:
            if isinstance(fields, list):
                fields.sort(key=lambda v: v if isinstance(v, str) else "")
        ukeys.sort(key=_canonical_json)

    fkeys = schema.get("foreignKeys")
    if isinstance(fkeys, list):
        for key in fkeys:
            if not isinstance(key, dict):
                continue
            fields = key.get("fields")
            ref = key.get("reference")
            target = ref.get("fields") if isinstance(ref, dict) else None
            if not isinstance(fields, list) or not isinstance(target, list):
                continue
            if len(fields) != len(target):
                continue
            pairs = sorted(
                zip(fields, target),
                key=lambda pair: pair[0] if isinstance(pair[0], str) else "",
            )
            key["fields"] = [a for a, _ in pairs]
            ref["fields"] = [b for _, b in pairs]
        fkeys.sort(
            key=lambda k: (
                _canonical_json(k.get("fields") if isinstance(k, dict) else None),
                _canonical_json(
                    k.get("reference", {}).get("resource")
                    if isinstance(k, dict) and isinstance(k.get("reference"), dict)
                    else None
                ),
                _canonical_json(
                    k.get("reference", {}).get("fields")
                    if isinstance(k, dict) and isinstance(k.get("reference"), dict)
                    else None
                ),
            )
        )


def mark(resource: dict[str, Any], kind: str, missing: bool) -> None:
    """Update `fdl:unchecked` on a table resource for a key kind."""
    schema = resource.get("schema")
    records_checks = isinstance(schema, dict) and (
        "uniqueKeys" in schema or "foreignKeys" in schema
    )
    if not missing and not records_checks and UNCHECKED not in resource:
        return
    marks = [
        k
        for k in KINDS
        if (missing if k == kind else _unchecked(resource, k))
    ]
    if not marks and not records_checks:
        resource.pop(UNCHECKED, None)
    else:
        resource[UNCHECKED] = marks


def _target(
    resources: list[dict[str, Any]],
    table: dict[str, Any],
    fk: dict[str, Any],
) -> dict[str, Any] | None:
    ref = fk.get("reference")
    if not isinstance(ref, dict):
        return None
    name = ref.get("resource")
    if name is not None:
        return next(
            (r for r in resources if r.get("name") == name and manifest.is_table(r)),
            None,
        )
    return table


def _target_kind(table: dict[str, Any], fk: dict[str, Any]) -> str:
    pk = _list(manifest.primary_key(table))
    ref = fk.get("reference")
    fields = _list(ref.get("fields") if isinstance(ref, dict) else None)
    if len(pk) == len(fields) and all(f in pk for f in fields):
        return PRIMARY
    return UNIQUE


def _definitions(table: dict[str, Any], kind: str) -> dict[str, Any]:
    schema = table.get("schema")
    out: dict[str, Any] = {}
    if isinstance(schema, dict):
        for key in ("uniqueKeys", "foreignKeys"):
            if (kind == FOREIGN or (kind == UNIQUE and key == "uniqueKeys")) and key in schema:
                out[key] = copy.deepcopy(schema[key])
    _normalize_keys(out)
    return out


def reusable(
    resources: list[dict[str, Any]],
    previous: list[dict[str, Any]],
    table: dict[str, Any],
    kind: str,
) -> bool:
    """Whether a key check result from `previous` can be reused for `table`."""
    return _reusable_in(resources, previous, table, kind, lambda _: True)


def _reusable_in(
    resources: list[dict[str, Any]],
    previous: list[dict[str, Any]],
    table: dict[str, Any],
    kind: str,
    same: Callable[[str], bool],
) -> bool:
    def matches(current: dict[str, Any], key: str) -> bool:
        prev = next(
            (
                p
                for p in previous
                if p.get("name") == current.get("name") and isinstance(p.get("schema"), dict)
            ),
            None,
        )
        if prev is None:
            return False
        prev_unchecked = prev.get(UNCHECKED)
        has_new_check = key == PRIMARY or (
            isinstance(prev_unchecked, list)
            and (
                len(prev_unchecked) == 0
                or any(k in (UNIQUE, FOREIGN) for k in prev_unchecked)
            )
        )
        if not has_new_check or _unchecked(prev, key):
            return False
        cname = current.get("name")
        if not isinstance(cname, str) or not same(cname):
            return False
        if data(prev) != data(current):
            return False
        if kind != UNIQUE and manifest.primary_key(prev) != manifest.primary_key(current):
            return False
        if kind != PRIMARY and _definitions(prev, kind) != _definitions(current, kind):
            return False
        return True

    if not matches(table, kind):
        return False
    if kind != FOREIGN:
        return True
    schema = table.get("schema")
    fkeys = _list(schema.get("foreignKeys") if isinstance(schema, dict) else None)
    for fk in fkeys:
        if not isinstance(fk, dict):
            return False
        other = _target(resources, table, fk)
        if other is None:
            return False
        tkey = _target_kind(other, fk)
        if _unchecked(other, tkey) or not matches(other, tkey):
            return False
    return True


def check(
    resources: list[dict[str, Any]],
    parent: Snapshot | None,
    sources: Sources,
) -> None:
    """Check all local keys before any references, including cycles and self-references.

    Revisits every unchecked kind on a later commit. Raises `FdlError` on key violations.
    """
    previous = _list(parent.get("resources") if parent is not None else None)
    errors: list[str] = []

    def same_files(name: str) -> bool:
        return parent is not None and manifest.unchanged(
            parent.tables, sources.tables, name
        )

    for kind in KINDS:
        for i in range(len(resources)):
            table = resources[i]
            if not manifest.is_table(table):
                continue
            schema = table.get("schema")
            if kind == PRIMARY:
                pk = manifest.primary_key(table)
                keys = [pk] if pk is not None else []
            elif kind == UNIQUE:
                keys = _list(schema.get("uniqueKeys") if isinstance(schema, dict) else None)
            else:
                keys = _list(schema.get("foreignKeys") if isinstance(schema, dict) else None)

            if not keys or _reusable_in(resources, previous, table, kind, same_files):
                missing = False
            else:
                missing = _check_kind(resources, table, kind, keys, sources, errors)
            if missing and kind == FOREIGN and any(
                k.get("reference", {}).get("resource") == "fdl.resources" for k in keys
            ):
                raise FdlError(f"cannot verify resource references in {table['name']}")
            mark(resources[i], kind, missing)

    if errors:
        joined = "\n  ".join(errors)
        raise FdlError(f"key violations: correct the data or the declaration\n  {joined}")


def _check_kind(
    resources: list[dict[str, Any]],
    table: dict[str, Any],
    kind: str,
    keys: list[Any],
    sources: Sources,
    errors: list[str],
) -> bool:
    name = table.get("name")
    if not isinstance(name, str):
        raise FdlError("table without name")
    label = kind.replace("_", " ")

    def warn(reason: str) -> None:
        print(f"warning: {label} of table {name} not checked: {reason}", file=sys.stderr)

    if not sources.can_read(table):
        warn("data files unavailable")
        return True

    missing = False
    for key in keys:
        other: dict[str, Any] | None = None
        if kind == FOREIGN:
            if not isinstance(key, dict):
                raise FdlError("unknown foreign key target")
            other = _target(resources, table, key)
            if other is None:
                raise FdlError("unknown foreign key target")
            if _unchecked(other, _target_kind(other, key)):
                warn(f'referenced key of "{other.get("name")}" not checked')
                missing = True
                continue
            if not sources.same_location(table, other):
                warn(f'cannot join local and remote data for "{other.get("name")}"')
                missing = True
                continue

        try:
            source = sources.of(table)
        except Exception as exc:
            warn(str(exc))
            return True

        try:
            if other is not None:
                found = _references(source, table, key, other)
            else:
                found = _violations(source, table, key, kind == PRIMARY)
        except Exception as exc:
            if _unavailable(exc):
                warn(str(exc))
                missing = True
                continue
            raise FdlError(f"checking {label} of table {name}: {exc}") from exc

        for err_msg in found:
            errors.append(f"{name}: {err_msg}")
    return missing


def _unavailable(error: Exception) -> bool:
    text = str(error)
    return any(text.startswith(prefix) for prefix in _UNAVAILABLE_PREFIXES)


def _columns(key: Any) -> list[str]:
    return [c for c in _list(key) if isinstance(c, str)]


def _references(
    source: Source,
    table: dict[str, Any],
    fk: dict[str, Any],
    other: dict[str, Any],
) -> list[str]:
    left = source.relation(table)
    right = source.relation(other)
    fields = _columns(fk.get("fields"))
    ref = fk.get("reference")
    targets = _columns(ref.get("fields") if isinstance(ref, dict) else None)
    present = " AND ".join(f"src.{sql_ident(c)} IS NOT NULL" for c in fields)
    equality = " AND ".join(
        f"src.{sql_ident(a)} = dst.{sql_ident(b)}" for a, b in zip(fields, targets)
    )
    sql = (
        f"SELECT count(*) FROM {left} AS src ANTI JOIN {right} AS dst "
        f"ON {equality} WHERE {present}"
    )
    row = source.db.execute(sql).fetchone()
    unmatched = int(row[0]) if row is not None else 0
    if unmatched == 0:
        return []
    other_name = other.get("name") if isinstance(other.get("name"), str) else ""
    return [
        f"foreign key ({', '.join(fields)}) -> {other_name} ({', '.join(targets)}) "
        f"unmatched rows: {unmatched}"
    ]


def _violations(
    source: Source,
    resource: dict[str, Any],
    key: Any,
    primary: bool,
) -> list[str]:
    relation = source.relation(resource)
    cols = _columns(key)
    quoted = [sql_ident(c) for c in cols]
    shown = ", ".join(cols)
    found: list[str] = []
    empty = " OR ".join(f"{q} IS NULL" for q in quoted)
    if primary:
        row = source.db.execute(
            f"SELECT count(*) FROM {relation} WHERE {empty}"
        ).fetchone()
        null_rows = int(row[0]) if row is not None else 0
        if null_rows > 0:
            found.append(f"({shown}) is empty in {null_rows} rows")

    col_list = ", ".join(quoted)
    keys, rows, examples = _repeated(source, relation, empty, col_list)
    if keys > 0:
        shown_examples = ", ".join(f"({key})" for key in examples)
        found.append(
            f"{keys} values of ({shown}) repeat, in {rows} rows, such as {shown_examples}"
        )
    return found


def _repeated(
    source: Source, relation: str, empty: str, col_list: str
) -> tuple[int, int, list[str]]:
    """Count repeated keys and their rows, and pick the most frequent ones.

    DuckDB can run out of memory on a large GROUP BY even when it spills to disk. Split the
    keys by hash then, so that equal keys stay in one scan and every row is still checked.
    """
    import duckdb

    keys = rows = 0
    examples: list[tuple[int, str]] = []
    pending = [(1, 0)]
    while pending:
        parts, part = pending.pop()
        # GROUP BY places keys by the bits of hash(), so hash again to keep them spread.
        split = f" AND hash(hash({col_list})) % {parts} = {part}" if parts > 1 else ""
        try:
            answer = source.json(
                f"""SELECT to_json({{
                        'keys': count(*), 'rows': sum(n),
                        'examples': arg_min({{'n': n, 'key': key}}, (-n, key), {_EXAMPLES})
                    }})::VARCHAR FROM (
                        SELECT count(*) AS n, concat_ws(', ', {col_list}) AS key
                        FROM {relation} WHERE NOT ({empty}){split}
                        GROUP BY {col_list} HAVING count(*) > 1)"""
            )
        except duckdb.OutOfMemoryException:
            if parts >= _MAX_PARTS:
                raise
            pending.extend((parts * _SPLIT, part + parts * i) for i in range(_SPLIT))
            continue
        if answer["keys"]:
            keys += answer["keys"]
            rows += answer["rows"]
            examples += [(-e["n"], e["key"]) for e in answer["examples"]]
            examples = sorted(examples)[:_EXAMPLES]
    return keys, rows, [key for _, key in examples]

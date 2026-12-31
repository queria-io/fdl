"""Source description vocabulary and package-wide identifier resolution."""

from __future__ import annotations

from datetime import date
import json
from pathlib import Path
import re
from typing import Any

import jsonschema
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry, Resource

from fdl.errors import FdlError

_SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas"


def _load_schema(rel: str) -> dict[str, Any]:
    return json.loads((_SCHEMAS_DIR / rel).read_text(encoding="utf-8"))


_DATASET_DOC = _load_schema("v2/dataset.json")
_SCHEMA_DOC = _load_schema("v2/schema.json")
_TABLE_DOC = _load_schema("v2/table.json")
_MANIFEST_DOC = _load_schema("v2/manifest.json")
_LOCK_DOC = _load_schema("v2/lock.json")
_LICENSES: dict[str, Any] = _load_schema("licenses.json")

_RESOURCE_DOC: dict[str, Any] = {
    "$schema": "https://json-schema.org/draft/2020-12/schema",
    "$id": "https://fdl.queria.io/schemas/v2/internal-source-resource.json",
    "type": "object",
    "required": ["name", "schema"],
    "additionalProperties": True,
    "properties": {
        "name": {"type": "string", "minLength": 1},
        "schema": {
            "type": "object",
            "required": ["fields"],
            "additionalProperties": True,
            "properties": {
                "fields": {
                    "type": "array",
                    "items": {
                        "type": "object",
                        "required": ["name", "type"],
                        "additionalProperties": True,
                        "properties": {
                            "name": {"type": "string", "minLength": 1},
                            "type": {"type": "string"},
                        },
                    },
                }
            },
        },
    },
}

_BCP47_GRANDFATHERED = frozenset(
    t.lower()
    for t in (
        # Irregular
        "en-GB-oed",
        "i-ami",
        "i-bnn",
        "i-default",
        "i-enochian",
        "i-hak",
        "i-klingon",
        "i-lux",
        "i-mingo",
        "i-navajo",
        "i-pwn",
        "i-tao",
        "i-tay",
        "i-tsu",
        "sgn-BE-FR",
        "sgn-BE-NL",
        "sgn-CH-DE",
        # Regular
        "art-lojban",
        "cel-gaulish",
        "no-bok",
        "no-nyn",
        "zh-guoyu",
        "zh-hakka",
        "zh-min",
        "zh-min-nan",
        "zh-xiang",
    )
)

_BCP47_PRIVATEUSE_RE = re.compile(r"^[xX](-[A-Za-z0-9]{1,8})+$")
_BCP47_LANGTAG_RE = re.compile(
    r"^(?P<language>[A-Za-z]{2,3}(?:-[A-Za-z]{3}){0,3}|[A-Za-z]{4}|[A-Za-z]{5,8})"
    r"(?:-(?P<script>[A-Za-z]{4}))?"
    r"(?:-(?P<region>[A-Za-z]{2}|[0-9]{3}))?"
    r"(?P<variants>(?:-(?:[A-Za-z0-9]{5,8}|[0-9][A-Za-z0-9]{3}))*)"
    r"(?P<extensions>(?:-[0-9A-WY-Za-wy-z](?:-[A-Za-z0-9]{2,8})+)*)"
    r"(?:-(?P<privateuse>[xX](?:-[A-Za-z0-9]{1,8})+))?$"
)
_EXTENSION_RE = re.compile(r"-([0-9A-WY-Za-wy-z])(?:-[A-Za-z0-9]{2,8})+")

_RFC3339_DATETIME_RE = re.compile(
    r"^(\d{4})-(\d{2})-(\d{2})[Tt ](\d{2}):(\d{2}):(\d{2})(?:\.\d+)?(?:[Zz]|([+-])(\d{2}):(\d{2}))$"
)
_RFC3986_URI_RE = re.compile(
    r"^[A-Za-z][A-Za-z0-9+.-]*:[^\s<>\"{}|\\^`\x00-\x1f\x7f]*$"
)


def is_valid_bcp47(tag: str) -> bool:
    """Validate a BCP 47 language tag per RFC 5646 syntax and uniqueness rules."""
    if not isinstance(tag, str) or not tag or not tag.isascii():
        return False
    if tag.lower() in _BCP47_GRANDFATHERED:
        return True
    if _BCP47_PRIVATEUSE_RE.match(tag):
        return True
    m = _BCP47_LANGTAG_RE.match(tag)
    if not m:
        return False
    variants_str = m.group("variants")
    if variants_str:
        variants = [v.lower() for v in variants_str.lstrip("-").split("-")]
        if len(variants) != len(set(variants)):
            return False
    ext_str = m.group("extensions")
    if ext_str:
        singletons = [em.group(1).lower() for em in _EXTENSION_RE.finditer(ext_str)]
        if len(singletons) != len(set(singletons)):
            return False
    return True


def _is_valid_datetime(value: str) -> bool:
    if not isinstance(value, str):
        return True
    m = _RFC3339_DATETIME_RE.match(value)
    if not m:
        return False
    year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
    hour, minute, second = int(m.group(4)), int(m.group(5)), int(m.group(6))
    try:
        date(year, month, day)
    except ValueError:
        return False
    if not (0 <= hour <= 23 and 0 <= minute <= 59 and 0 <= second <= 60):
        return False
    if m.group(7) is not None:
        tz_h, tz_m = int(m.group(8)), int(m.group(9))
        if not (0 <= tz_h <= 23 and 0 <= tz_m <= 59):
            return False
    return True


def _is_valid_uri(value: str) -> bool:
    if not isinstance(value, str):
        return True
    return bool(_RFC3986_URI_RE.match(value))


def _build_format_checker() -> FormatChecker:
    checker = FormatChecker()
    # Preserve built-in Draft 2020-12 format checkers.
    for name, (func, raises) in Draft202012Validator.FORMAT_CHECKER.checkers.items():
        checker.checkers[name] = (func, raises)

    @checker.checks("bcp47")
    def _check_bcp47(val: object) -> bool:
        if not isinstance(val, str):
            return True
        return is_valid_bcp47(val)

    @checker.checks("date-time")
    def _check_datetime(val: object) -> bool:
        if not isinstance(val, str):
            return True
        return _is_valid_datetime(val)

    @checker.checks("uri")
    def _check_uri(val: object) -> bool:
        if not isinstance(val, str):
            return True
        return _is_valid_uri(val)

    return checker


_FORMAT_CHECKER = _build_format_checker()

_REGISTRY = Registry()
for _bundled in (_DATASET_DOC, _SCHEMA_DOC, _TABLE_DOC, _MANIFEST_DOC, _LOCK_DOC):
    _REGISTRY = _REGISTRY.with_resource(
        _bundled["$id"],
        Resource.from_contents(_bundled),
    )


def _compile(schema_doc: dict[str, Any]) -> Draft202012Validator:
    return Draft202012Validator(
        schema_doc,
        registry=_REGISTRY,
        format_checker=_FORMAT_CHECKER,
    )


_VALIDATORS: dict[str, Draft202012Validator] = {
    "dataset": _compile(_DATASET_DOC),
    "manifest": _compile(_MANIFEST_DOC),
    "lock": _compile(_LOCK_DOC),
    "resource": _compile(_RESOURCE_DOC),
    "schema": _compile(_SCHEMA_DOC),
    "table": _compile(_TABLE_DOC),
}

_TABLE_PROPERTIES: dict[str, Any] = _MANIFEST_DOC["$defs"]["tableResource"]["properties"]

_REQUIRED_RE = re.compile(r"^'([^']+)' is a required property$")


def check_table_keys(table: dict[str, Any]) -> None:
    """Enforce that any `fdl:` property on a table resource is defined in the manifest schema."""
    for key in table:
        if key.startswith("fdl:") and key not in _TABLE_PROPERTIES:
            raise FdlError(f"unsupported FDL table property {key}")


def _items(value: Any, key: str) -> list[Any]:
    if isinstance(value, dict):
        lst = value.get(key)
        if isinstance(lst, list):
            return lst
    return []


def _instance_path(err: jsonschema.ValidationError) -> str:
    if not err.absolute_path:
        return ""
    return "/" + "/".join(str(p) for p in err.absolute_path)


def validate(
    kind: str,
    value: Any,
    errors: list[str],
    warnings: list[str],
) -> None:
    """Validate a description record against its JSON schema and semantic rules."""
    if kind not in _VALIDATORS:
        raise ValueError(f"unknown description kind: {kind!r}")
    validator = _VALIDATORS[kind]

    for err in validator.iter_errors(value):
        path = _instance_path(err)
        if err.validator == "additionalProperties" and isinstance(err.instance, dict):
            unexpected = sorted(
                jsonschema._utils.find_additional_properties(err.instance, err.schema)
            )
            if unexpected:
                for key in unexpected:
                    errors.append(f"{path}/{key}: unknown property")
            else:
                errors.append(f"{path}: {err.message}")
        elif err.validator == "required":
            m = _REQUIRED_RE.match(err.message)
            prop = m.group(1) if m else ""
            errors.append(f"{path}/{prop}: required property missing")
        else:
            errors.append(f"{path}: {err.message}")

    if kind in ("manifest", "resource", "lock"):
        return

    contributors: dict[str, int] = {}
    for i, person in enumerate(_items(value, "contributors")):
        if isinstance(person, dict) and isinstance(person.get("id"), str):
            cid = person["id"]
            if cid in contributors:
                previous = contributors[cid]
                errors.append(
                    f"/contributors/{i}/id: duplicate contributor {cid} (also /contributors/{previous}/id)"
                )
            else:
                contributors[cid] = i

    names: dict[str, int] = {}
    for i, entity in enumerate(_items(value, "entities")):
        if not isinstance(entity, dict):
            continue
        former = _items(entity, "former_names")
        for ename in (*former, entity.get("name")):
            if isinstance(ename, str):
                if ename in names:
                    previous = names[ename]
                    errors.append(
                        f"/entities/{i}: duplicate entity {ename} (also /entities/{previous})"
                    )
                else:
                    names[ename] = i
        pattern = entity.get("pattern")
        if isinstance(pattern, str):
            try:
                re.compile(pattern)
            except re.error:
                errors.append(
                    f"/entities/{i}/pattern: not a regular expression: {pattern}"
                )

    for i, metric in enumerate(_items(value, "metrics")):
        if isinstance(metric, dict) and "agg" not in metric:
            mname = json.dumps(metric.get("name"), ensure_ascii=False)
            warnings.append(f"/metrics/{i}: metric {mname} has no agg")


def roles(table: Any) -> list[str]:
    """Give each column one `role`, from the properties that only one role has."""
    errors: list[str] = []
    if not isinstance(table, dict):
        return errors
    columns = table.get("columns")
    if not isinstance(columns, list):
        return errors
    for i, column in enumerate(columns):
        if not isinstance(column, dict):
            continue
        dimension = column.pop("dimension", None)
        given = column.get("role") if isinstance(column.get("role"), str) else None
        implied: list[tuple[str, str]] = [
            (key, role_name)
            for key, role_name in (
                ("entity", "entity"),
                ("form", "entity"),
                ("granularity", "time"),
                ("unit", "measure"),
                ("aggregate", "measure"),
            )
            if key in column
        ]
        if dimension == "time":
            implied.append(("dimension", "time"))
        elif dimension == "categorical" and "entity" not in column:
            # Both used to be given for an identifier with few values.
            implied.append(("dimension", "category"))

        role = given if given is not None else (implied[0][1] if implied else None)
        if role is None:
            continue
        for key, other in implied:
            if other != role:
                errors.append(
                    f"/columns/{i}/{key}: for the role {other}, but the role of the column is {role}"
                )
        if role == "entity" and "entity" not in column:
            errors.append(f"/columns/{i}/entity: required for the role entity")
        column["role"] = role
    return errors


def entities(value: Any) -> dict[str, int]:
    """The identifiers of the columns, each with the number of columns that have it."""
    out: dict[str, int] = {}
    for col in _items(value, "columns"):
        if isinstance(col, dict) and isinstance(col.get("entity"), str):
            name = col["entity"]
            out[name] = out.get(name, 0) + 1
    return dict(sorted(out.items()))


def describes(entity: Any) -> bool:
    """Whether an entity says what the identifier is, rather than only which table lists it."""
    if not isinstance(entity, dict):
        return True
    if entity.get("register") is None:
        return True
    return any(k not in ("name", "register") for k in entity)


def _present(value: Any) -> bool:
    if value is None:
        return False
    if value == "":
        return False
    if isinstance(value, list) and len(value) == 0:
        return False
    return True


def _normalize_fields(value: Any, language: str) -> None:
    if not isinstance(value, dict):
        return
    # Canonicalize legacy `topics` alias into `keywords`.
    if "keywords" not in value and "topics" in value:
        value["keywords"] = value.pop("topics")
    for key in ("title", "description", "keywords", "synonyms", "unit"):
        if key not in value:
            continue
        field = value[key]
        if isinstance(field, dict):
            cleaned = {k: v for k, v in field.items() if _present(v)}
            if cleaned:
                value[key] = cleaned
            else:
                del value[key]
        elif _present(field):
            value[key] = {language: field}
        else:
            del value[key]


def normalize(kind: str, value: Any, language: str) -> None:
    """Normalize multilingual fields and legacy aliases in place."""
    _normalize_fields(value, language)
    if kind == "table" and isinstance(value, dict) and isinstance(value.get("columns"), list):
        for column in value["columns"]:
            _normalize_fields(column, language)
    if kind == "dataset" and isinstance(value, dict) and isinstance(value.get("entities"), list):
        for entity in value["entities"]:
            _normalize_fields(entity, language)


def _subset(entry: Any, other: Any) -> bool:
    """An id-only record or a partial definition may refer to a more complete one."""
    if not isinstance(entry, dict) or not isinstance(other, dict):
        return False
    return all(other.get(k) == v and k in other for k, v in entry.items())


def resolve_key(
    key: str,
    records: list[tuple[str, dict[str, Any]]],
    errors: list[str],
    warnings: list[str],
) -> None:
    """Resolve license or source IDs across dataset and table records."""
    definitions: dict[str, tuple[dict[str, Any], str]] = {}
    for origin, record in records:
        for i, entry in enumerate(_items(record, key)):
            if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
                continue
            eid = entry["id"]
            here = f"{origin}/{key}/{i}"
            if eid in definitions:
                other, there = definitions[eid]
                if not _subset(other, entry):
                    if not _subset(entry, other):
                        errors.append(
                            f"{here}: conflicting definitions of {eid} (also {there})"
                        )
                    continue
            definitions[eid] = (dict(entry), here)

    for origin, record in records:
        lst = record.get(key)
        if not isinstance(lst, list):
            continue
        for i, entry in enumerate(lst):
            if isinstance(entry, str):
                eid = entry
            elif isinstance(entry, dict) and isinstance(entry.get("id"), str):
                eid = entry["id"]
            else:
                continue
            if eid in definitions:
                resolved = dict(definitions[eid][0])
            else:
                if key == "sources":
                    errors.append(f"{origin}/{key}/{i}: undefined source {eid}")
                resolved = {"id": eid}
            if key == "licenses" and eid in _LICENSES:
                canonical = dict(_LICENSES[eid])
                canonical["id"] = eid
                if not _subset(resolved, canonical):
                    warnings.append(
                        f"{origin}/{key}/{i}: using standard terms for known license {eid}"
                    )
                resolved = canonical
            lst[i] = resolved

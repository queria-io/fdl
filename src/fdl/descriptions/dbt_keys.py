"""Only explicit declarations enter the manifest. Test-derived keys and
constraints with import disabled are suggestions shown by `fdl check`.
"""

from __future__ import annotations

from collections.abc import Callable
import copy
import json
from typing import Any

from fdl.descriptions.constraints import signature
from fdl.manifest import primary_key, qualified

UNIQUE = "unique_keys"
FOREIGN = "foreign_keys"


class _Skip(Exception):
    """Internal error signaling a skipped constraint or test with a reason string."""

    def __init__(self, reason: str) -> None:
        self.reason = reason
        super().__init__(reason)


def _array(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _json_compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


def model_name(node: dict[str, Any]) -> str:
    """Return `<schema>.<alias_or_name>` for a dbt model node."""
    schema = node.get("schema") if isinstance(node.get("schema"), str) else ""
    alias = node.get("alias")
    if isinstance(alias, str) and alias:
        tbl = alias
    elif isinstance(node.get("name"), str):
        tbl = node["name"]
    else:
        tbl = ""
    return f"{schema}.{tbl}"


def enabled_model(node: Any) -> bool:
    """Whether a dbt node is an enabled view, table, or incremental model."""
    if not isinstance(node, dict):
        return False
    config = node.get("config")
    if not isinstance(config, dict):
        return False
    return (
        node.get("resource_type") == "model"
        and config.get("enabled") is not False
        and config.get("materialized") in ("view", "table", "incremental")
    )


def _property(key: Any) -> str:
    return UNIQUE if isinstance(key, list) else FOREIGN


def _literal(s: str) -> str | None:
    """Resolve a literal ref without evaluating Jinja."""
    s = s.strip()
    if not s:
        return None
    quote = s[0]
    if quote not in ("'", '"'):
        return None
    if not (s.startswith(quote) and s.endswith(quote) and len(s) >= 2):
        return None
    text = s[1:-1]
    if text and not any(ch in text for ch in ("'", '"', "\\")):
        return text
    return None


def _matches_ref(args: str, model: dict[str, Any]) -> bool:
    parts = [p.strip() for p in args.split(",")]
    if parts and "=" in parts[-1]:
        arg, version = parts[-1].split("=", 1)
        arg_version = version.strip()
        parsed_ver = _literal(arg_version)
        ver_str = parsed_ver if parsed_ver is not None else arg_version
        if arg.strip() not in ("version", "v"):
            return False
        mver = model.get("version")
        if isinstance(mver, str):
            if parsed_ver != mver:
                return False
        elif isinstance(mver, (int, float)) and not isinstance(mver, bool):
            if str(mver) != ver_str:
                return False
        else:
            return False
        parts.pop()
    if not parts:
        return False
    mname = _literal(parts.pop())
    if mname is None or model.get("name") != mname:
        return False
    if len(parts) == 0:
        return True
    if len(parts) == 1:
        pkg = _literal(parts[0])
        return pkg is not None and model.get("package_name") == pkg
    return False


def _columns(resource: dict[str, Any], fields: Any) -> list[str]:
    names: list[str] = []
    schema = resource.get("schema") if isinstance(resource, dict) else None
    schema_fields = _array(schema.get("fields") if isinstance(schema, dict) else None)
    field_names = [f["name"] for f in schema_fields if isinstance(f, dict) and isinstance(f.get("name"), str)]
    for field in _array(fields):
        if not isinstance(field, str):
            raise _Skip("expected a column name")
        actual = next((n for n in field_names if n.lower() == field.lower()), None)
        if actual is None:
            raise _Skip("expression or unknown column")
        if actual in names:
            raise _Skip("duplicate column")
        names.append(actual)
    if not names:
        raise _Skip("missing columns")
    return names


def _unique(resource: dict[str, Any], fields: Any) -> bool:
    sig = signature(fields, "")
    pk = primary_key(resource)
    schema = resource.get("schema") if isinstance(resource, dict) else None
    uks = _array(schema.get("uniqueKeys") if isinstance(schema, dict) else None)
    return any(isinstance(k, list) and signature(k, "") == sig for k in (pk, *uks))


class Catalog:
    """Lookup index of dbt nodes and dataset resources for resolving keys."""

    def __init__(self, nodes: dict[str, Any], dataset: Any) -> None:
        self.nodes = nodes
        self.tables: dict[str, dict[str, Any]] = {}
        resources = _array(dataset.get("resources") if isinstance(dataset, dict) else None)
        for r in resources:
            if isinstance(r, dict) and isinstance(r.get("name"), str):
                self.tables[qualified(r["name"]).lower()] = r

    def _table(self, model: dict[str, Any]) -> dict[str, Any]:
        config = model.get("config") if isinstance(model, dict) else None
        if not enabled_model(model) or (isinstance(config, dict) and config.get("materialized") == "view"):
            raise _Skip("not an enabled physical model")
        tbl = self.tables.get(model_name(model).lower())
        if tbl is None:
            raise _Skip("model is not in the dataset")
        return tbl

    def _target(self, node: dict[str, Any], to: Any) -> dict[str, Any]:
        if not isinstance(to, str) or not to:
            raise _Skip("missing foreign key target")
        args: str | None = None
        if to.startswith("ref(") and to.endswith(")"):
            args = to[len("ref(") : -1]
        depends_on = node.get("depends_on") if isinstance(node, dict) else None
        dep_nodes = _array(depends_on.get("nodes") if isinstance(depends_on, dict) else None)
        matches: list[dict[str, Any]] = []
        for dep_id in dep_nodes:
            if not isinstance(dep_id, str):
                continue
            m = self.nodes.get(dep_id)
            if not isinstance(m, dict) or m.get("resource_type") != "model":
                continue
            if args is not None:
                if _matches_ref(args, m):
                    matches.append(m)
            else:
                if m.get("relation_name") == to:
                    matches.append(m)
        if not matches:
            raise _Skip("unresolved target (expected a model dependency)")
        if len(matches) > 1:
            raise _Skip("ambiguous target")
        model = matches[0]
        attached_id = node.get("attached_node")
        source = (
            self.nodes.get(attached_id)
            if isinstance(attached_id, str) and isinstance(self.nodes.get(attached_id), dict)
            else node
        )
        src_db = source.get("database") if isinstance(source, dict) else None
        tgt_db = model.get("database")
        if isinstance(src_db, str) and isinstance(tgt_db, str) and src_db != tgt_db:
            raise _Skip("target is in another database")
        return self._table(model)

    def _key(
        self,
        node: dict[str, Any],
        model: dict[str, Any],
        constraint: dict[str, Any],
        column: Any | None,
    ) -> Any:
        source = self._table(model)
        expr = constraint.get("expression")
        if expr is not None and expr != "":
            raise _Skip("constraint expression")
        if column is not None:
            fields = _columns(source, [column])
        else:
            fields = _columns(source, constraint.get("columns"))
        if constraint.get("type") == "unique":
            return fields
        target = self._target(node, constraint.get("to"))
        to_fields = _columns(target, constraint.get("to_columns"))
        if len(fields) != len(to_fields):
            raise _Skip("foreign key column count mismatch")
        reference: dict[str, Any] = {"fields": to_fields}
        if target.get("name") != source.get("name"):
            reference["resource"] = copy.deepcopy(target.get("name"))
        return {"fields": fields, "reference": reference}

    def _native(
        self,
        node: dict[str, Any],
        at: str,
        visit: Callable[[str, Any | None, str | None], None],
    ) -> None:
        def _collect(item: Any, path: str, column: Any | None) -> None:
            if not isinstance(item, dict):
                return
            for i, c in enumerate(_array(item.get("constraints"))):
                if isinstance(c, dict) and c.get("type") in ("unique", "foreign_key"):
                    try:
                        res = self._key(node, node, c, column)
                        visit(f"{path}.constraints[{i}]", res, None)
                    except _Skip as skip:
                        visit(f"{path}.constraints[{i}]", None, skip.reason)

        _collect(node, at, None)
        cols = node.get("columns")
        if isinstance(cols, dict):
            for col_id, field in cols.items():
                col_name = field.get("name") if isinstance(field, dict) else None
                _collect(field, f"{at}.columns.{col_id}", col_name)

    def import_keys(
        self,
        node: dict[str, Any],
        at: str,
        table: dict[str, Any],
        enabled: bool,
        errors: list[str],
        warnings: list[str],
    ) -> None:
        """Record explicit meta keys and optionally import native dbt constraints."""
        source = model_name(node)
        locations: dict[str, str] = {}

        def _record(key: Any, path: str) -> bool:
            kid = signature(key, source).lower()
            if kid in locations:
                first = locations[kid]
                errors.append(f"key described more than once: {first}, {path}")
                return False
            locations[kid] = path
            return True

        config_meta = (
            node.get("config", {}).get("meta")
            if isinstance(node.get("config"), dict)
            else None
        )
        for prop in (UNIQUE, FOREIGN):
            meta = (
                "config.meta"
                if isinstance(config_meta, dict) and prop in config_meta
                else "meta"
            )
            for i, key in enumerate(_array(table.get(prop))):
                _record(key, f"{at}.{meta}.{prop}[{i}]")

        if enabled:
            def _visit(path: str, key: Any | None, reason: str | None) -> None:
                if reason is not None:
                    warnings.append(f"{path}: skipped constraint: {reason}")
                elif key is not None and _record(key, path):
                    prop = _property(key)
                    if prop not in table:
                        table[prop] = []
                    # Malformed metadata is reported by the table schema validator.
                    if isinstance(table[prop], list):
                        table[prop].append(key)

            self._native(node, at, _visit)

    def _test(self, test: dict[str, Any]) -> tuple[str, Any]:
        meta = test.get("test_metadata") if isinstance(test.get("test_metadata"), dict) else {}
        config = test.get("config") if isinstance(test.get("config"), dict) else {}
        if config.get("enabled") is False:
            raise _Skip("disabled test")
        ns = meta.get("namespace")
        if ns is not None and ns != "dbt":
            raise _Skip("custom test namespace")
        if config.get("where") is not None or config.get("limit") is not None:
            raise _Skip("filtered test (where or limit)")
        for field, default in (
            ("severity", "ERROR"),
            ("fail_calc", "count(*)"),
            ("error_if", "!= 0"),
            ("warn_if", "!= 0"),
        ):
            val = config.get(field)
            if val is not None and not (isinstance(val, str) and val.lower() == default.lower()):
                raise _Skip("nonstandard test severity or failure condition")
        attached = test.get("attached_node")
        depends_on = test.get("depends_on") if isinstance(test.get("depends_on"), dict) else {}
        dep_nodes = _array(depends_on.get("nodes"))
        if not isinstance(attached, str) or attached not in self.nodes or attached not in dep_nodes:
            raise _Skip("missing attached model dependency")
        model = self.nodes[attached]
        if not isinstance(model, dict):
            raise _Skip("missing attached model dependency")
        args = meta.get("kwargs") if isinstance(meta.get("kwargs"), dict) else {}
        column = test.get("column_name")
        if not isinstance(column, str) or column != args.get("column_name"):
            raise _Skip("expression or missing test column")
        if meta.get("name") == "unique":
            c: dict[str, Any] = {"type": "unique"}
        else:
            c = {
                "type": "foreign_key",
                "to": args.get("to"),
                "to_columns": [args.get("field")],
            }
        return model_name(model), self._key(test, model, c, column)

    def _suggestion(self, table: str, key: Any) -> str | None:
        resource = self.tables.get(table.lower())
        if resource is None:
            return None
        note = ""
        if isinstance(key, list):
            if _unique(resource, key):
                return None
        else:
            kid = signature(key, table)
            schema = resource.get("schema") if isinstance(resource.get("schema"), dict) else {}
            if any(signature(k, table) == kid for k in _array(schema.get("foreignKeys"))):
                return None
            reference = key["reference"]
            ref_res = reference.get("resource")
            target = qualified(ref_res if isinstance(ref_res, str) else table)
            target_res = self.tables.get(target.lower())
            if target_res is None:
                return None
            if not _unique(target_res, reference.get("fields")):
                note = "\ttarget needs a primary or unique key"
        rname = resource.get("name")
        if not isinstance(rname, str):
            return None
        declaration = {
            "table": qualified(rname),
            _property(key): [key],
        }
        return f"{_json_compact(declaration)}{note}"


def candidates(
    manifest: Any,
    import_constraints: bool,
    dataset: Any,
) -> list[str]:
    """Return sorted candidate/skipped lines for dbt constraints and tests."""
    nodes = manifest.get("nodes") if isinstance(manifest, dict) else None
    if not isinstance(nodes, dict):
        return []
    catalog = Catalog(nodes, dataset)
    lines: list[str] = []

    def _render(path: str, pair: tuple[str, Any] | None, reason: str | None) -> None:
        if reason is not None:
            lines.append(f"skipped\t{path}\t{reason}")
        elif pair is not None:
            table, key = pair
            suggestion = catalog._suggestion(table, key)
            if suggestion is not None:
                lines.append(f"candidate\t{path}\t{suggestion}")

    for uid, node in nodes.items():
        if not isinstance(node, dict):
            continue
        if not import_constraints and enabled_model(node):
            mname = model_name(node)

            def _visit(path: str, key: Any | None, reason: str | None, _mname: str = mname) -> None:
                _render(path, (_mname, key) if key is not None else None, reason)

            catalog._native(node, f"nodes.{uid}", _visit)
        elif node.get("resource_type") == "test":
            tm = node.get("test_metadata")
            if isinstance(tm, dict) and tm.get("name") in ("unique", "relationships"):
                try:
                    pair = catalog._test(node)
                    _render(f"nodes.{uid}", pair, None)
                except _Skip as skip:
                    _render(f"nodes.{uid}", None, skip.reason)

    lines.sort()
    return lines

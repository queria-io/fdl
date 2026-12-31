"""Translate enabled dbt models into table descriptions.

The regular description checks handle vocabulary and matching against the
tables in this commit.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

import yaml

from fdl.descriptions.dbt_keys import Catalog, candidates
from fdl.errors import FdlError

__all__ = ["extract", "check_ignore", "candidates"]

TABLE_META: tuple[str, ...] = (
    "title",
    "keywords",
    "topics",
    "synonyms",
    "hidden",
    "primary_key",
    "unique_keys",
    "foreign_keys",
    "relations",
    "licenses",
    "sources",
    "temporal_coverage",
    "spatial_coverage",
    "documents",
    "annotations",
)

COLUMN_META: tuple[str, ...] = (
    "title",
    "keywords",
    "topics",
    "synonyms",
    "asset",
    "role",
    "form",
    "unit",
    "aggregate",
    "annotations",
)

_UNSUPPORTED_META: tuple[str, ...] = (
    "title_reading",
    "issued",
    "distributions",
    "sql",
    "depends_on",
)


def _properties(
    node: dict[str, Any],
    keys: tuple[str, ...],
    at: str,
    errors: list[str],
) -> dict[str, Any]:
    """Extract FDL-recognized properties, leaving unrelated dbt metadata untouched."""
    out: dict[str, Any] = {}
    description = node.get("description")
    if description is not None and description != "":
        if isinstance(description, str):
            out["description"] = description
        else:
            errors.append(f"{at}.description: expected a string")

    cfg = node.get("config")
    cfg_meta = cfg.get("meta") if isinstance(cfg, dict) else None
    if isinstance(cfg_meta, dict) and len(cfg_meta) > 0:
        field_name = "config.meta"
        meta = cfg_meta
    else:
        field_name = "meta"
        raw_meta = node.get("meta")
        meta = raw_meta if isinstance(raw_meta, dict) else {}

    for key in keys:
        if key in meta:
            out[key] = copy.deepcopy(meta[key])

    for key in _UNSUPPORTED_META:
        if key in meta:
            errors.append(f"{at}.{field_name}.{key}: unsupported property")
    return out


def _metrics(manifest: dict[str, Any]) -> dict[str, list[dict[str, Any]]]:
    models: dict[str, list[Any]] = {}
    sem_models = manifest.get("semantic_models")
    if isinstance(sem_models, dict):
        for model in sem_models.values():
            if not isinstance(model, dict):
                continue
            m_name = model.get("name")
            dep = model.get("depends_on")
            nodes = dep.get("nodes") if isinstance(dep, dict) else None
            if isinstance(m_name, str) and isinstance(nodes, list):
                models[m_name] = nodes

    result: dict[str, list[dict[str, Any]]] = {}
    raw_metrics = manifest.get("metrics")
    if isinstance(raw_metrics, dict):
        for metric in raw_metrics.values():
            if not isinstance(metric, dict) or metric.get("type") != "simple":
                continue
            params = metric.get("type_params")
            if not isinstance(params, dict):
                continue
            aggregation = params.get("metric_aggregation_params")
            if not isinstance(aggregation, dict):
                continue
            sem_name = aggregation.get("semantic_model")
            if not isinstance(sem_name, str) or sem_name not in models:
                continue
            entry: dict[str, Any] = {"name": metric.get("name")}
            for key, value in (
                ("agg", aggregation.get("agg")),
                ("expr", params.get("expr")),
                ("description", metric.get("description")),
            ):
                if value is not None and value != "":
                    entry[key] = copy.deepcopy(value)
            for uid in models[sem_name]:
                if isinstance(uid, str):
                    result.setdefault(uid, []).append(copy.deepcopy(entry))
    return result


def _keys(
    node: dict[str, Any],
    at: str,
    column: Any | None,
) -> list[tuple[str, Any]]:
    """Collect both model and column primary_key constraints, keeping locations for conflicts."""
    found: list[tuple[str, Any]] = []
    constraints = node.get("constraints")
    if isinstance(constraints, list):
        for i, constraint in enumerate(constraints):
            if isinstance(constraint, dict) and constraint.get("type") == "primary_key":
                names = [copy.deepcopy(column)] if column is not None else copy.deepcopy(constraint.get("columns"))
                found.append((f"{at}.constraints[{i}]", names))
    return found


def name(node: dict[str, Any]) -> str:
    """Return `<schema>.<alias_or_name>` for a dbt model node."""
    schema = node.get("schema") if isinstance(node.get("schema"), str) else ""
    alias = node.get("alias")
    if not isinstance(alias, str) or not alias:
        raw_name = node.get("name")
        alias = raw_name if isinstance(raw_name, str) else ""
    return f"{schema}.{alias}"


def enabled_model(node: Any) -> bool:
    """Whether a dbt node is an enabled view, table, or incremental model."""
    if not isinstance(node, dict):
        return False
    cfg = node.get("config")
    if not isinstance(cfg, dict):
        return False
    return (
        node.get("resource_type") == "model"
        and cfg.get("enabled") is not False
        and cfg.get("materialized") in ("view", "table", "incremental")
    )


def model(node: dict[str, Any], at: str, errors: list[str]) -> dict[str, Any]:
    """Translate a single dbt model node into an FDL table description."""
    table = _properties(node, TABLE_META, at, errors)
    table["table"] = name(node)
    cfg = node.get("config") if isinstance(node.get("config"), dict) else {}
    table["materialized"] = copy.deepcopy(cfg.get("materialized"))
    orig_path = node.get("original_file_path")
    if isinstance(orig_path, str) and orig_path:
        table["source_path"] = orig_path

    primary = _keys(node, at, None)
    if "primary_key" in table:
        cfg_meta = cfg.get("meta") if isinstance(cfg.get("meta"), dict) else {}
        field_name = "config.meta" if "primary_key" in cfg_meta else "meta"
        primary.append((f"{at}.{field_name}.primary_key", copy.deepcopy(table["primary_key"])))

    columns: list[dict[str, Any]] = []
    raw_columns = node.get("columns")
    if isinstance(raw_columns, dict):
        for key, field in raw_columns.items():
            if not isinstance(field, dict):
                continue
            location = f"{at}.columns.{key}"
            col = _properties(field, COLUMN_META, location, errors)
            col["name"] = copy.deepcopy(field.get("name"))
            primary.extend(_keys(field, location, col["name"]))
            dim = field.get("dimension")
            if isinstance(dim, dict):
                dim = dim.get("type")
            ent = field.get("entity")
            ent_name = ent.get("name") if isinstance(ent, dict) else None
            gran = field.get("granularity")
            for prop_name, value in (
                ("dimension", dim),
                ("entity", ent_name),
                ("granularity", gran),
            ):
                if value is not None and value != "":
                    col[prop_name] = copy.deepcopy(value)
            columns.append(col)
    elif raw_columns is not None:
        errors.append(f"{at}.columns: expected an object")

    if columns:
        table["columns"] = columns

    if len(primary) > 1:
        locations = [p for p, _ in primary]
        errors.append(f"primary_key described more than once: {', '.join(locations)}")
    if primary:
        table["primary_key"] = primary[0][1]
    return table


def extract(
    manifest: Any,
    errors: list[str],
    warnings: list[str],
    import_constraints: bool,
    dataset: Any,
) -> list[tuple[str, dict[str, Any]]]:
    """Extract table descriptions from all enabled models in a dbt manifest."""
    nodes = manifest.get("nodes") if isinstance(manifest, dict) else None
    if not isinstance(nodes, dict):
        errors.append("nodes: expected an object of dbt nodes")
        return []
    metric_map = _metrics(manifest)
    found: list[tuple[str, dict[str, Any]]] = []
    catalog = Catalog(nodes, dataset)
    for uid, node in nodes.items():
        if not enabled_model(node):
            continue
        at = f"nodes.{uid}"
        table = model(node, at, errors)
        catalog.import_keys(node, at, table, import_constraints, errors, warnings)
        if uid in metric_map:
            table["metrics"] = metric_map.pop(uid)
        found.append((at, table))
    found.sort(key=lambda item: item[0])
    return found


def check_ignore(root: Path, files: list[Path]) -> None:
    """Ensure `.dbtignore` excludes `*.fdl.yml` when description files live under model paths."""
    project = root / "dbt_project.yml"
    if not project.is_file():
        return
    try:
        config = yaml.safe_load(project.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise FdlError(str(exc)) from exc
    dirs: list[Path] = []
    if isinstance(config, dict) and isinstance(config.get("model-paths"), list):
        for entry in config["model-paths"]:
            if isinstance(entry, str):
                dirs.append(root / entry)
    if not dirs:
        dirs.append(root / "models")

    def _real(path: Path) -> Path:
        try:
            return path.resolve(strict=True)
        except OSError:
            return path

    def _inside(file_path: Path) -> bool:
        target = _real(file_path)
        for d in dirs:
            try:
                file_path.relative_to(d)
                return True
            except ValueError:
                pass
            try:
                target.relative_to(_real(d))
                return True
            except ValueError:
                pass
        return False

    if any(p.suffix == ".yml" and _inside(root / p) for p in files):
        dbtignore = root / ".dbtignore"
        ignored_text = dbtignore.read_text(encoding="utf-8") if dbtignore.is_file() else ""
        if not any(
            line.strip().lstrip("/") in ("*.fdl.yml", "**/*.fdl.yml")
            for line in ignored_text.splitlines()
        ):
            raise FdlError(
                "add *.fdl.yml to .dbtignore for descriptions under model paths"
            )

"""Collect and validate the same inputs for check and commit."""

from __future__ import annotations

import copy
from dataclasses import dataclass, field
import json
from pathlib import Path
import re
import subprocess
import sys
from typing import Any

import yaml

from fdl.descriptions import constraints, dbt, rules
from fdl.descriptions.constraints import drop_unfit_keys, validate_keys
from fdl.descriptions.documents import Document, Documents
from fdl.descriptions.rules import describes
from fdl.disk import slashed
from fdl.errors import FdlError
from fdl.manifest import (
    ASSET_FIELD,
    DEFINITIONS,
    DEPENDENCIES,
    ENTITIES,
    ENTITY,
    HIDDEN,
    KEYWORDS,
    RELATIONS,
    ROLE,
    SCHEMAS,
    SOURCE_PATH,
    TRANSLATIONS,
    Tables,
    is_table,
    paths as manifest_paths,
    qualified,
)
from fdl.project import LOCKFILE, SOURCE, Project, identifier

__all__ = [
    "Checked",
    "Document",
    "check_lockfile",
    "check_manifest",
    "describes",
    "drop_unfit_keys",
    "load",
    "load_meta_only",
    "read",
    "validate_keys",
]

Records = dict[str, dict[str, Any]]


class _StrictYamlLoader(yaml.SafeLoader):
    """YAML 1.2-compatible loader that rejects duplicate mapping keys and keeps dates as strings."""


# Remove implicit timestamp resolver so ISO dates stay strings (matching serde_yaml).
_StrictYamlLoader.yaml_implicit_resolvers = {
    key: [
        (tag, regexp)
        for tag, regexp in resolvers
        if tag != "tag:yaml.org,2002:timestamp"
    ]
    for key, resolvers in yaml.SafeLoader.yaml_implicit_resolvers.items()
}
# Replace YAML 1.1 bool resolver with YAML 1.2 booleans only (true/false, not yes/no/on/off).
for _ch in list(_StrictYamlLoader.yaml_implicit_resolvers):
    _StrictYamlLoader.yaml_implicit_resolvers[_ch] = [
        (tag, regexp)
        for tag, regexp in _StrictYamlLoader.yaml_implicit_resolvers[_ch]
        if tag != "tag:yaml.org,2002:bool"
    ]
_YAML12_BOOL_RE = re.compile(r"^(?:true|True|TRUE|false|False|FALSE)$")
for _ch in ("t", "T", "f", "F"):
    _StrictYamlLoader.yaml_implicit_resolvers.setdefault(_ch, []).append(
        ("tag:yaml.org,2002:bool", _YAML12_BOOL_RE)
    )


def _construct_mapping_no_duplicates(
    loader: _StrictYamlLoader,
    node: yaml.MappingNode,
    deep: bool = False,
) -> dict[Any, Any]:
    mapping: dict[Any, Any] = {}
    for key_node, value_node in node.value:
        key = loader.construct_object(key_node, deep=deep)
        if not isinstance(key, str):
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"expected a string key, found {key!r}",
                key_node.start_mark,
            )
        if key in mapping:
            raise yaml.constructor.ConstructorError(
                "while constructing a mapping",
                node.start_mark,
                f"duplicate key {key!r}",
                key_node.start_mark,
            )
        mapping[key] = loader.construct_object(value_node, deep=deep)
    return mapping


_StrictYamlLoader.add_constructor(
    yaml.resolver.BaseResolver.DEFAULT_MAPPING_TAG,
    _construct_mapping_no_duplicates,
)


def _array(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _json_compact(value: Any) -> str:
    return json.dumps(value, separators=(",", ":"), ensure_ascii=False)


@dataclass
class _Report:
    errors: list[str] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)

    def validate(self, kind: str, record: Any, origin: str) -> None:
        errors: list[str] = []
        warnings: list[str] = []
        rules.validate(kind, record, errors, warnings)
        self.errors.extend(f"{origin}{s}" for s in errors)
        self.warnings.extend(f"{origin}{s}" for s in warnings)

    def finish(self) -> None:
        for w in self.warnings:
            print(f"warning: {w}", file=sys.stderr)
        if self.errors:
            raise FdlError("\n".join(self.errors))


@dataclass
class Checked:
    """Validated dataset descriptions, schemas, tables, and documents."""

    suggestions: list[str]
    dataset: dict[str, Any]
    schemas: Records
    table_descriptions: Records
    tables: Tables
    guides: set[str]
    documents: list[Document]
    # Data files that the source names and that are not here, as in a checkout from Git.
    missing: list[str]
    hide_undescribed: bool = False

    def preview(self) -> None:
        print("table\ttitle\tcolumns\tdescribed\tguide")
        language = self.dataset.get("language")
        if not isinstance(language, str):
            language = "und"
        for resource in _array(self.dataset.get("resources")):
            name = qualified(resource["name"])
            table = self.table_descriptions[name]
            title_val = table.get("title")
            title = "-"
            if isinstance(title_val, dict):
                chosen = title_val.get(language)
                if not isinstance(chosen, str):
                    chosen = next(iter(title_val.values()), None)
                if isinstance(chosen, str):
                    title = chosen
            n = len(_array(resource.get("schema", {}).get("fields")))
            described = sum(
                1
                for c in _array(table.get("columns"))
                if isinstance(c, dict) and "description" in c
            )
            guide = "yes" if name in self.guides else "no"
            print(f"{name}\t{title}\t{n}\t{described}\t{guide}")
        for line in self.suggestions:
            print(line)

    def _visible(self) -> set[str]:
        """Qualified names of the tables that listings show."""
        out: set[str] = set()
        for name, table in self.table_descriptions.items():
            schema_name = name.split(".", 1)[0] if "." in name else None
            schema = self.schemas.get(schema_name) if schema_name is not None else None
            if not _hidden(self.hide_undescribed, schema, table, name in self.guides):
                out.add(name)
        return out

    def _unlicensed(self) -> str | None:
        """Without a license, nobody but the author may be allowed to reuse a table."""
        if _array(self.dataset.get("licenses")):
            return None
        visible = sorted(self._visible())
        tables = [
            name
            for name in visible
            if not _array(self.table_descriptions[name].get("licenses"))
        ]
        if not tables:
            return None
        if len(tables) == len(visible):
            return f"{SOURCE}/licenses: the dataset has no license"
        return f"{SOURCE}/licenses: no license for {', '.join(tables)}"

    def manifest(self) -> dict[str, Any]:
        visible = self._visible()
        dataset = copy.deepcopy(self.dataset)
        tables = self.table_descriptions
        schemas_map = self.schemas

        # Collect all real BCP 47 tags used anywhere in descriptions or guide translations.
        explicit_lang = (
            dataset["language"] if isinstance(dataset.get("language"), str) else None
        )
        all_tags: set[str] = set()
        has_und = False

        def _scan_obj(v: Any) -> None:
            nonlocal has_und
            if not isinstance(v, dict):
                return
            for key in ("title", "description", "keywords", "synonyms", "unit"):
                m = v.get(key)
                if isinstance(m, dict):
                    for lang in m:
                        if lang == "und":
                            has_und = True
                        else:
                            all_tags.add(lang)

        _scan_obj(dataset)
        for entity in _array(dataset.get("entities")):
            _scan_obj(entity)
        for s in schemas_map.values():
            _scan_obj(s)
        for t in tables.values():
            _scan_obj(t)
            for col in _array(t.get("columns")):
                _scan_obj(col)
        for doc in self.documents:
            if doc.translation is not None:
                all_tags.add(doc.translation[1])

        sorted_tags = sorted(all_tags)
        if explicit_lang is not None:
            languages: list[str] | None = [explicit_lang] + [
                tag for tag in sorted_tags if tag != explicit_lang
            ]
            default_lang = explicit_lang
        elif not sorted_tags:
            default_lang = "und"
            languages = None
        elif has_und:
            default_lang = "und"
            languages = ["und", *sorted_tags]
        else:
            default_lang = sorted_tags[0]
            languages = sorted_tags

        root = dataset
        # Documents and source-only keys do not belong in the manifest root.
        for key in (
            "language",
            "image",
            "documents",
            "fdl:upstreams",
            DEPENDENCIES,
            DEFINITIONS,
        ):
            root.pop(key, None)
        _split_multilingual(root, default_lang, "keywords")
        if languages is not None:
            root["languages"] = languages
        _rename_key(root, "repository", "fdl:repository")
        _rename_key(root, "update_frequency", "fdl:updateFrequency")
        _rename_key(root, "temporal_coverage", "fdl:temporalCoverage")
        _rename_key(root, "spatial_coverage", "fdl:spatialCoverage")
        _rename_key(root, "annotations", "fdl:annotations")
        if "licenses" in root:
            root["licenses"] = _normalize_licenses(root.pop("licenses"))
        if "sources" in root:
            root["sources"] = _normalize_sources(root.pop("sources"))
        if "contributors" in root:
            root["contributors"] = _normalize_contributors(root.pop("contributors"))
        if "entities" in root:
            entities_val = root.pop("entities")
            if isinstance(entities_val, list):
                for entity in entities_val:
                    if isinstance(entity, dict):
                        _split_multilingual(entity, default_lang, KEYWORDS)
                        _rename_key(entity, "former_names", "fdl:formerNames")
            root[ENTITIES] = entities_val

        schemas_list = [
            _described_schema(name, copy.deepcopy(record), default_lang)
            for name, record in sorted(schemas_map.items())
        ]
        if schemas_list:
            root[SCHEMAS] = schemas_list

        resources = dataset.get("resources")
        if not isinstance(resources, list):
            raise FdlError("missing resources")
        for r in resources:
            name = qualified(r["name"])
            description = copy.deepcopy(tables[name])
            description.pop("table", None)
            description.pop("documents", None)
            description.pop("materialized", None)
            description.pop("primary_key", None)
            r.pop("columns", None)
            r.pop("primary_key", None)
            if "columns" in description:
                columns = description.pop("columns")
                fields = r.get("schema", {}).get("fields")
                if not isinstance(fields, list):
                    raise FdlError("missing fields")
                for col in _array(columns):
                    if not isinstance(col, dict):
                        continue
                    for fld in fields:
                        if isinstance(fld, dict) and fld.get("name") == col.get("name"):
                            fld.update(col)
                            break
            fields = r.get("schema", {}).get("fields") if isinstance(r.get("schema"), dict) else None
            if isinstance(fields, list):
                for fld in fields:
                    if isinstance(fld, dict):
                        _normalize_field_object(fld, default_lang)
            r["name"] = name
            r["type"] = "table"
            r["format"] = "parquet"
            r["mediatype"] = "application/vnd.apache.parquet"
            r.update(description)
            _split_multilingual(r, default_lang, KEYWORDS)
            if "licenses" in r:
                r["licenses"] = _normalize_licenses(r.pop("licenses"))
            if "sources" in r:
                r["sources"] = _normalize_sources(r.pop("sources"))
            _rename_key(r, "temporal_coverage", "fdl:temporalCoverage")
            _rename_key(r, "spatial_coverage", "fdl:spatialCoverage")
            _rename_key(r, "relations", RELATIONS)
            _rename_key(r, "metrics", "fdl:metrics")
            _rename_key(r, "annotations", "fdl:annotations")
            _rename_key(r, "source_path", SOURCE_PATH)
            rules.check_table_keys(r)
            # Settled here, so that readers need not know the rules.
            r.pop("hidden", None)
            r.pop(HIDDEN, None)
            if name not in visible:
                r[HIDDEN] = True
        return root


def _rename_key(obj: dict[str, Any], src: str, dst: str) -> None:
    if src in obj:
        obj[dst] = obj.pop(src)


def _split_multilingual(obj: dict[str, Any], default_lang: str, keywords_key: str) -> None:
    translations: dict[str, dict[str, Any]] = {}
    for src, dst, trans_key in (
        ("title", "title", "title"),
        ("description", "description", "description"),
        ("keywords", keywords_key, "keywords"),
        ("synonyms", "fdl:synonyms", "synonyms"),
        ("unit", "fdl:unit", "unit"),
    ):
        if src not in obj:
            continue
        value = obj.pop(src)
        if isinstance(value, dict):
            for lang, text in value.items():
                if lang == default_lang:
                    obj[dst] = text
                else:
                    translations.setdefault(lang, {})[trans_key] = text
        else:
            obj[dst] = value
    if translations:
        obj[TRANSLATIONS] = {lang: translations[lang] for lang in sorted(translations)}


def _normalize_field_object(f: dict[str, Any], default_lang: str) -> None:
    _split_multilingual(f, default_lang, KEYWORDS)
    _rename_key(f, "entity", ENTITY)
    _rename_key(f, "role", ROLE)
    _rename_key(f, "form", "fdl:form")
    _rename_key(f, "aggregate", "fdl:aggregate")
    _rename_key(f, "granularity", "fdl:granularity")
    _rename_key(f, "asset", ASSET_FIELD)
    _rename_key(f, "annotations", "fdl:annotations")


def _normalize_licenses(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    out: list[Any] = []
    for entry in value:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        item: dict[str, Any] = {}
        if "id" in entry:
            item["name"] = copy.deepcopy(entry["id"])
        elif "name" in entry:
            item["name"] = copy.deepcopy(entry["name"])
        if "title" in entry:
            item["title"] = copy.deepcopy(entry["title"])
        if "url" in entry:
            item["path"] = copy.deepcopy(entry["url"])
        elif "path" in entry:
            item["path"] = copy.deepcopy(entry["path"])
        for src, dst in (
            ("commercial_use", "fdl:commercialUse"),
            ("share_alike", "fdl:shareAlike"),
            ("attribution_required", "fdl:attributionRequired"),
        ):
            if src in entry:
                item[dst] = copy.deepcopy(entry[src])
            elif dst in entry:
                item[dst] = copy.deepcopy(entry[dst])
        out.append(item)
    return out


def _normalize_sources(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    out: list[Any] = []
    for entry in value:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        item: dict[str, Any] = {}
        if "id" in entry:
            item["fdl:id"] = copy.deepcopy(entry["id"])
        elif "fdl:id" in entry:
            item["fdl:id"] = copy.deepcopy(entry["fdl:id"])
        if "title" in entry:
            item["title"] = copy.deepcopy(entry["title"])
        if "url" in entry:
            item["path"] = copy.deepcopy(entry["url"])
        elif "path" in entry:
            item["path"] = copy.deepcopy(entry["path"])
        out.append(item)
    return out


def _normalize_contributors(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    out: list[Any] = []
    for entry in value:
        if not isinstance(entry, dict):
            out.append(entry)
            continue
        item: dict[str, Any] = {}
        if "id" in entry:
            item["fdl:id"] = copy.deepcopy(entry["id"])
        elif "fdl:id" in entry:
            item["fdl:id"] = copy.deepcopy(entry["fdl:id"])
        if "title" in entry:
            item["title"] = copy.deepcopy(entry["title"])
        if "url" in entry:
            item["path"] = copy.deepcopy(entry["url"])
        elif "path" in entry:
            item["path"] = copy.deepcopy(entry["path"])
        if "roles" in entry:
            item["roles"] = copy.deepcopy(entry["roles"])
        out.append(item)
    return out


def _described_schema(name: str, record: dict[str, Any], default_lang: str) -> dict[str, Any]:
    record.pop("schema", None)
    record.pop("documents", None)
    _split_multilingual(record, default_lang, KEYWORDS)
    _rename_key(record, "hidden", HIDDEN)
    _rename_key(record, "annotations", "fdl:annotations")
    schema: dict[str, Any] = {"name": name}
    schema.update(record)
    return schema


def _hidden(
    hide_undescribed: bool,
    schema: dict[str, Any] | None,
    table: dict[str, Any],
    guide: bool,
) -> bool:
    """Whether listings leave a table out. Hidden tables stay queryable."""
    schema_hidden = (
        schema["hidden"]
        if isinstance(schema, dict) and isinstance(schema.get("hidden"), bool)
        else None
    )
    # A hidden schema hides every table, even an explicitly visible one.
    if schema_hidden is True:
        return True
    table_hidden = table.get("hidden") if isinstance(table.get("hidden"), bool) else None
    if table_hidden is not None:
        return table_hidden
    if schema_hidden is not None:
        return schema_hidden
    if not hide_undescribed or guide:
        return False
    # dbt can list every column name even when the author supplied no metadata.
    if table.keys() - {"table", "materialized", "source_path", "columns"}:
        return False
    return not any(
        isinstance(col, dict) and col.keys() - {"name"} for col in _array(table.get("columns"))
    )


def _described_file(path: Path) -> bool:
    name = str(path)
    return name.endswith(".fdl.yml") or name.endswith(".fdl.md")


def _walk(
    root: Path,
    directory: Path,
    files: list[Path],
    links: set[Path],
    seen: set[Path],
) -> None:
    real_dir = (root / directory).resolve(strict=True)
    if real_dir in seen:
        return
    seen.add(real_dir)
    for entry in (root / directory).iterdir():
        rel = directory / entry.name
        if entry.is_symlink():
            if entry.name.startswith(".") or entry.name in (
                "target",
                "dbt_packages",
                "node_modules",
                "tables",
            ):
                continue
            links.add(rel)
            continue
        if entry.is_file():
            if _described_file(rel):
                real_file = entry.resolve(strict=True)
                if real_file not in seen:
                    seen.add(real_file)
                    files.append(rel)
            continue
        if entry.name.startswith(".") or entry.name in (
            "target",
            "dbt_packages",
            "node_modules",
            "tables",
        ):
            continue
        if entry.is_dir():
            _walk(root, rel, files, links, seen)


def _description_files(root: Path) -> list[Path]:
    """The description files, each once, with symbolic links followed. A file in the
    dataset directory goes by its own path rather than by that of a link to it.
    """
    files: list[Path] = []
    links: set[Path] = set()
    seen: set[Path] = set()
    _walk(root, Path(), files, links, seen)
    while links:
        link = min(links, key=Path.as_posix)
        links.remove(link)
        try:
            target = (root / link).resolve(strict=True)
        except OSError:
            continue
        # A folder that holds the dataset also holds what is not part of it.
        try:
            root.relative_to(target)
            continue
        except ValueError:
            pass
        if target.is_dir():
            _walk(root, link, files, links, seen)
        elif _described_file(link) and _described_file(target) and target not in seen:
            seen.add(target)
            files.append(link)
    files.sort(key=Path.as_posix)
    return files


def _repository(root: Path) -> Path | None:
    """The top directory of the Git repository that holds the dataset."""
    try:
        proc = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=root,
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if proc.returncode != 0:
        return None
    raw = proc.stdout.decode("utf-8", errors="strict").rstrip("\r\n")
    try:
        return Path(raw).resolve(strict=True)
    except OSError:
        return None


def _parse(text: str, markdown: bool) -> tuple[Any, str | None]:
    if markdown:
        if not text.startswith("---\n"):
            raise FdlError("line 1: expected YAML front matter")
        rest = text[4:]
        offset = 0
        found_end: tuple[int, str] | None = None
        for line in rest.splitlines(keepends=True):
            if line.rstrip("\r\n") == "---":
                found_end = (offset, line)
                break
            offset += len(line)
        if found_end is None:
            raise FdlError("line 1: unterminated YAML front matter")
        body = rest[found_end[0] + len(found_end[1]) :]
        yaml_text = text[: 4 + found_end[0]]
        guide = body if body.strip() else None
    else:
        yaml_text = text
        guide = None
    try:
        parsed = yaml.load(yaml_text, Loader=_StrictYamlLoader)
    except yaml.YAMLError as exc:
        raise FdlError(str(exc)) from exc
    return parsed, guide


class _Sources:
    def __init__(self) -> None:
        self.schemas: Records = {}
        self.tables: Records = {}
        self.spelling: dict[str, str] = {}
        self.origins: dict[tuple[str, str], str] = {}
        self.documents = Documents()
        self.missing: list[str] = []
        self.report = _Report()

    def insert(
        self,
        value: Any,
        origin: str,
        is_dbt: bool,
        guide: str | None,
    ) -> None:
        if not isinstance(value, dict):
            self.report.errors.append(
                f"{origin}: specify exactly one of table or schema"
            )
            return
        has_table = "table" in value
        has_schema = "schema" in value
        if has_table and not has_schema:
            kind = "table"
            target = value["table"]
        elif has_schema and not has_table:
            kind = "schema"
            target = value["schema"]
        else:
            self.report.errors.append(
                f"{origin}: specify exactly one of table or schema"
            )
            return
        if not isinstance(target, str):
            self.report.errors.append(f"{origin}/{kind}: expected a string")
            return

        name = self.spelling.get(target.lower(), target)
        if kind == "table":
            cols = value.get("columns")
            if isinstance(cols, list):
                for col in cols:
                    if isinstance(col, dict) and isinstance(col.get("name"), str):
                        actual = self.spelling.get(f"{name}.{col['name']}".lower())
                        if actual is not None:
                            col["name"] = actual
            pks = value.get("primary_key")
            if isinstance(pks, list):
                for i, key in enumerate(pks):
                    if isinstance(key, str):
                        actual = self.spelling.get(f"{name}.{key}".lower())
                        if actual is not None:
                            pks[i] = actual
            constraints.normalize(value, name, self.spelling)
            rels = value.get("relations")
            if isinstance(rels, list):
                for relation in rels:
                    if not isinstance(relation, dict):
                        continue
                    for end in ("subject", "object"):
                        c = relation.get(end)
                        if isinstance(c, str):
                            actual = self.spelling.get(f"{name}.{c}".lower())
                            if actual is not None:
                                relation[end] = actual

        validation = copy.deepcopy(value)
        if is_dbt:
            validation.pop("materialized", None)
            validation.pop("source_path", None)
        self.report.validate(kind, validation, origin)

        if guide is not None:
            self.documents.guide(name, Path(origin), guide, origin, self.report)
        self.documents.list(name, value, origin, self.report)

        records = self.tables if kind == "table" else self.schemas
        record = records.setdefault(name, {kind: name})

        for i, col in enumerate(_array(value.get("columns"))):
            if isinstance(col, dict) and isinstance(col.get("name"), str):
                self.origins.setdefault(
                    (name, f"column/{col['name']}"),
                    f"{origin}/columns/{i}/name",
                )

        for key, _ in constraints.KEYS:
            if key in value:
                lst = value.pop(key)
                for i, item in enumerate(_array(lst)):
                    sig = constraints.signature(item, name)
                    location = f"{origin}/{key}/{i}"
                    origin_key = (name, f"{key}/{sig}")
                    if origin_key in self.origins:
                        first = self.origins[origin_key]
                        self.report.errors.append(
                            f"{location}: duplicate {name}.{key} (also {first})"
                        )
                    self.origins[origin_key] = location
                    record.setdefault(key, []).append(copy.deepcopy(item))

        def _insert_field(
            obj: dict[str, Any],
            key: str,
            field_val: Any,
            path: str,
            location: str,
        ) -> None:
            first = self.origins.setdefault((name, path), location)
            if key in obj:
                self.report.errors.append(
                    f"{location}: duplicate {name}.{key} (also {first})"
                )
            else:
                obj[key] = copy.deepcopy(field_val)

        value.pop("$schema", None)
        value.pop(kind, None)
        if "columns" in value:
            columns = value.pop("columns")
            lst = record.setdefault("columns", [])
            for i, col in enumerate(_array(columns)):
                if not isinstance(col, dict) or not isinstance(col.get("name"), str):
                    continue
                column = col["name"]
                idx = next(
                    (j for j, c in enumerate(lst) if isinstance(c, dict) and c.get("name") == column),
                    None,
                )
                if idx is None:
                    lst.append({"name": column})
                    idx = len(lst) - 1
                for k, v in col.items():
                    if k != "name":
                        _insert_field(
                            lst[idx],
                            k,
                            v,
                            f"columns/{column}/{k}",
                            f"{origin}/columns/{i}/{k}",
                        )

        for k, v in value.items():
            _insert_field(record, k, v, k, f"{origin}/{k}")
        self.origins.setdefault((name, kind), f"{origin}/{kind}")

    def files(self, root: Path) -> None:
        paths = _description_files(root)
        try:
            dbt.check_ignore(root, paths)
        except Exception as exc:
            self.report.errors.append(f"dbt_project.yml: {exc}")
        for path in paths:
            origin = str(path)
            try:
                text = (root / path).read_text(encoding="utf-8").replace("\r\n", "\n")
            except OSError as exc:
                self.report.errors.append(f"{origin}: {exc}")
                continue
            try:
                val, guide = _parse(text, origin.endswith(".md"))
            except Exception as exc:
                self.report.errors.append(f"{origin}: {exc}")
                continue
            # Preserve line numbers when checking links in Markdown bodies.
            body = None
            if guide is not None:
                prefix_lines = text[: len(text) - len(guide)].count("\n")
                body = ("\n" * prefix_lines) + guide
            self.insert(val, origin, False, body)

    def load_dbt(
        self,
        root: Path,
        config: Any,
        dataset: dict[str, Any],
    ) -> dict[str, Any] | None:
        if not isinstance(config, dict) or not isinstance(config.get("manifest"), str):
            return None
        path = config["manifest"]
        try:
            full = (root / path).resolve(strict=True)
            try:
                full.relative_to(root)
            except ValueError:
                raise FdlError("manifest outside project")
            manifest = json.loads(full.read_bytes().decode("utf-8"))
        except Exception as exc:
            self.report.errors.append(f".fdl/config.json/dbt/manifest: {path}: {exc}")
            return None

        errors: list[str] = []
        warnings: list[str] = []
        repo = _repository(root)
        for where_, v in dbt.extract(
            manifest,
            errors,
            warnings,
            config.get("import_constraints") is True,
            dataset,
        ):
            # dbt gives the path in its project. Readers look for it in the repository,
            # whose pages do not follow a linked folder.
            source_path = v.get("source_path")
            if isinstance(source_path, str) and repo is not None:
                try:
                    real_file = (root / source_path).resolve(strict=True)
                    rel = real_file.relative_to(repo)
                    v["source_path"] = slashed(rel)
                except (OSError, ValueError):
                    pass
            self.insert(v, f"{path}#{where_}", True, None)
        self.report.errors.extend(f"{path}: {e}" for e in errors)
        self.report.warnings.extend(f"{path}: {w}" for w in warnings)
        return manifest

    def check_targets(
        self,
        root: Path,
        dataset: dict[str, Any],
        input_tables: Tables | None,
    ) -> None:
        names: set[str] = set()
        schemas: set[str] = set()
        resources = _array(dataset.get("resources"))
        for i, r in enumerate(resources):
            if not isinstance(r, dict) or not isinstance(r.get("name"), str):
                continue
            name = qualified(r["name"])
            label = f"{SOURCE}/resources/{i}"
            self.report.validate("resource", r, label)
            schema_part, table_part = name.split(".", 1)
            for kind, value in (("schema", schema_part), ("table", table_part)):
                if not identifier(value):
                    self.report.errors.append(
                        f"{label}/name: invalid {kind} name {value!r} in {name!r}, expected [a-z_][a-z0-9_]*"
                    )
            if name in names:
                self.report.errors.append(f"{label}: duplicate table {name}")
            names.add(name)
            schemas.add(schema_part)

            # A source import requires a path. Check explicit paths even for metadata-only exports.
            if "path" in r or (input_tables is not None and name not in input_tables):
                try:
                    rpaths = manifest_paths(r)
                    for p in rpaths:
                        if not (root / p).is_file():
                            self.missing.append(f"{label}/path: missing file {p}")
                except FdlError as exc:
                    self.report.errors.append(f"{label}/path: {exc}")

            table = self.tables.setdefault(name, {})
            fields = _array(r.get("schema", {}).get("fields") if isinstance(r.get("schema"), dict) else None)
            for j, c in enumerate(_array(table.get("columns"))):
                if not isinstance(c, dict) or not isinstance(c.get("name"), str):
                    continue
                column = c["name"]
                fld = next((f for f in fields if isinstance(f, dict) and f.get("name") == column), None)
                at = self.origins.get((name, f"column/{column}"), f"{label}/columns/{j}")
                if fld is not None:
                    if c.get("asset") is True and fld.get("type") != "string":
                        self.report.errors.append(
                            f"{at}: asset column {name}.{column} must be a string"
                        )
                else:
                    self.report.errors.append(f"{at}: unknown column {name}.{column}")

            for j, key in enumerate(_array(table.get("primary_key"))):
                cols = _array(table.get("columns"))
                if cols and not any(isinstance(c, dict) and c.get("name") == key for c in cols):
                    at = self.origins[(name, "primary_key")]
                    self.report.warnings.append(
                        f"{at}/{j}: {_json_compact(key)} is not listed in columns"
                    )
                if not any(isinstance(f, dict) and f.get("name") == key for f in fields):
                    at = self.origins[(name, "primary_key")]
                    self.report.errors.append(
                        f"{at}/{j}: unknown primary key column {_json_compact(key)} on {name}"
                    )

            relations = _array(table.get("relations"))
            for j, relation in enumerate(relations):
                at = f"{self.origins[(name, 'relations')]}/{j}"
                first_idx = next((idx for idx, prev in enumerate(relations[:j]) if prev == relation), None)
                if first_idx is not None:
                    self.report.errors.append(
                        f"{at}: duplicate relation (also /relations/{first_idx})"
                    )
                if not isinstance(relation, dict):
                    continue
                for end in ("subject", "object"):
                    column = relation.get(end)
                    if not isinstance(column, str):
                        continue
                    if not any(isinstance(f, dict) and f.get("name") == column for f in fields):
                        self.report.errors.append(
                            f"{at}/{end}: unknown column {name}.{column}"
                        )
                    elif not any(
                        isinstance(c, dict)
                        and c.get("name") == column
                        and isinstance(c.get("entity"), str)
                        for c in _array(table.get("columns"))
                    ):
                        self.report.errors.append(
                            f"{at}/{end}: column {name}.{column} has no entity"
                        )
                if isinstance(relation.get("subject"), str) and relation.get("subject") == relation.get("object"):
                    self.report.errors.append(
                        f"{at}: subject and object are the same column"
                    )

        for i, entity in enumerate(_array(dataset.get("entities"))):
            if not isinstance(entity, dict):
                continue
            register = entity.get("register")
            if not isinstance(register, dict):
                continue
            at = f"{SOURCE}/entities/{i}/register"
            tname = register.get("table")
            if not isinstance(tname, str):
                continue
            resource = next(
                (
                    r
                    for r in resources
                    if isinstance(r, dict)
                    and isinstance(r.get("name"), str)
                    and qualified(r["name"]) == tname
                ),
                None,
            )
            if resource is None:
                self.report.errors.append(f"{at}/table: unknown table {tname}")
                continue
            fields = _array(
                resource.get("schema", {}).get("fields")
                if isinstance(resource.get("schema"), dict)
                else None
            )
            for key in ("column", "label"):
                column = register.get(key)
                if isinstance(column, str) and not any(
                    isinstance(f, dict) and f.get("name") == column for f in fields
                ):
                    self.report.errors.append(
                        f"{at}/{key}: unknown column {tname}.{column}"
                    )
            reg_col = next(
                (
                    f
                    for f in fields
                    if isinstance(f, dict) and f.get("name") == register.get("column")
                ),
                None,
            )
            if reg_col is not None:
                has_match = any(
                    isinstance(c, dict)
                    and c.get("name") == reg_col.get("name")
                    and c.get("entity") == entity.get("name")
                    and c.get("form") is None
                    for c in _array(self.tables.get(tname, {}).get("columns"))
                )
                if not has_match:
                    col_name = reg_col.get("name") if isinstance(reg_col.get("name"), str) else ""
                    ent_name = entity.get("name") if isinstance(entity.get("name"), str) else ""
                    self.report.errors.append(
                        f"{at}/column: column {tname}.{col_name} does not have the identifiers of {ent_name}"
                    )

        for kind, recs, actual in (
            ("table", self.tables, names),
            ("schema", self.schemas, schemas),
        ):
            for key in sorted(recs):
                if key not in actual:
                    at = self.origins[(key, kind)]
                    self.report.errors.append(f"{at}: unknown {kind} {key}")


def _inline(source: dict[str, Any], sources: _Sources) -> None:
    """Extract only author-supplied descriptions, before a catalog can replace the
    source fields with actual column names and types.
    """
    _SKIP_RESOURCE = frozenset(
        {
            "name",
            "schema",
            "path",
            "type",
            "format",
            "mediatype",
            "encoding",
            "bytes",
            "hash",
            "dialect",
            "profile",
            "data",
        }
    )
    _SKIP_FIELD = frozenset(
        {
            "name",
            "type",
            "format",
            "constraints",
            "bareNumber",
            "decimalChar",
            "groupChar",
            "missingValues",
            "trueValues",
            "falseValues",
        }
    )
    for i, r in enumerate(_array(source.get("resources"))):
        label = f"{SOURCE}/resources/{i}"
        if not isinstance(r, dict) or not isinstance(r.get("name"), str):
            sources.report.errors.append(f"{label}/name: missing resource name")
            continue
        desc: dict[str, Any] = {"table": qualified(r["name"])}
        for k, v in r.items():
            if k not in _SKIP_RESOURCE and not k.startswith("fdl:"):
                desc[k] = copy.deepcopy(v)
        columns: list[dict[str, Any]] = []
        schema = r.get("schema") if isinstance(r.get("schema"), dict) else {}
        for f in _array(schema.get("fields")):
            if not isinstance(f, dict):
                continue
            col: dict[str, Any] = {"name": copy.deepcopy(f.get("name"))}
            for k, v in f.items():
                if k not in _SKIP_FIELD and not k.startswith("fdl:"):
                    col[k] = copy.deepcopy(v)
            if len(col) > 1:
                columns.append(col)
        if columns:
            if isinstance(desc.get("columns"), list):
                desc["columns"].extend(columns)
            else:
                desc["columns"] = columns
        constraints.inline(r, desc, label, sources.report)
        if "primaryKey" in schema:
            pk = schema["primaryKey"]
            if "primary_key" in desc:
                sources.report.errors.append(
                    f"{label}/primary_key: duplicate of {label}/schema/primaryKey"
                )
            desc["primary_key"] = [pk] if isinstance(pk, str) else copy.deepcopy(pk)
        if len(desc) > 1:
            sources.insert(desc, label, False, None)


def check_manifest(manifest: dict[str, Any]) -> None:
    """Validate a commit manifest against the v2 manifest schema and reserved keys."""
    for r in _array(manifest.get("resources")):
        if isinstance(r, dict) and is_table(r):
            rules.check_table_keys(r)
    report = _Report()
    report.validate("manifest", manifest, SOURCE)
    report.finish()


def check_lockfile(lockfile: dict[str, Any]) -> None:
    """Validate an fdl-lock.json file against the v2 lock schema."""
    report = _Report()
    report.validate("lock", lockfile, LOCKFILE)
    report.finish()


def read(project: Project, published: dict[str, Any] | None = None) -> Checked:
    """With `published`, the tables are those of that manifest, not of the source."""
    return _load_with(project, published, preview=False, meta_only=False)


def load(
    project: Project,
    published: dict[str, Any] | None = None,
    preview: bool = False,
) -> Checked:
    """Load and validate dataset descriptions, optionally collecting preview suggestions."""
    return _load_with(project, published, preview=preview, meta_only=False)


def load_meta_only(project: Project) -> Checked:
    """Load descriptions without requiring data files or a DuckLake catalog (`fdl export --meta-only`)."""
    return _load_with(project, None, preview=False, meta_only=True)


def _load_with(
    project: Project,
    published: dict[str, Any] | None,
    preview: bool,
    meta_only: bool,
) -> Checked:
    root = project.root.resolve(strict=True)
    sources = _Sources()
    try:
        dataset: dict[str, Any] = project.source()
    except Exception as exc:
        sources.report.errors.append(f"{SOURCE}: {exc}")
        dataset = {}
    sources.report.validate("dataset", dataset, SOURCE)

    if (root / "README.md").is_file():
        sources.documents.guide("", Path("README.md"), None, "README.md", sources.report)
    sources.documents.list("", dataset, SOURCE, sources.report)

    source = copy.deepcopy(dataset)
    settings = project.settings()
    merged: Tables = {}
    from fdl import ducklake

    ducklake_cfg = ducklake.working_config(root, settings)
    if published is not None:
        from fdl import parts

        parts.use_tables(dataset, published)
    elif not meta_only and ducklake_cfg is not None:
        try:
            ducklake.merge(root, ducklake_cfg, dataset, merged)
            if preview and ducklake.managed(root):
                for files in merged.values():
                    for data in files:
                        for item in (data, data.deletes):
                            if item is not None and not (root / item.file.path).is_file():
                                sources.missing.append(f"missing file {item.file.path}")
        except Exception as exc:
            sources.report.errors.append(f".fdl/config.json/ducklake: {exc}")

    for r in _array(dataset.get("resources")):
        if isinstance(r, dict) and isinstance(r.get("name"), str):
            name = qualified(r["name"])
            schema_part = name.split(".", 1)[0]
            sources.spelling[schema_part.lower()] = schema_part
            sources.spelling[name.lower()] = name
            schema = r.get("schema") if isinstance(r.get("schema"), dict) else {}
            for f in _array(schema.get("fields")):
                if isinstance(f, dict) and isinstance(f.get("name"), str):
                    col = f["name"]
                    sources.spelling[f"{name}.{col}".lower()] = col

    for entity in _array(dataset.get("entities")):
        if not isinstance(entity, dict):
            continue
        register = entity.get("register")
        if not isinstance(register, dict):
            continue
        raw_table = register.get("table")
        if not isinstance(raw_table, str):
            continue
        table = sources.spelling.get(raw_table.lower())
        if table is None:
            continue
        for key in ("column", "label"):
            raw_col = register.get(key)
            if isinstance(raw_col, str):
                actual_col = sources.spelling.get(f"{table}.{raw_col}".lower())
                if actual_col is not None:
                    register[key] = actual_col
        register["table"] = table

    _inline(source, sources)
    sources.files(root)

    dbt_info: tuple[dict[str, Any], bool] | None = None
    dbt_cfg = settings.get("dbt")
    if dbt_cfg is not None:
        manifest = sources.load_dbt(root, dbt_cfg, dataset)
        if manifest is not None and preview:
            dbt_info = (manifest, isinstance(dbt_cfg, dict) and dbt_cfg.get("import_constraints") is True)

    # In `--meta-only` mode, synthesize stub resources for tables described in
    # `*.fdl.yml`, `*.fdl.md` or dbt when no physical data/catalog exists yet.
    if meta_only:
        resources = dataset.setdefault("resources", [])
        existing = {
            qualified(r["name"])
            for r in resources
            if isinstance(r, dict) and isinstance(r.get("name"), str)
        }
        for name in sorted(sources.tables):
            if name in existing:
                continue
            table = sources.tables[name]
            fields = [
                {"name": c["name"], "type": "any"}
                for c in _array(table.get("columns"))
                if isinstance(c, dict) and isinstance(c.get("name"), str)
            ]
            resources.append(
                {
                    "name": name,
                    "type": "table",
                    "format": "parquet",
                    "schema": {"fields": fields},
                }
            )

    # An empty DuckLake catalog is a failed build, not a dataset of definitions.
    # Without the README, the manifest would have no resources, which Data Packages need.
    defines = (
        bool(_array(dataset.get("entities")))
        and ducklake_cfg is None
        and (root / "README.md").is_file()
    )
    if not meta_only and not _array(dataset.get("resources")) and not defines:
        sources.report.errors.append(
            f"{SOURCE}/resources: nothing to commit: add a table, or define `entities` and add README.md"
        )

    input_tables = merged if (published is None and not meta_only) else None
    sources.check_targets(root, dataset, input_tables)

    schemas = sources.schemas
    tables = sources.tables
    origins = sources.origins
    missing = sources.missing
    report = sources.report

    guides = {key for key in tables if sources.documents.has_guide(key)}
    documents = sources.documents.check(
        root,
        [*sorted(schemas.keys()), *sorted(tables.keys())],
        report,
    )

    language = dataset["language"] if isinstance(dataset.get("language"), str) else "und"
    rules.normalize("dataset", dataset, language)

    # Whether each entity of the dataset has a description here.
    own: dict[str, bool] = {
        e["name"]: rules.describes(e)
        for e in _array(dataset.get("entities"))
        if isinstance(e, dict) and isinstance(e.get("name"), str)
    }

    elsewhere: dict[str, list[str]] = {}
    try:
        from fdl import upstream

        elsewhere = upstream.defined(project, source, published)
    except Exception as exc:
        report.errors.append(str(exc))

    unknown: dict[str, int] = {}
    clashes: dict[str, list[str]] = {}
    for kind, recs in (("schema", schemas), ("table", tables)):
        for name, v in sorted(recs.items()):
            rules.normalize(kind, v, language)
            role_errors = rules.roles(v)
            report.errors.extend(f"{name}{e}" for e in role_errors)
            for entity, col_count in rules.entities(v).items():
                if entity not in elsewhere:
                    if entity not in own:
                        unknown[entity] = unknown.get(entity, 0) + col_count
                else:
                    datasets = elsewhere[entity]
                    if len(datasets) > 1 and own.get(entity) is not True:
                        clashes[entity] = datasets

    # Entities need no definition, so this only helps to find a misspelling.
    for entity, col_count in sorted(unknown.items()):
        suffix = "" if col_count == 1 else "s"
        print(f"info: unknown entity {entity} ({col_count} column{suffix})", file=sys.stderr)
    for entity, datasets in sorted(clashes.items()):
        report.errors.append(
            f"{SOURCE}/fdl:definitions: {' and '.join(datasets)} define the entity {entity}: keep one of them"
        )

    for key in ("licenses", "sources"):
        records_list: list[tuple[str, dict[str, Any]]] = [(SOURCE, dataset)]
        for name in sorted(tables):
            record = tables[name]
            label = origins.get((name, key))
            if label is not None:
                origin_file = label.rsplit("/", 1)[0] if "/" in label else label
                records_list.append((origin_file, record))
        rules.resolve_key(key, records_list, report.errors, report.warnings)

    checked = Checked(
        suggestions=[],
        dataset=dataset,
        schemas=schemas,
        table_descriptions=tables,
        tables=merged,
        guides=guides,
        documents=documents,
        missing=missing,
        hide_undescribed=settings.get("listing", {}).get("hideUndescribed", False),
    )
    unlicensed_msg = checked._unlicensed()
    if unlicensed_msg is not None:
        report.warnings.append(unlicensed_msg)
    report.finish()

    if not meta_only:
        constraints.apply(checked.dataset, checked.table_descriptions)
    else:
        # Move primary_key / unique_keys / foreign_keys into schema without physical type checks.
        resources = checked.dataset.get("resources")
        if isinstance(resources, list):
            for r in resources:
                qname = qualified(r["name"])
                r["name"] = qname
                table = checked.table_descriptions.get(qname)
                if isinstance(table, dict):
                    if "primary_key" in table:
                        r["schema"]["primaryKey"] = table.pop("primary_key")
                    for key, standard in constraints.KEYS:
                        if key in table:
                            r["schema"][standard] = table.pop(key)

    if preview:
        for r in _array(checked.dataset.get("resources")):
            schema = r.get("schema") if isinstance(r.get("schema"), dict) else {}
            for _, key in constraints.KEYS:
                for declaration in _array(schema.get(key)):
                    checked.suggestions.append(
                        f"declared\t{r['name']}\t{key}\t{_json_compact(declaration)}"
                    )
        if dbt_info is not None:
            manifest_doc, enabled = dbt_info
            checked.suggestions.extend(
                dbt.candidates(manifest_doc, enabled, checked.dataset)
            )

    return checked

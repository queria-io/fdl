"""Combine the data of one manifest with the descriptions of another."""

from __future__ import annotations

from collections.abc import Callable, Sequence
import copy
from typing import Any

from fdl import manifest as manifest_mod
from fdl.manifest import (
    ABOUT,
    ASSET_FIELD,
    DEFINITIONS,
    ENTITIES,
    HIDDEN,
    LANGUAGE,
    LINKS,
    PROFILE,
    RELATIONS,
    ROLE,
    SCHEMAS,
    TRANSLATION_OF,
    is_asset,
    is_document,
    is_hidden,
    primary_key,
    qualified,
)


def _physical_keys() -> tuple[tuple[str, ...], tuple[str, ...]]:
    from fdl.diff import PHYSICAL_FIELD, PHYSICAL_TABLE

    return tuple(PHYSICAL_TABLE), (*PHYSICAL_FIELD, ASSET_FIELD)


def use_tables(source: dict[str, Any], published: dict[str, Any]) -> None:
    """Give `source` the tables of a published manifest without their descriptions.

    Properties that the source gives for a table of the same name are kept.
    """
    physical_table, data_field = _physical_keys()
    raw_given = source.get("resources")
    given: list[Any] = copy.deepcopy(raw_given) if isinstance(raw_given, list) else []

    tables = copy.deepcopy(manifest_mod.tables(published))
    for table in tables:
        table_name = (
            qualified(table["name"]) if isinstance(table.get("name"), str) else None
        )
        src_table: dict[str, Any] = {}
        for r in given:
            if isinstance(r, dict):
                r_name = qualified(r["name"]) if isinstance(r.get("name"), str) else None
                if r_name == table_name:
                    src_table = r
                    break

        src_schema = src_table.get("schema")
        schema: dict[str, Any] = (
            copy.deepcopy(src_schema) if isinstance(src_schema, dict) else {}
        )
        src_fields = (
            src_schema.get("fields")
            if isinstance(src_schema, dict) and isinstance(src_schema.get("fields"), list)
            else []
        )

        tbl_schema = table.get("schema")
        fields = (
            tbl_schema.pop("fields", None)
            if isinstance(tbl_schema, dict)
            else None
        )
        if isinstance(fields, list):
            for field in fields:
                if not isinstance(field, dict):
                    continue
                own_field: dict[str, Any] = {}
                for f in src_fields:
                    if isinstance(f, dict) and f.get("name") == field.get("name"):
                        own_field = f
                        break
                _replace(field, own_field, data_field)

        schema["fields"] = fields
        table["schema"] = schema
        _replace(table, src_table, physical_table)
        table.pop(PROFILE, None)

    source["resources"] = tables


def with_descriptions(
    old: dict[str, Any],
    new: dict[str, Any],
) -> dict[str, Any]:
    """Return the data of `old` combined with the descriptions of `new`.

    Schemas, tables and columns that `new` lacks keep their own.
    """
    from fdl import descriptions, keys, upstream

    physical_table, data_field = _physical_keys()
    described = manifest_mod.tables(new)
    resources = copy.deepcopy(manifest_mod.tables(old))

    def _table_name(r: dict[str, Any]) -> str | None:
        return qualified(r["name"]) if isinstance(r.get("name"), str) else None

    for table in resources:
        tname = _table_name(table)
        src_table = next((r for r in described if _table_name(r) == tname), None)
        if src_table is None:
            continue

        src_schema = src_table.get("schema")
        src_fields = (
            src_schema.get("fields")
            if isinstance(src_schema, dict) and isinstance(src_schema.get("fields"), list)
            else []
        )
        tbl_schema = table.get("schema")
        if isinstance(tbl_schema, dict) and isinstance(tbl_schema.get("fields"), list):
            for field in tbl_schema["fields"]:
                if not isinstance(field, dict):
                    continue
                src_field = next(
                    (
                        f
                        for f in src_fields
                        if isinstance(f, dict) and f.get("name") == field.get("name")
                    ),
                    None,
                )
                if src_field is not None:
                    _replace(field, src_field, data_field)

        own_pk = (
            copy.deepcopy(tbl_schema.get("primaryKey"))
            if isinstance(tbl_schema, dict) and "primaryKey" in tbl_schema
            else None
        )
        _replace(table, src_table, physical_table)
        tbl_schema = table.get("schema")
        if isinstance(tbl_schema, dict) and isinstance(src_schema, dict):
            _replace(tbl_schema, src_schema, ("fields",))

        # A key with a column that the restored data lacks does not hold for it.
        columns = [
            f.get("name")
            for f in (
                tbl_schema.get("fields")
                if isinstance(tbl_schema, dict) and isinstance(tbl_schema.get("fields"), list)
                else []
            )
            if isinstance(f, dict)
        ]
        if isinstance(tbl_schema, dict):
            pk = tbl_schema.get("primaryKey")
            if isinstance(pk, list) and not all(c in columns for c in pk):
                tbl_schema.pop("primaryKey", None)
                if own_pk is not None:
                    tbl_schema["primaryKey"] = own_pk

        # Nor does a relation of such a column.
        relations = table.get(RELATIONS)
        if isinstance(relations, list):
            kept = [
                r
                for r in relations
                if isinstance(r, dict)
                and r.get("subject") in columns
                and r.get("object") in columns
            ]
            if kept:
                table[RELATIONS] = kept
            else:
                table.pop(RELATIONS, None)

    manifest = copy.deepcopy(new)
    upstream.copy(old, manifest)

    # A register that the restored data lacks lists nothing, and an entity with
    # nothing else goes with it.
    entities = manifest.get(ENTITIES)
    if isinstance(entities, list):
        kept_entities: list[Any] = []
        for entity in entities:
            is_described = descriptions.describes(entity)
            if not isinstance(entity, dict):
                kept_entities.append(entity)
                continue
            register = entity.get("register")
            if not isinstance(register, dict):
                kept_entities.append(entity)
                continue
            reg_table_name = register.get("table")
            reg_table = next(
                (t for t in resources if _table_name(t) == reg_table_name),
                None,
            )

            def _has_col(col_val: Any) -> bool:
                if col_val is None or reg_table is None:
                    return False
                ts = reg_table.get("schema")
                flds = ts.get("fields") if isinstance(ts, dict) else None
                if not isinstance(flds, list):
                    return False
                return any(
                    isinstance(f, dict) and f.get("name") == col_val for f in flds
                )

            if not _has_col(register.get("column")):
                entity.pop("register", None)
                if is_described:
                    kept_entities.append(entity)
                continue
            if not _has_col(register.get("label")):
                register.pop("label", None)
            kept_entities.append(entity)
        if kept_entities:
            manifest[ENTITIES] = kept_entities
        else:
            manifest.pop(ENTITIES, None)

    def _schema_list(m: dict[str, Any]) -> list[Any]:
        s = m.get(SCHEMAS)
        return copy.deepcopy(s) if isinstance(s, list) else []

    schemas = _schema_list(new)
    for own in _schema_list(old):
        if not any(
            isinstance(s, dict) and isinstance(own, dict) and s.get("name") == own.get("name")
            for s in schemas
        ):
            schemas.append(own)

    # In the order of `fdl commit`.
    schemas.sort(
        key=lambda s: s.get("name", "") if isinstance(s, dict) and isinstance(s.get("name"), str) else ""
    )
    used_schemas: list[Any] = []
    for schema in schemas:
        sname = schema.get("name", "") if isinstance(schema, dict) and isinstance(schema.get("name"), str) else ""
        prefix = f"{sname}."
        used = False
        for table in resources:
            tname = table.get("name", "") if isinstance(table.get("name"), str) else ""
            if qualified(tname).startswith(prefix):
                used = True
                # A hidden schema hides tables that `new` lacks too.
                if isinstance(schema, dict) and is_hidden(schema):
                    table[HIDDEN] = True
        if used:
            used_schemas.append(schema)
    schemas = used_schemas

    # Profiles show rows, so hidden tables have none.
    for table in resources:
        if HIDDEN in table:
            table.pop(PROFILE, None)

    manifest.pop(SCHEMAS, None)
    if schemas:
        manifest[SCHEMAS] = schemas

    resources.extend(_merged_documents(old, new, resources, schemas))
    resources.extend(copy.deepcopy(manifest_mod.assets(old)))

    # The latest keys can name what the restored data lacks.
    descriptions.drop_unfit_keys(resources)
    descriptions.validate_keys(resources)

    # Restore reads no rows. Reuse only checks from the snapshot that supplied
    # the data. Establish target keys first, including for cyclic references.
    previous = old.get("resources") if isinstance(old.get("resources"), list) else []
    for kind in ("primary_key", "unique_keys", "foreign_keys"):
        for table in resources:
            if is_document(table):
                continue
            tbl_schema = table.get("schema") if isinstance(table.get("schema"), dict) else {}
            if kind == "primary_key":
                declared = primary_key(table)
            elif kind == "unique_keys":
                declared = tbl_schema.get("uniqueKeys")
            else:
                declared = tbl_schema.get("foreignKeys")
            unchecked = declared is not None and not keys.reusable(
                resources, previous, table, kind
            )
            keys.mark(table, kind, unchecked)

    manifest["resources"] = resources

    # Columns that are gone use no definition.
    raw_definers = new.get(DEFINITIONS)
    definers = [
        copy.deepcopy(d)
        for d in (raw_definers if isinstance(raw_definers, list) else [])
        if isinstance(d, dict)
    ]
    upstream.write_definitions(manifest, definers)
    return manifest


def _merged_documents(
    old: dict[str, Any],
    new: dict[str, Any],
    tables: list[dict[str, Any]],
    schemas: list[Any],
) -> list[dict[str, Any]]:
    """Return the documents of `new`, keeping `old` documents for schemas/tables `new` lacks."""

    def _subject_names(
        tbls: list[dict[str, Any]],
        schs: list[Any],
    ) -> set[str]:
        q_tables = [
            qualified(t["name"])
            for t in tbls
            if isinstance(t.get("name"), str)
        ]
        names: set[str] = {
            s["name"]
            for s in schs
            if isinstance(s, dict) and isinstance(s.get("name"), str)
        }
        for qt in q_tables:
            if "." in qt:
                names.add(qt.split(".", 1)[0])
        names.update(q_tables)
        names.add("")
        return names

    new_schemas = new.get(SCHEMAS) if isinstance(new.get(SCHEMAS), list) else []
    described = _subject_names(manifest_mod.tables(new), new_schemas)
    present = _subject_names(tables, schemas)

    def _filter_about(
        docs: list[dict[str, Any]],
        counts: Callable[[str], bool],
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for doc in docs:
            d = copy.deepcopy(doc)
            about = d.get(ABOUT)
            if isinstance(about, list):
                kept = [s for s in about if isinstance(s, str) and counts(s)]
                if kept:
                    d[ABOUT] = kept
                else:
                    d.pop(ABOUT, None)
                    d.pop(ROLE, None)
            out.append(d)
        return out

    def _non_asset_documents(m: dict[str, Any]) -> list[dict[str, Any]]:
        return [d for d in manifest_mod.documents(m) if not is_asset(d)]

    latest = _filter_about(_non_asset_documents(new), lambda s: s in present)
    own = _filter_about(
        _non_asset_documents(old),
        lambda s: s in present and s not in described,
    )

    # Start from the documents that are about something, and follow the links.
    pending: list[str] = [
        d["name"]
        for d in (*latest, *own)
        if ABOUT in d and isinstance(d.get("name"), str)
    ]
    documents: list[dict[str, Any]] = []
    seen_names: set[str] = set()

    while pending:
        name = pending.pop()
        if name in seen_names:
            continue
        side: list[dict[str, Any]] | None = None
        doc: dict[str, Any] | None = None
        for d in latest:
            if d.get("name") == name:
                side, doc = latest, d
                break
        if doc is None:
            for d in own:
                if d.get("name") == name:
                    side, doc = own, d
                    break
        if doc is None or side is None:
            continue

        links = doc.get(LINKS)
        if isinstance(links, list):
            for link in links:
                if isinstance(link, str):
                    pending.append(link)
        # A guide brings the translations that it had there.
        for candidate in side:
            if candidate.get(TRANSLATION_OF) == name and isinstance(
                candidate.get("name"), str
            ):
                pending.append(candidate["name"])

        seen_names.add(name)
        documents.append(copy.deepcopy(doc))

    # A translation that is only linked stays without its guide, as any other file.
    kept_names = {d.get("name") for d in documents if isinstance(d.get("name"), str)}
    for doc in documents:
        of = doc.get(TRANSLATION_OF)
        if of is not None and of not in kept_names:
            doc.pop(TRANSLATION_OF, None)
            doc.pop(LANGUAGE, None)

    documents.sort(
        key=lambda d: d.get("name", "") if isinstance(d.get("name"), str) else ""
    )
    return documents


def _replace(
    to: dict[str, Any],
    src: dict[str, Any],
    physical: Sequence[str],
) -> None:
    """Take all properties except `physical` ones from `src`."""
    physical_set = set(physical)
    for k in list(to.keys()):
        if k not in physical_set:
            del to[k]
    for k, v in src.items():
        if k not in physical_set:
            to[k] = copy.deepcopy(v)

"""Commit manifest constants, normalization, and in-memory Snapshot/DataFile models."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import json
from typing import Any

from fdl.disk import inside
from fdl.errors import FdlError
from fdl.uuidv7 import parse_uuid

# Bundled v2 JSON Schema URLs.
CATALOG_SCHEMA = "https://fdl.queria.io/schemas/v2/catalog.json"
MANIFEST_SCHEMA = "https://fdl.queria.io/schemas/v2/manifest.json"
DATASET_SCHEMA = "https://fdl.queria.io/schemas/v2/dataset.json"
LOCK_SCHEMA = "https://fdl.queria.io/schemas/v2/lock.json"

BASE = "fdl:base"
RESTORED = "fdl:restored"
WITHDRAWN = "fdl:withdrawn"
EXPIRED = "fdl:expired"
EXPIRING = "fdl:expiring"
KEPT = "fdl:ducklakeCatalog"
DATA_PATH = "dataPath"

PROFILE = "fdl:profile"
UNCHECKED = "fdl:unchecked"
DEPENDENCIES = "dependencies"
DEPENDS_ON = "fdl:dependsOn"
SQL = "fdl:sql"
HIDDEN = "fdl:hidden"
SOURCE_PATH = "fdl:sourcePath"
ENTITIES = "fdl:entities"
RELATIONS = "fdl:relations"
ENTITY = "fdl:entity"
ASSET_FIELD = "fdl:asset"
TRANSLATIONS = "fdl:translations"
KEYWORDS = "fdl:keywords"
SCHEMAS = "fdl:schemas"

ROLE = "fdl:role"
ABOUT = "fdl:about"
LINKS = "fdl:links"
TRANSLATION_OF = "fdl:translationOf"
LANGUAGE = "fdl:language"
ASSET = "asset"

HEAD = "commits/HEAD"

CIRCUMSTANCES = (
    "fdl:commit",
    "fdl:parent",
    "created",
    "fdl:author",
    "fdl:message",
    "fdl:gitHead",
    RESTORED,
    BASE,
    KEPT,
)


class Part(Enum):
    DATA = "data"
    META = "meta"


@dataclass
class StoredFile:
    """A file referenced by a commit (data, delete, profile, document, or catalog)."""

    path: str
    bytes: int | None = None
    hash: str | None = None
    mediatype: str | None = None

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> StoredFile:
        if not isinstance(data, dict) or not isinstance(data.get("path"), str):
            raise FdlError(f"invalid file entry: {data!r}")
        raw_bytes = data.get("bytes")
        return cls(
            path=data["path"],
            bytes=int(raw_bytes) if raw_bytes is not None else None,
            hash=data.get("hash"),
            mediatype=data.get("mediatype"),
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {"path": self.path}
        if self.bytes is not None:
            out["bytes"] = self.bytes
        if self.hash is not None:
            out["hash"] = self.hash
        if self.mediatype is not None:
            out["mediatype"] = self.mediatype
        return out

    def require_bytes(self) -> int:
        if self.bytes is None:
            raise FdlError(f"{self.path} has no size")
        return self.bytes

    def key(self) -> tuple[str, int | None]:
        return (self.path, self.bytes)


@dataclass
class DataFile:
    """One file in an Iceberg scan or its DuckLake deletion source."""

    file: StoredFile
    rows: int | None = None
    nulls: dict[str, Any] = field(default_factory=dict)
    lower: dict[str, Any] | None = None
    upper: dict[str, Any] | None = None
    deletes: DataFile | None = None
    # Transient metadata from validated snapshots (not serialized).
    geometry: dict[int, str] | None = field(default=None, compare=False)
    vector: bytes | None = field(default=None, compare=False)

    def row_count(self) -> int:
        if self.rows is None:
            raise FdlError(f"{self.file.path} has no row count")
        return self.rows

    def to_dict(self) -> dict[str, Any]:
        out = self.file.to_dict()
        if self.rows is not None:
            out["rows"] = self.rows
        if self.nulls:
            out["nulls"] = dict(self.nulls)
        if self.lower is not None:
            out["lower"] = self.lower
        if self.upper is not None:
            out["upper"] = self.upper
        if self.deletes is not None:
            out["deletes"] = self.deletes.to_dict()
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> DataFile:
        deletes_raw = data.get("deletes")
        if deletes_raw is not None and not isinstance(deletes_raw, dict):
            raise FdlError(f"invalid deletes entry: {deletes_raw!r}")
        return cls(
            file=StoredFile.from_dict(data),
            rows=int(data["rows"]) if data.get("rows") is not None else None,
            nulls=dict(data.get("nulls") or {}),
            lower=data.get("lower"),
            upper=data.get("upper"),
            deletes=cls.from_dict(deletes_raw) if isinstance(deletes_raw, dict) else None,
        )


Tables = dict[str, list[DataFile]]
Published = tuple[str, "Snapshot"]


@dataclass
class Snapshot:
    """In-memory commit snapshot: JSON descriptor + normalized Iceberg table scans."""

    descriptor: dict[str, Any]
    tables: Tables = field(default_factory=dict)
    # Validated remote Iceberg documents. Never serialized with the descriptor.
    catalog: dict[str, dict[str, Any]] = field(default_factory=dict, compare=False, repr=False)

    def __getitem__(self, key: str) -> Any:
        return self.descriptor[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.descriptor[key] = value

    def __contains__(self, key: str) -> bool:
        return key in self.descriptor

    def get(self, key: str, default: Any = None) -> Any:
        return self.descriptor.get(key, default)


def scan(tables_map: Tables, name: str) -> list[DataFile]:
    if name not in tables_map:
        raise FdlError(f"missing Iceberg scan for {name}")
    return tables_map[name]


def unchanged(a: Tables, b: Tables, name: str) -> bool:
    if name not in a or name not in b:
        return False
    la, lb = a[name], b[name]
    if len(la) != len(lb):
        return False
    return all(
        fa.file == fb.file and fa.rows == fb.rows and fa.deletes == fb.deletes
        for fa, fb in zip(la, lb)
    )


def qualified(name: str) -> str:
    return name if "." in name else f"main.{name}"


def dataset_id(obj: dict[str, Any]) -> str | None:
    val = obj.get("id")
    return val if isinstance(val, str) else None


def primary_key(resource: dict[str, Any]) -> Any:
    schema = resource.get("schema")
    if isinstance(schema, dict):
        return schema.get("primaryKey")
    return None


def is_hidden(obj: dict[str, Any]) -> bool:
    return obj.get(HIDDEN) is True


def default_language(manifest: dict[str, Any]) -> str:
    langs = manifest.get("languages")
    if isinstance(langs, list) and langs and isinstance(langs[0], str):
        return langs[0]
    return "und"


def parse_manifest(data: bytes) -> dict[str, Any]:
    """Parse JSON bytes and normalize any legacy manifest into canonical FDL 2.0 form."""
    try:
        obj = json.loads(data.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid manifest JSON: {exc}") from exc
    if not isinstance(obj, dict):
        raise FdlError("manifest must be a JSON object")
    return normalize_manifest(obj)


def _assign_role(field_obj: dict[str, Any]) -> None:
    dimension = field_obj.pop("fdl:dimension", None)
    if ROLE in field_obj:
        return
    if ENTITY in field_obj:
        field_obj[ROLE] = "entity"
    elif dimension == "categorical":
        field_obj[ROLE] = "category"
    elif dimension == "time" or "fdl:granularity" in field_obj:
        field_obj[ROLE] = "time"


def _rename_key(obj: dict[str, Any], src: str, dst: str) -> None:
    if src in obj:
        val = obj.pop(src)
        if dst not in obj:
            obj[dst] = val


def _split_multilingual_legacy(obj: dict[str, Any], default_lang: str, keywords_key: str) -> None:
    translations: dict[str, dict[str, Any]] = {}
    existing = obj.pop(TRANSLATIONS, None)
    if isinstance(existing, dict):
        for lang, fields in existing.items():
            if isinstance(fields, dict):
                translations[lang] = dict(fields)
    for src, dst, trans_key in (
        ("title", "title", "title"),
        ("description", "description", "description"),
        ("keywords", keywords_key, "keywords"),
        ("synonyms", "fdl:synonyms", "synonyms"),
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


def _normalize_legacy_licenses(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    out: list[Any] = []
    for entry in value:
        if isinstance(entry, str):
            out.append({"name": entry})
        elif isinstance(entry, dict):
            item = dict(entry)
            _rename_key(item, "id", "name")
            _rename_key(item, "url", "path")
            _rename_key(item, "commercial_use", "fdl:commercialUse")
            _rename_key(item, "share_alike", "fdl:shareAlike")
            _rename_key(item, "attribution_required", "fdl:attributionRequired")
            out.append(item)
        else:
            out.append(entry)
    return out


def _normalize_legacy_sources(value: Any) -> Any:
    if not isinstance(value, list):
        return value
    out: list[Any] = []
    for entry in value:
        if isinstance(entry, dict):
            item = dict(entry)
            _rename_key(item, "id", "fdl:id")
            _rename_key(item, "url", "path")
            out.append(item)
        else:
            out.append(entry)
    return out


def normalize_manifest(obj: dict[str, Any]) -> dict[str, Any]:
    """Normalize a parsed commit manifest dict into canonical FDL 2.0 form."""
    if WITHDRAWN in obj and "resources" not in obj:
        return obj
    # Normalize old pins in memory, never change the bytes used for verification.
    for resource in obj.get("resources") or []:
        if isinstance(resource, dict) and "fdl:dependencies" in resource:
            resource.setdefault(DEPENDENCIES, resource.pop("fdl:dependencies"))
    for key in ("fdl:dependencies", "fdl:upstreams", "fdl:definitions"):
        for item in obj.pop(key, None) or []:
            if not isinstance(item, dict):
                raise FdlError(f"invalid dependency in {key}")
            for field in ("id", "version", "commit"):
                old = item.pop("fdl:" + field, None)
                if old is not None:
                    item.setdefault(field, old)
            item.pop("entities", None)
            entries = obj.setdefault(DEPENDENCIES, [])
            if item not in entries:
                entries.append(item)
    if obj.get("$schema") == MANIFEST_SCHEMA:
        for res in obj.get("resources") or []:
            if isinstance(res, dict):
                schema = res.get("schema")
                if isinstance(schema, dict):
                    for fld in schema.get("fields") or []:
                        if isinstance(fld, dict):
                            _assign_role(fld)
        return obj

    obj["$schema"] = MANIFEST_SCHEMA
    old_id = obj.pop("fdl:id", None)
    if "id" not in obj and old_id is not None:
        obj["id"] = old_id

    for res in obj.get("resources") or []:
        if isinstance(res, dict) and ("fdl:files" in res or "schema" in res):
            res["type"] = "table"

    explicit_lang = obj.pop("language", None)
    if not isinstance(explicit_lang, str):
        explicit_lang = None

    if isinstance(obj.get("languages"), list):
        langs_list = obj["languages"]
        first = langs_list[0] if langs_list else None
        default_lang = first if isinstance(first, str) else "und"
    else:
        all_tags: set[str] = set()
        has_und = False
        doc_langs: list[str] = []

        def _scan_obj(val: Any) -> None:
            nonlocal has_und
            if not isinstance(val, dict):
                return
            for key in ("title", "description", "topics", "keywords", KEYWORDS, "synonyms", "fdl:synonyms"):
                sub = val.get(key)
                if isinstance(sub, dict):
                    for tag in sub:
                        if tag == "und":
                            has_und = True
                        else:
                            all_tags.add(tag)

        _scan_obj(obj)
        for key in ("entities", ENTITIES):
            for e in obj.get(key) or []:
                _scan_obj(e)
        for s in obj.get(SCHEMAS) or []:
            _scan_obj(s)
        for r in obj.get("resources") or []:
            if isinstance(r, dict) and is_document(r):
                lang = r.get(LANGUAGE)
                if isinstance(lang, str):
                    doc_langs.append(lang)
                continue
            _scan_obj(r)
            if isinstance(r, dict) and isinstance(r.get("schema"), dict):
                for f in r["schema"].get("fields") or []:
                    _scan_obj(f)
        all_tags.update(doc_langs)
        sorted_tags = sorted(all_tags)
        if explicit_lang is not None:
            langs = [explicit_lang] + [t for t in sorted_tags if t != explicit_lang]
            default_lang = explicit_lang
            obj["languages"] = langs
        elif not sorted_tags:
            default_lang = "und"
        elif has_und:
            default_lang = "und"
            obj["languages"] = ["und", *sorted_tags]
        else:
            default_lang = sorted_tags[0]
            obj["languages"] = sorted_tags

    if "keywords" not in obj:
        _rename_key(obj, "topics", "keywords")
    else:
        obj.pop("topics", None)
    _split_multilingual_legacy(obj, default_lang, "keywords")
    _rename_key(obj, "repository", "fdl:repository")
    _rename_key(obj, "update_frequency", "fdl:updateFrequency")
    _rename_key(obj, "temporal_coverage", "fdl:temporalCoverage")
    _rename_key(obj, "spatial_coverage", "fdl:spatialCoverage")
    _rename_key(obj, "annotations", "fdl:annotations")
    if "licenses" in obj:
        obj["licenses"] = _normalize_legacy_licenses(obj.pop("licenses"))
    if "sources" in obj:
        obj["sources"] = _normalize_legacy_sources(obj.pop("sources"))
    if "contributors" in obj:
        obj["contributors"] = _normalize_legacy_sources(obj.pop("contributors"))
    if ENTITIES not in obj:
        _rename_key(obj, "entities", ENTITIES)
    else:
        obj.pop("entities", None)
    for entity in obj.get(ENTITIES) or []:
        if isinstance(entity, dict):
            if "keywords" not in entity and KEYWORDS not in entity:
                _rename_key(entity, "topics", "keywords")
            _split_multilingual_legacy(entity, default_lang, KEYWORDS)
            _rename_key(entity, "former_names", "fdl:formerNames")
            reg = entity.get("register")
            if isinstance(reg, dict) and isinstance(reg.get("table"), str):
                reg["table"] = qualified(reg["table"])

    for schema_obj in obj.get(SCHEMAS) or []:
        if isinstance(schema_obj, dict):
            if "keywords" not in schema_obj and KEYWORDS not in schema_obj:
                _rename_key(schema_obj, "topics", "keywords")
            _split_multilingual_legacy(schema_obj, default_lang, KEYWORDS)
            _rename_key(schema_obj, "hidden", HIDDEN)
            _rename_key(schema_obj, "annotations", "fdl:annotations")

    for res in obj.get("resources") or []:
        if not isinstance(res, dict) or is_document(res):
            continue
        if isinstance(res.get("name"), str):
            res["name"] = qualified(res["name"])
        res["format"] = "parquet"
        res["mediatype"] = "application/vnd.apache.parquet"
        if "keywords" not in res and KEYWORDS not in res:
            _rename_key(res, "topics", "keywords")
        _split_multilingual_legacy(res, default_lang, KEYWORDS)
        if "licenses" in res:
            res["licenses"] = _normalize_legacy_licenses(res.pop("licenses"))
        if "sources" in res:
            res["sources"] = _normalize_legacy_sources(res.pop("sources"))
        _rename_key(res, "temporal_coverage", "fdl:temporalCoverage")
        _rename_key(res, "spatial_coverage", "fdl:spatialCoverage")
        _rename_key(res, "relations", RELATIONS)
        _rename_key(res, "metrics", "fdl:metrics")
        for m in res.get("fdl:metrics") or []:
            if isinstance(m, dict) and isinstance(m.get("description"), dict):
                desc = m["description"]
                text = desc.get(default_lang) or next(iter(desc.values()), None)
                if isinstance(text, str) and text:
                    m["description"] = text
                else:
                    m.pop("description", None)
        _rename_key(res, "annotations", "fdl:annotations")
        _rename_key(res, "source_path", SOURCE_PATH)
        hid = (res.pop("hidden", None) is True) or (res.get(HIDDEN) is True)
        res.pop(HIDDEN, None)
        if hid:
            res[HIDDEN] = True
        if DEPENDENCIES not in res:
            _rename_key(res, "fdl:upstreams", DEPENDENCIES)
        else:
            res.pop("fdl:upstreams", None)
        if isinstance(res.get(DEPENDS_ON), list):
            res[DEPENDS_ON] = [qualified(d) if isinstance(d, str) else d for d in res[DEPENDS_ON]]
        legacy_pk = res.pop("primary_key", None)
        field_types: dict[str, str] = {}
        schema = res.get("schema")
        if isinstance(schema, dict):
            if legacy_pk is not None and "primaryKey" not in schema:
                schema["primaryKey"] = legacy_pk
            for fk in schema.get("foreignKeys") or []:
                if isinstance(fk, dict) and isinstance(fk.get("reference"), dict):
                    rf = fk["reference"]
                    if isinstance(rf.get("resource"), str):
                        rf["resource"] = qualified(rf["resource"])
            for f in schema.get("fields") or []:
                if isinstance(f, dict):
                    if "keywords" not in f and KEYWORDS not in f:
                        _rename_key(f, "topics", "keywords")
                    _split_multilingual_legacy(f, default_lang, KEYWORDS)
                    _rename_key(f, "entity", ENTITY)
                    _rename_key(f, "dimension", "fdl:dimension")
                    _rename_key(f, "granularity", "fdl:granularity")
                    _assign_role(f)
                    _rename_key(f, "asset", ASSET_FIELD)
                    _rename_key(f, "annotations", "fdl:annotations")
                    fid = f.get("fdl:id")
                    ftype = f.get("fdl:type")
                    if isinstance(fid, int) and isinstance(ftype, str):
                        field_types[str(fid)] = ftype
        if isinstance(res.get("fdl:files"), list):
            from fdl import bounds as bounds_mod

            for file_obj in res["fdl:files"]:
                if not isinstance(file_obj, dict):
                    continue
                for bound_key, is_upper in (("lower", False), ("upper", True)):
                    bmap = file_obj.get(bound_key)
                    if not isinstance(bmap, dict):
                        continue
                    normalized_b: dict[str, str] = {}
                    for col_id, raw in bmap.items():
                        if not isinstance(raw, str):
                            continue
                        ftype = field_types.get(col_id)
                        if ftype is not None:
                            canon = bounds_mod.normalize(ftype, raw, is_upper)
                            if canon is not None:
                                normalized_b[col_id] = canon
                        else:
                            normalized_b[col_id] = raw
                    if normalized_b:
                        file_obj[bound_key] = normalized_b
                    else:
                        file_obj.pop(bound_key, None)

    return obj


def _resources(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    res = manifest.get("resources")
    if not isinstance(res, list):
        raise FdlError("manifest has no resources")
    out: list[dict[str, Any]] = []
    for item in res:
        if not isinstance(item, dict):
            raise FdlError("resource must be an object")
        out.append(item)
    return out


def is_document(resource: dict[str, Any]) -> bool:
    return resource.get("type") != "table"


def is_table(resource: dict[str, Any]) -> bool:
    return resource.get("type") == "table"


def is_asset(resource: dict[str, Any]) -> bool:
    return resource.get(ROLE) == ASSET


def tables(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in _resources(manifest) if not is_document(r)]


def documents(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in _resources(manifest) if is_document(r)]


def assets(manifest: dict[str, Any]) -> list[dict[str, Any]]:
    return [r for r in documents(manifest) if is_asset(r)]


def paths(resource: dict[str, Any]) -> list[str]:
    raw = resource.get("path")
    if isinstance(raw, str):
        items = [raw]
    elif isinstance(raw, list) and all(isinstance(p, str) for p in raw):
        items = list(raw)
    else:
        raise FdlError(f"resource {resource.get('name')!r} has no path")
    for p in items:
        if not inside(p):
            raise FdlError(f"path {p!r} must be relative to the dataset root")
    return items


def table_files(scans: Tables, resource: dict[str, Any]) -> list[StoredFile]:
    name = resource.get("name")
    if not isinstance(name, str):
        raise FdlError("missing table name")
    out: list[StoredFile] = []
    for df in scan(scans, name):
        out.append(df.file)
        if df.deletes is not None:
            out.append(df.deletes.file)
    prof = resource.get(PROFILE)
    if prof is not None:
        out.append(StoredFile.from_dict(prof))
    return out


def document_files(manifest: dict[str, Any]) -> list[StoredFile]:
    return [StoredFile.from_dict(d) for d in documents(manifest)]


def catalog_file(manifest: dict[str, Any]) -> StoredFile | None:
    kept = manifest.get(KEPT)
    return StoredFile.from_dict(kept) if kept is not None else None


def all_files(snapshot: Snapshot) -> list[StoredFile]:
    out = document_files(snapshot.descriptor)
    for tbl in tables(snapshot.descriptor):
        out.extend(table_files(snapshot.tables, tbl))
    cat = catalog_file(snapshot.descriptor)
    if cat is not None:
        out.append(cat)
    return out


def hashes(snapshot: Snapshot) -> dict[str, str]:
    return {f.path: f.hash for f in all_files(snapshot) if f.hash is not None}


def all_paths(snapshot: Snapshot) -> set[str]:
    return {f.path for f in all_files(snapshot)}


def manifest_name(commit_id: str) -> str:
    return f"datapackage-{commit_id}.json"


def legacy_manifest_name(commit_id: str) -> str:
    return f"commits/{commit_id}.json"


def catalog_dir(commit_id: str) -> str:
    return f"catalog/{commit_id}/"


def commit_ms(commit_id: str) -> int:
    try:
        u = parse_uuid(commit_id)
    except ValueError as exc:
        raise FdlError(f"invalid commit ID {commit_id!r}: {exc}") from exc
    if u.version != 7:
        raise FdlError("expected a UUIDv7 commit ID")
    return u.int >> 80


def now_rfc3339() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

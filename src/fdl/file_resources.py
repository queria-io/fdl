"""Named, opaque files share document storage, but not guide processing."""

from __future__ import annotations

from pathlib import Path
import re
from typing import Any

from fdl.errors import FdlError
from fdl.manifest import SOURCE_PATH

INDEX_TABLE = "fdl.resources"
INDEX_COLUMNS = {
    "name": "VARCHAR",
    "path": "VARCHAR",
    "mediatype": "VARCHAR",
    "bytes": "BIGINT",
    "hash": "VARCHAR",
}

_OPTIONAL = ("title", "description", "format", "mediatype")
_DEVICE = re.compile(r"con|prn|aux|nul|conin\$|conout\$|(?:com|lpt)[1-9¹²³]", re.IGNORECASE)
_RESERVED = {"datapackage.json", "fdl-lock.json", "readme.md", "tables"}


def source_path(value: object) -> Path:
    """Require a portable, canonical relative path, including on restore."""
    if not isinstance(value, str) or not value:
        raise FdlError("expected a non-empty resource path")
    parts = value.split("/")
    if (
        parts[0].casefold() in _RESERVED
        or re.search(r'[\\:*?"<>|\x00-\x1f]', value)
        or any(
            not p or p.startswith(".") or p.endswith((" ", "."))
            or _DEVICE.fullmatch(p.split(".", 1)[0].rstrip())
            for p in parts
        )
    ):
        raise FdlError(f"unsafe resource path: {value!r}")
    return Path(*parts)


def declaration(resource: dict[str, Any]) -> dict[str, Any]:
    from fdl.documents import mediatype

    path = source_path(resource.get(SOURCE_PATH))
    defaults = {"format": _format(path), "mediatype": mediatype(path)}
    return {
        "name": resource["name"],
        "path": path.as_posix(),
        **{k: resource[k] for k in _OPTIONAL if k in resource and resource[k] != defaults.get(k)},
    }


def _format(path: Path) -> str:
    ext = path.suffix[1:].lower()
    return "yaml" if ext == "yml" else ext


def metadata(item: dict[str, Any]) -> dict[str, Any]:
    """Keep deployment paths out of the source and source paths out of storage keys."""
    name = item.get("name")
    if not isinstance(name, str) or not re.fullmatch(r"[a-z0-9_][a-z0-9_.-]*", name):
        raise FdlError(f"invalid file resource name: {name!r}")
    extra = item.keys() - {"name", "path", *_OPTIONAL}
    if extra:
        raise FdlError(f"unexpected file resource properties: {sorted(extra)}")
    path = source_path(item.get("path"))
    result = {"name": name, SOURCE_PATH: path.as_posix()}
    if fmt := _format(path):
        result["format"] = fmt
    for key in _OPTIONAL:
        if key in item:
            if not isinstance(item[key], str) or not item[key].strip():
                raise FdlError(f"expected non-empty {key} for resource {name}")
            result[key] = item[key]
    return result


def is_file(item: object) -> bool:
    return isinstance(item, dict) and "path" in item and "type" not in item and "schema" not in item


def split(root: Path, dataset: dict[str, Any]) -> list[dict[str, Any]]:
    """Remove file declarations before DuckLake merges tables and resolves schemas."""
    resources = dataset.get("resources")
    if not isinstance(resources, list):
        return []
    tables, files = [], []
    for item in resources:
        if not is_file(item):
            tables.append(item)
            continue
        info = metadata(item)
        path = root
        for part in Path(info[SOURCE_PATH]).parts:
            path /= part
            if path.is_symlink():
                raise FdlError(f"symbolic link in resource path: {path}")
        if not path.is_file():
            raise FdlError(f"missing file resource: {info[SOURCE_PATH]}")
        files.append(info)
    dataset["resources"] = tables
    return files

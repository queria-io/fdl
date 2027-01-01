"""Documents in commits: guides, images and other files for people to read.

Each is a resource of the manifest with a `path`, stored under the hash of
its content. FDL carries them and leaves it to readers how to show them.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fdl.descriptions.documents import Document
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.manifest import ABOUT, LANGUAGE, LINKS, ROLE, TRANSLATION_OF
from fdl.project import STATE_DIR, Project

_MEDIATYPES: dict[str, str] = {
    "md": "text/markdown",
    "txt": "text/plain",
    "csv": "text/csv",
    "html": "text/html",
    "json": "application/json",
    "pdf": "application/pdf",
    "png": "image/png",
    "jpg": "image/jpeg",
    "jpeg": "image/jpeg",
    "gif": "image/gif",
    "webp": "image/webp",
    "svg": "image/svg+xml",
    "xml": "application/xml",
    "yaml": "application/yaml",
    "yml": "application/yaml",
    "jsonld": "application/ld+json",
    "geojson": "application/geo+json",
    "sql": "application/sql",
    "zip": "application/zip",
    "pmtiles": "application/vnd.pmtiles",
}


def local(project: Project, path: str) -> Path:
    """Where a document is kept on the author's machine until it is pushed."""
    return project.root / STATE_DIR / path


def store(project: Project, documents: list[Document]) -> list[dict[str, Any]]:
    """Copy the documents and return their resources."""
    resources = [_store_one(project, doc) for doc in documents]
    # As `restore` orders them.
    resources.sort(key=lambda r: r.get("name", ""))
    return resources


def _name(path: Path) -> str:
    """The path in the dataset, with slashes."""
    return "/".join(path.parts)


def _store_one(project: Project, document: Document) -> dict[str, Any]:
    file = project.root / document.path
    if document.body is not None:
        raw_bytes = document.body.encode("utf-8")
    else:
        try:
            raw_bytes = file.read_bytes()
        except OSError as exc:
            raise FdlError(f"cannot read {file}: {exc}") from exc

    digest = sha256_bytes(raw_bytes)
    path = f"assets/{digest}"
    copy_path = local(project, path)
    copy_path.parent.mkdir(parents=True, exist_ok=True)
    copy_path.write_bytes(raw_bytes)

    resource: dict[str, Any] = {
        "name": _name(document.path),
        "path": path,
        "bytes": len(raw_bytes),
        "hash": f"sha256:{digest}",
    }
    mt = mediatype(document.path)
    if mt is not None:
        resource["mediatype"] = mt
    if document.resource:
        resource.update(document.resource)
    if document.about:
        resource[ABOUT] = list(document.about)
    if document.role is not None:
        resource[ROLE] = document.role
    if document.translation is not None:
        of, language = document.translation
        resource[TRANSLATION_OF] = _name(of)
        resource[LANGUAGE] = language
    if document.links:
        resource[LINKS] = sorted(_name(p) for p in document.links)
    return resource


def mediatype(path: Path) -> str | None:
    """Return the MIME type for a file based on its extension, or None."""
    ext = path.suffix.lstrip(".").lower()
    if not ext:
        return None
    return _MEDIATYPES.get(ext)

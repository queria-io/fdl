"""`fdl export`: standalone normalized FDL metadata JSON and static bundle export."""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import shutil
import tempfile
from typing import Any

from fdl.disk import sha256_bytes, slashed, write_json
from fdl.documents import mediatype
from fdl.errors import FdlError
from fdl.manifest import (
    ABOUT,
    KEPT,
    LANGUAGE,
    LINKS,
    MANIFEST_SCHEMA,
    ROLE,
    TRANSLATION_OF,
    documents,
    is_table,
    omit_physical_schema,
)
from fdl.project import SOURCE, Project
from fdl.read import Dataset


@dataclass
class Options:
    """Options for `fdl export`."""

    output: Path | None = None
    out_dir: Path | None = None
    meta_only: bool = False
    to: str | None = None
    from_url: str | None = None
    version: str | None = None


def export(directory: Path, opts: Options) -> str | None:
    """Export normalized FDL metadata JSON to stdout (returned str), `-o FILE`, or `--out-dir DIR`."""
    if opts.from_url is not None or opts.to is not None:
        return _export_published(directory, opts)
    if opts.version is not None:
        raise FdlError("export VERSION requires --from URL or --to HOST")

    from fdl import descriptions

    proj = Project.open(directory)
    checked = (
        descriptions.load_meta_only(proj)
        if opts.meta_only
        else descriptions.read(proj, None)
    )
    docs = list(checked.documents)
    manifest = checked.manifest()
    for res in manifest.get("resources") or []:
        if isinstance(res, dict) and is_table(res):
            res.pop("path", None)
            omit_physical_schema(res)
    manifest["$schema"] = MANIFEST_SCHEMA

    if opts.out_dir is not None:
        stage = _prepare_staging_dir(opts.out_dir)
        try:
            doc_resources = _write_bundle_documents(proj, docs, stage)
            resources = manifest.setdefault("resources", [])
            if not isinstance(resources, list):
                raise FdlError("manifest has no resources array")
            resources.extend(doc_resources)
            write_json(stage / SOURCE, manifest)
            _commit_staging_dir(stage, opts.out_dir)
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        return None

    doc_resources = _workspace_documents(proj, docs)
    resources = manifest.setdefault("resources", [])
    if not isinstance(resources, list):
        raise FdlError("manifest has no resources array")
    resources.extend(doc_resources)
    return _emit_json(manifest, opts.output)


def _export_published(directory: Path, opts: Options) -> str | None:
    dataset = Dataset.open(directory, to=opts.to, from_url=opts.from_url)
    version = opts.version if opts.version is not None else "latest"
    manifest = dataset.manifest(version)
    manifest.pop(KEPT, None)
    for res in manifest.get("resources") or []:
        if isinstance(res, dict) and is_table(res):
            res.pop("path", None)
            res.pop("fdl:files", None)
            omit_physical_schema(res)

    if opts.out_dir is not None:
        stage = _prepare_staging_dir(opts.out_dir)
        try:
            for doc in documents(manifest):
                rel = doc.get("path")
                if not isinstance(rel, str):
                    raise FdlError('published document resource is missing "path"')
                expected_hex = validate_asset_path(rel)
                expected_hash = doc.get("hash")
                if not isinstance(expected_hash, str):
                    raise FdlError(f'published document {rel!r} is missing "hash"')
                if expected_hash != f"sha256:{expected_hex}":
                    raise FdlError(
                        f"published document {rel!r} hash {expected_hash!r} does not match path"
                    )
                data = dataset.find(rel)
                if data is None:
                    raise FdlError(f"missing published document {rel}")
                actual_hex = sha256_bytes(data)
                if actual_hex != expected_hex:
                    raise FdlError(
                        f"published document {rel} SHA-256 mismatch "
                        f"(expected {expected_hex}, got {actual_hex})"
                    )
                dest = stage / rel
                dest.parent.mkdir(parents=True, exist_ok=True)
                dest.write_bytes(data)
            write_json(stage / SOURCE, manifest)
            _commit_staging_dir(stage, opts.out_dir)
        except Exception:
            shutil.rmtree(stage, ignore_errors=True)
            raise
        return None

    return _emit_json(manifest, opts.output)


def validate_asset_path(rel: str) -> str:
    """Validate that a published document/asset path is strictly `assets/<64-lowercase-hex>`."""
    if not rel.startswith("assets/"):
        raise FdlError(f"invalid asset path {rel!r}: expected assets/<sha256>")
    hex_part = rel[len("assets/") :]
    if len(hex_part) != 64 or not all(c in "0123456789abcdef" for c in hex_part):
        raise FdlError(f"invalid asset path {rel!r}: expected 64 lowercase hex digits")
    return hex_part


def _prepare_staging_dir(out_dir: Path) -> Path:
    """Refuse to overwrite a non-empty existing directory; return a sibling temp dir."""
    if out_dir.exists():
        if not out_dir.is_dir():
            raise FdlError(f"output path {out_dir} already exists and is not a directory")
        if any(out_dir.iterdir()):
            raise FdlError(f"output directory {out_dir} already exists and is not empty")
    parent = out_dir.parent if str(out_dir.parent) else Path(".")
    parent.mkdir(parents=True, exist_ok=True)
    try:
        return Path(tempfile.mkdtemp(dir=parent, prefix=".fdl-export-"))
    except OSError as exc:
        raise FdlError(f"cannot create staging directory in {parent}: {exc}") from exc


def _commit_staging_dir(stage: Path, out_dir: Path) -> None:
    if out_dir.exists():
        try:
            out_dir.rmdir()
        except OSError as exc:
            raise FdlError(
                f"output directory {out_dir} is no longer empty or cannot be replaced: {exc}"
            ) from exc
    try:
        os.rename(stage, out_dir)
    except OSError as exc:
        shutil.rmtree(stage, ignore_errors=True)
        raise FdlError(f"cannot move exported bundle to {out_dir}: {exc}") from exc


def _emit_json(value: dict[str, Any], output: Path | None) -> str | None:
    if output is not None:
        write_json(output, value)
        return None
    return json.dumps(value, indent=2, ensure_ascii=False)


def _doc_bytes(proj: Project, doc: Any) -> bytes:
    if getattr(doc, "body", None) is not None:
        return str(doc.body).encode("utf-8")
    file_path = proj.root / doc.path
    try:
        return file_path.read_bytes()
    except OSError as exc:
        raise FdlError(f"cannot read {file_path}: {exc}") from exc


def _doc_resource(doc: Any, rel_path: str, data: bytes) -> dict[str, Any]:
    digest = sha256_bytes(data)
    doc_path = Path(doc.path)
    resource: dict[str, Any] = {
        "name": slashed(doc_path),
        "path": rel_path,
        "bytes": len(data),
        "hash": f"sha256:{digest}",
    }
    mt = mediatype(doc_path)
    if mt is not None:
        resource["mediatype"] = mt
    if getattr(doc, "resource", None):
        resource.update(doc.resource)
    about = getattr(doc, "about", None)
    if about:
        resource[ABOUT] = list(about)
    role = getattr(doc, "role", None)
    if role is not None:
        resource[ROLE] = role
    translation = getattr(doc, "translation", None)
    if translation is not None:
        of_path, lang = translation
        resource[TRANSLATION_OF] = slashed(of_path)
        resource[LANGUAGE] = lang
    links = getattr(doc, "links", None)
    if links:
        resource[LINKS] = sorted(slashed(p) for p in links)
    return resource


def _workspace_documents(proj: Project, docs: list[Any]) -> list[dict[str, Any]]:
    out = [
        _doc_resource(doc, slashed(doc.path), _doc_bytes(proj, doc))
        for doc in docs
    ]
    out.sort(key=lambda r: str(r.get("name", "")))
    return out


def _write_bundle_documents(proj: Project, docs: list[Any], out_dir: Path) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for doc in docs:
        data = _doc_bytes(proj, doc)
        digest = sha256_bytes(data)
        rel = f"assets/{digest}"
        dest = out_dir / rel
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        out.append(_doc_resource(doc, rel, data))
    out.sort(key=lambda r: str(r.get("name", "")))
    return out

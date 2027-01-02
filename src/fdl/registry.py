"""Expand package names once, before normal URL-based resolution."""

from __future__ import annotations

import os
import re

from fdl.errors import FdlError
from fdl.http_auth import validate_url

DEFAULT_REGISTRY = "https://data.queria.io/datasets/"
_PART = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
_PACKAGE = re.compile(rf"{_PART}/{_PART}")


def resolve(source: str, registry: str | None) -> str:
    """Never interpret an explicit URL as a name or fall back to another host."""
    if "://" in source:
        if registry is not None:
            raise FdlError("--registry requires a package name, not a URL")
        return validate_url(source, "source")
    if not _PACKAGE.fullmatch(source):
        raise FdlError("expected OWNER/DATASET or a URL (must start with https://, http:// or file://)")
    base = os.environ.get("FDL_REGISTRY", DEFAULT_REGISTRY) if registry is None else registry
    if not base:
        raise FdlError("--registry or FDL_REGISTRY cannot be empty")
    root = validate_url(base, "registry")
    return root + source + "/"


def dependency(
    alias: str | None, source: str, version: str | None, registry: str | None
) -> tuple[str, str, str | None]:
    if "://" in source:
        if alias is None:
            raise FdlError("use 'fdl install URL --name NAME' for a direct URL")
        return alias, resolve(source, registry), version

    name, sep, suffix = source.partition("@")
    url = resolve(name, registry)
    if sep:
        if version is not None:
            raise FdlError("choose either @REQ or --version")
        if not suffix or "@" in suffix:
            raise FdlError("expected one version or range after @")
        # CLI shorthand only. Persist a portable, complete requirement.
        version = suffix + ".0.0" if re.fullmatch(r"\^[1-9][0-9]*", suffix) else suffix
    if alias is None:
        alias = re.sub(r"[^a-z0-9_]", "_", name.split("/")[1].lower())
        if alias[0].isdigit():
            alias = "_" + alias
        if alias.endswith(("_version", "_manifest", "_token")):
            alias += "_data"
    return alias, url, version

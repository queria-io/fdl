"""Expand package names once, before normal URL-based resolution."""

from __future__ import annotations

import os
import re
from urllib.parse import urlsplit

from fdl.errors import FdlError
from fdl.semver import Version
from fdl.upstream import validate_url

DEFAULT_REGISTRY = "https://data.queria.io/datasets/"
_PART = r"[A-Za-z0-9_][A-Za-z0-9_.-]*"
_PACKAGE = re.compile(rf"{_PART}/{_PART}")


def resolve(source: str, registry: str | None) -> str:
    """Never interpret an explicit URL as a name or fall back to another host."""
    if "://" in source:
        if registry is not None:
            raise FdlError("--registry requires a package name, not a URL")
        return source
    if not _PACKAGE.fullmatch(source):
        raise FdlError("expected OWNER/DATASET or a URL (must start with https://, http:// or file://)")
    base = os.environ.get("FDL_REGISTRY", DEFAULT_REGISTRY) if registry is None else registry
    if not base:
        raise FdlError("--registry or FDL_REGISTRY cannot be empty")
    root = validate_url(base, "registry")
    try:
        parts = urlsplit(root)
        if parts.scheme == "file":
            if parts.netloc or not parts.path.startswith("/"):
                raise ValueError
        elif not parts.hostname or parts.port == 0:
            raise ValueError
        if "\\" in root:
            raise ValueError
    except ValueError as exc:
        raise FdlError("invalid registry base URL") from exc
    return root + source + "/"


def dependency(
    alias: str | None, source: str, version: str | None, registry: str | None
) -> tuple[str, str, str | None]:
    if "://" in source:
        if alias is None:
            raise FdlError("use 'fdl dep add NAME URL' for a direct URL")
        return alias, resolve(source, registry), version

    name, sep, suffix = source.partition("@")
    url = resolve(name, registry)
    if sep:
        if version is not None:
            raise FdlError("choose either @REQ or --version")
        if not suffix or "@" in suffix:
            raise FdlError("expected one version or range after @")
        if suffix != "latest":
            # A complete release after @ is exact. Bare --version keeps its range semantics.
            try:
                Version.parse(suffix)
            except ValueError:
                version = suffix
            else:
                version = "=" + suffix
    return alias or name.split("/")[1], url, version

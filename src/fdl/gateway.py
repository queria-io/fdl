"""Token-authenticated, path-style S3 at the public dataset URL."""

from __future__ import annotations

import os
import re
from typing import Any
from urllib.parse import urlsplit

from fdl import http_auth, registry
from fdl.errors import FdlError


def location(url: str) -> tuple[str, str, str]:
    normalized = http_auth.validate_url(url, "gateway")
    if not http_auth.is_transport_safe(normalized):
        raise FdlError("a gateway requires HTTPS (or HTTP on localhost)")
    parts = urlsplit(normalized)
    if not re.fullmatch(r"/[a-z0-9][a-z0-9.-]*/(?:[A-Za-z0-9_][A-Za-z0-9_.-]*/){2,}", parts.path):
        raise FdlError("expected a gateway URL ending in /BUCKET/OWNER/DATASET/")
    bucket, prefix = parts.path.strip("/").split("/", 1)
    return f"{parts.scheme}://{parts.netloc}", bucket, prefix


def authorize(url: str):
    """Scope the environment token to the selected registry, even for local config."""
    base = os.environ.get("FDL_REGISTRY", registry.DEFAULT_REGISTRY)
    root = http_auth.validate_url(base, "registry")
    auth, _ = http_auth._resolve_with_prefix(
        url, url, http_auth.Scope.from_host(),
        allow_env=http_auth.match_prefix(url, root) is not None,
    )
    token = auth.token
    if not token or not re.fullmatch(r"[!-~]+", token):
        raise FdlError(
            "gateway requires a token or credential_process in credentials.toml "
            "or FDL_TOKEN for the selected registry"
        )

    def attach(request: Any, **_: Any) -> None:
        # Check the final URL on every attempt, including SDK retries/redirects.
        if not request.url.startswith(url) or http_auth.match_prefix(request.url, url) is None:
            raise FdlError("refusing gateway request outside the configured dataset")
        request.headers["x-amz-security-token"] = token

    return attach

"""JSON files, path validation, and hashes on this computer."""

from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
from typing import Any
from urllib.parse import unquote, urlparse

from fdl.errors import FdlError


def slashed(path: Path | str) -> str:
    """Return a path with '/' separators for SQL, URLs, and commits."""
    text = str(path)
    if os.name == "nt":
        if text.startswith("\\\\?\\"):
            text = text[4:]
        return text.replace("\\", "/")
    return text


def from_file_url(url: str) -> Path | None:
    """Return the local path named by a file:// URL, or None otherwise."""
    if not url.startswith("file://"):
        return None
    parsed = urlparse(url)
    if parsed.scheme != "file":
        return None
    # Handle file://localhost/path and file:///path and Windows file://C:/path
    raw_path = unquote(parsed.path)
    if parsed.netloc and parsed.netloc.lower() != "localhost":
        if os.name == "nt" and len(parsed.netloc) == 2 and parsed.netloc[1] == ":":
            raw_path = f"{parsed.netloc}{raw_path}"
        elif os.name == "nt":
            raw_path = f"//{parsed.netloc}{raw_path}"
        else:
            raw_path = f"/{parsed.netloc}{raw_path}"
    if os.name == "nt" and raw_path.startswith("/") and len(raw_path) >= 3 and raw_path[2] == ":":
        raw_path = raw_path[1:]
    return Path(raw_path)


def to_file_url(root: Path, path: str) -> str:
    """The file:// URI of a path in a folder.

    Only the folder is resolved: readers require every URI to stay under it, and a
    subfolder may be a link to another disk.
    """
    return (root.resolve() / path).as_uri()


def inside(path: str) -> bool:
    """Whether a dataset-relative path stays inside the folder it is joined to."""
    if path.startswith("/") or "://" in path:
        return False
    if any(part == ".." for part in path.split("/")):
        return False
    if os.name == "nt" and ("\\" in path or ":" in path):
        return False
    return True


def sha256_bytes(data: bytes) -> str:
    """Hex-encoded SHA-256 of bytes."""
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Hex-encoded SHA-256 of a file."""
    hasher = hashlib.sha256()
    try:
        with path.open("rb") as f:
            while True:
                chunk = f.read(1024 * 1024)
                if not chunk:
                    break
                hasher.update(chunk)
    except OSError as exc:
        raise FdlError(f"cannot open {path}: {exc}") from exc
    return hasher.hexdigest()


def read_object(path: Path) -> dict[str, Any]:
    """Read a JSON object from disk."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FdlError(f"cannot read {path}: {exc}") from exc
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise FdlError(f"invalid JSON in {path}: {exc}") from exc
    if not isinstance(value, dict):
        raise FdlError(f"{path} must contain a JSON object")
    return value


def write_json(path: Path, value: Any) -> None:
    """Write pretty-printed JSON atomically via a temporary file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".json.tmp")
    content = json.dumps(value, indent=2, ensure_ascii=False) + "\n"
    tmp.write_text(content, encoding="utf-8")
    os.replace(tmp, path)

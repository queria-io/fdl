"""SHA-256 object checksums recorded on S3 stores for content-addressed files."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import TYPE_CHECKING

from botocore.exceptions import ClientError

from fdl.errors import FdlError

if TYPE_CHECKING:
    from fdl.store import S3Store

LIMIT = 5 * 1024 * 1024 * 1024  # 5 GiB single PUT limit on S3


def named(key: str) -> str | None:
    """Return the hex SHA-256 embedded in `assets/<sha256>`, or None."""
    if not key.startswith("assets/"):
        return None
    digest = key[len("assets/") :]
    if len(digest) == 64 and all(c in "0123456789abcdef" for c in digest):
        return digest
    return None


def recorded(store: S3Store, key: str) -> str | None:
    """Return the hex SHA-256 recorded by S3 for `key`, or None if absent/unrecorded."""
    full_key = store.full_key(key)

    def _op():
        try:
            return store.client.head_object(
                Bucket=store.bucket,
                Key=full_key,
                ChecksumMode="ENABLED",
            )
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code", "")
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            if status == 404 or code in ("404", "NoSuchKey", "NotFound"):
                return None
            raise

    resp = store.retry_s3(_op)
    if resp is None:
        return None
    checksum = resp.get("ChecksumSHA256")
    if not checksum or "-" in checksum:
        return None
    try:
        return base64.b64decode(checksum).hex()
    except Exception:
        return None


def upload_checked(
    store: S3Store,
    key: str,
    path: Path,
    hash_hex: str,
    mediatype: str | None = None,
) -> None:
    """Upload a file in a single PUT with x-amz-checksum-sha256 verification."""
    with store.writing():
        size = path.stat().st_size
        if size > LIMIT:
            raise FdlError(f"{path} is larger than 5 GiB")
        checksum_b64 = base64.b64encode(bytes.fromhex(hash_hex)).decode("ascii")
        content_type = mediatype or "application/octet-stream"
        full_key = store.full_key(key)

        def _op():
            with path.open("rb") as body:
                store.client.put_object(
                    Bucket=store.bucket,
                    Key=full_key,
                    Body=body,
                    ContentLength=size,
                    ContentType=content_type,
                    ChecksumSHA256=checksum_b64,
                )

        try:
            store.retry_s3(_op)
        except ClientError as exc:
            err = exc.response.get("Error", {})
            status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
            reason = ": ".join(p for p in (err.get("Code"), err.get("Message")) if p)
            raise FdlError(f"cannot write {key}: {status} {reason}".strip()) from exc

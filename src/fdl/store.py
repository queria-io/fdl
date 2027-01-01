"""Relative object keys, local/S3 storage, and writer exclusion."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import closing, contextmanager, nullcontext
from dataclasses import dataclass
from datetime import datetime, timezone
import base64
import hashlib
import json
import os
from pathlib import Path
import platform
import shutil
import signal
import sys
import tempfile
import threading
import time
from typing import TYPE_CHECKING, Any, TypeVar
import uuid

from botocore.exceptions import BotoCoreError, ClientError

from fdl.credentials import create_s3_session, current_credentials, environment
from fdl.disk import inside, sha256_file
from fdl.errors import FdlError
from fdl.uuidv7 import now_v7

if TYPE_CHECKING:
    import boto3
    from botocore.session import Session


T = TypeVar("T")

WRITER = ".fdl-publish.lock"
HEARTBEAT = 10.0  # seconds
RETRIES = 5
CHUNK = 16 * 1024 * 1024
MANIFEST_HEAD = "commits/HEAD"

_RETRYABLE_STATUSES = {408, 409, 429, 499, 500, 502, 503, 504}
_RETRYABLE_CODES = {"InternalError", "RequestTimeout", "ServiceUnavailable", "SlowDown"}


def note_retry(wait_secs: float, reason: object) -> None:
    """Warn on stderr before a retry sleep."""
    print(
        f"warning: a request failed ({reason}), trying again in {int(wait_secs)} s",
        file=sys.stderr,
    )


def json_cache_control(key: str) -> str:
    """Cache-Control header for published JSON objects."""
    if key in ("datapackage.json", MANIFEST_HEAD, WRITER):
        return "no-cache"
    if key == "rest/v1/config":
        return "max-age=60"
    return "max-age=31536000, immutable"


def check_key(key: str) -> None:
    """Validate a host-relative object key."""
    if "\\" in key or "\x00" in key or not inside(key):
        raise FdlError(f"invalid relative object key {key!r}")
    if any(part in ("", ".") for part in key.split("/")):
        raise FdlError(f"invalid relative object key {key!r}")


def s3_location(value: str) -> tuple[str, str]:
    """Parse `<bucket>/<prefix>/` from an s3:// location."""
    if "/" in value:
        bucket, root = value.split("/", 1)
    else:
        bucket, root = value, ""
    if (
        not bucket
        or bucket in (".", "..")
        or not all(c.isascii() and (c.isalnum() or c in ".-_") for c in bucket)
    ):
        raise FdlError("expected s3://<bucket>/<prefix>/")
    if "?" in root or "#" in root:
        raise FdlError("S3 store must not include a query or fragment")
    if root:
        check_key(root.rstrip("/"))
    return bucket, root


def check_location(value: str) -> None:
    """Validate a store location string without opening it."""
    if "://" in value:
        scheme, loc = value.split("://", 1)
        if scheme != "s3":
            raise FdlError("the store must be a folder or s3://<bucket>/<prefix>/")
        s3_location(loc)
    elif not value:
        raise FdlError("the store must not be empty")


@dataclass
class Object:
    """Object bytes and their optional store ETag."""

    bytes: bytes
    etag: str | None = None


class _WriterInterrupted(BaseException):
    """Raised on SIGINT/SIGTERM when no protected write/claim/release is active.

    Inherits from BaseException so urllib3/botocore `except Exception:` blocks
    never swallow or retry a signal interruption.
    """


class _WriteGate:
    """Tracks in-flight writes so signal interruption drains them before lock release."""

    def __init__(self) -> None:
        self._cond = threading.Condition()
        self._active = 0
        self._protected = 0
        self._stopping = False
        self._signal_name: str | None = None

    def stop(self, signal_name: str) -> None:
        with self._cond:
            self._stopping = True
            if self._signal_name is None:
                self._signal_name = signal_name
            self._cond.notify_all()

    def is_stopping(self) -> bool:
        with self._cond:
            return self._stopping

    def is_protected(self) -> bool:
        with self._cond:
            return self._protected > 0

    def signal_name(self) -> str:
        with self._cond:
            return self._signal_name or "signal"

    def wait_drained(self) -> None:
        with self._cond:
            while self._active > 0:
                self._cond.wait(timeout=0.05)

    @contextmanager
    def protect(self, raise_on_exit: bool = False):
        with self._cond:
            self._protected += 1
        try:
            yield
        finally:
            should_raise = False
            sig = "signal"
            with self._cond:
                self._protected -= 1
                if raise_on_exit and self._protected == 0 and self._stopping:
                    should_raise = True
                    sig = self._signal_name or "signal"
            if should_raise:
                raise _WriterInterrupted(f"interrupted by {sig}")

    @contextmanager
    def acquire(self):
        with self._cond:
            if self._stopping:
                raise _WriterInterrupted(f"interrupted by {self._signal_name or 'signal'}")
            self._active += 1
            self._protected += 1
        try:
            yield
        finally:
            should_raise = False
            sig = "signal"
            with self._cond:
                self._active -= 1
                self._protected -= 1
                if self._active == 0:
                    self._cond.notify_all()
                if self._protected == 0 and self._stopping:
                    should_raise = True
                    sig = self._signal_name or "signal"
            if should_raise:
                raise _WriterInterrupted(f"interrupted by {sig}")


def _make_writer() -> dict[str, Any]:
    origin = (
        os.environ.get("FDL_WRITER_ID")
        or (f"run-{os.environ['GITHUB_RUN_ID']}" if os.environ.get("GITHUB_RUN_ID") else None)
        or platform.system().lower()
    )
    return {
        "owner": str(now_v7()),
        "acquiredAt": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "source": f"{origin} pid {os.getpid()}",
        "heartbeat": 0,
    }


def _lock_status(obj: Object) -> str:
    value = json.loads(obj.bytes.decode("utf-8"))
    if value.get("owner") is None:
        return f"{WRITER} is free"
    owner = value.get("owner")
    if not isinstance(owner, str):
        raise FdlError("invalid writer lock")
    acquired = value.get("acquiredAt", "unknown")
    source = value.get("source", "unknown")
    return f'{WRITER} owner "{owner}", acquired "{acquired}", source "{source}"'


def _atomic_write_file(path: Path, replace: bool, writer_fn: Callable[[Any], None]) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=".fdl-tmp-")
    tmp_path = Path(tmp_name)
    try:
        # Match ordinary file creation permissions subject to umask.
        if os.name == "posix":
            umask = os.umask(0)
            os.umask(umask)
            os.chmod(tmp_path, 0o666 & ~umask)
        with os.fdopen(fd, "wb") as f:
            writer_fn(f)
        if replace:
            os.replace(tmp_path, path)
            return True
        try:
            os.link(tmp_path, path)
            tmp_path.unlink(missing_ok=True)
            return True
        except FileExistsError:
            tmp_path.unlink(missing_ok=True)
            return False
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


class Store:
    """Base interface for local folder and S3-compatible object stores."""

    def __init__(self, retries: int = RETRIES) -> None:
        self.retries = retries
        # Shared by every thread that writes while the lock is held.
        self._gate: _WriteGate | None = None

    @staticmethod
    def open(root: Path, value: str, retries: int = RETRIES) -> Store:
        if value.startswith("s3://"):
            bucket, prefix = s3_location(value[len("s3://") :])
            region = environment("AWS_REGION")
            session = create_s3_session()
            endpoint = os.environ.get("AWS_ENDPOINT_URL") or None
            store = S3Store(
                bucket=bucket,
                prefix=prefix,
                region=region,
                endpoint=endpoint,
                session=session,
                retries=retries,
            )
            store.project_root = root
            return store
        if not value or "://" in value:
            raise FdlError("store must be a local folder or s3://<bucket>/<prefix>/")
        return LocalStore(root / value, retries=retries)

    @property
    def is_s3(self) -> bool:
        return isinstance(self, S3Store)

    @contextmanager
    def writing(self):
        gate = self._gate
        if gate is None:
            yield
            return
        with gate.acquire():
            yield

    def exclusive(self, work: Callable[[], T]) -> T:
        """Run `work` under an exclusive host writer lock, handling SIGINT/SIGTERM."""
        gate = _WriteGate()
        is_main = threading.current_thread() is threading.main_thread()
        prev_handlers: dict[int, Any] = {}
        interrupted: list[str] = []

        def _handle(sig_num: int, _frame: Any) -> None:
            name = "SIGINT" if sig_num == signal.SIGINT else "SIGTERM"
            interrupted.append(name)
            gate.stop(name)
            if not gate.is_protected():
                raise _WriterInterrupted(f"interrupted by {name}")

        if is_main:
            for sig_num in (signal.SIGINT, signal.SIGTERM):
                try:
                    prev_handlers[sig_num] = signal.signal(sig_num, _handle)
                except (ValueError, OSError):
                    pass
        try:
            res = self._locked(gate, work)
            if interrupted:
                raise FdlError(f"interrupted by {interrupted[0]}")
            return res
        except _WriterInterrupted as exc:
            raise FdlError(str(exc)) from None
        except FdlError as exc:
            if interrupted and "interrupted" not in str(exc):
                raise FdlError(f"interrupted by {interrupted[0]}: {exc}") from exc
            raise
        finally:
            if is_main:
                for sig_num, handler in prev_handlers.items():
                    try:
                        signal.signal(sig_num, handler)
                    except (ValueError, OSError):
                        pass

    def _locked(self, gate: _WriteGate, work: Callable[[], T]) -> T:
        raise NotImplementedError

    def read(self, key: str) -> Object | None:
        raise NotImplementedError

    def create(self, key: str, data: bytes) -> bool:
        raise NotImplementedError

    def replace(self, key: str, data: bytes, etag: str | None) -> bool:
        raise NotImplementedError

    def delete(self, key: str) -> None:
        raise NotImplementedError

    def delete_dir(self, dir_key: str) -> None:
        raise NotImplementedError

    def list(self, dir_key: str) -> list[str]:
        raise NotImplementedError

    def exists(self, key: str) -> bool:
        """Check presence without fetching the body. Both sizes count as present."""
        return self.matches(key, None, 0) is not None

    def matches(self, key: str, expected_hash: str | None, expected_bytes: int) -> bool | None:
        raise NotImplementedError

    def hash(self, key: str) -> str | None:
        raise NotImplementedError

    def upload(self, key: str, path: Path, mediatype: str | None = None) -> bool:
        raise NotImplementedError

    def unlock(self, stopped_owner: uuid.UUID | None) -> str:
        raise FdlError("fdl host unlock requires an S3 host")


class LocalStore(Store):
    """Filesystem-backed store."""

    def __init__(self, root: Path, retries: int = RETRIES) -> None:
        super().__init__(retries=retries)
        self.root = root

    def _locked(self, gate: _WriteGate, work: Callable[[], T]) -> T:
        self.root.mkdir(parents=True, exist_ok=True)
        lock_path = self.root / WRITER
        acquired = False
        for _ in range(100):
            if gate.is_stopping():
                raise FdlError("writer interrupted")
            try:
                fd = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o644)
                os.close(fd)
                acquired = True
                break
            except FileExistsError:
                time.sleep(0.05)
        if not acquired:
            raise FdlError(f"timed out waiting for {lock_path}")

        prev_gate = self._gate
        self._gate = gate
        try:
            return work()
        finally:
            gate.wait_drained()
            self._gate = prev_gate
            try:
                lock_path.unlink()
            except FileNotFoundError:
                pass
            except OSError as exc:
                print(f"warning: cannot release {lock_path}: {exc}", file=sys.stderr)

    def read(self, key: str) -> Object | None:
        check_key(key)
        target = self.root / key
        if not target.is_file():
            return None
        return Object(bytes=target.read_bytes(), etag=None)

    def create(self, key: str, data: bytes) -> bool:
        with self.writing():
            check_key(key)
            return _atomic_write_file(self.root / key, False, lambda f: f.write(data))

    def replace(self, key: str, data: bytes, etag: str | None) -> bool:
        with self.writing():
            check_key(key)
            return _atomic_write_file(self.root / key, True, lambda f: f.write(data))

    def delete(self, key: str) -> None:
        with self.writing():
            check_key(key)
            try:
                (self.root / key).unlink()
            except FileNotFoundError:
                pass

    def delete_dir(self, dir_key: str) -> None:
        with self.writing():
            if not dir_key.endswith("/"):
                raise FdlError("directory without a slash")
            check_key(dir_key[:-1])
            target = self.root / dir_key
            if target.exists():
                shutil.rmtree(target)

    def list(self, dir_key: str) -> list[str]:
        if dir_key:
            if not dir_key.endswith("/"):
                raise FdlError("directory without a slash")
            check_key(dir_key[:-1])
            target = self.root / dir_key
        else:
            target = self.root
        if not target.is_dir():
            return []
        return sorted(p.name for p in target.iterdir())

    def matches(self, key: str, expected_hash: str | None, expected_bytes: int) -> bool | None:
        if expected_hash is not None:
            found = self.hash(key)
            return None if found is None else (found == expected_hash)
        check_key(key)
        target = self.root / key
        if not target.is_file():
            return None
        return target.stat().st_size == expected_bytes

    def hash(self, key: str) -> str | None:
        check_key(key)
        target = self.root / key
        if not target.exists():
            return None
        return f"sha256:{sha256_file(target)}"

    def upload(self, key: str, path: Path, mediatype: str | None = None) -> bool:
        check_key(key)
        if key.endswith(".json"):
            return self.create(key, path.read_bytes())
        with self.writing():
            def _copy(out: Any) -> None:
                with path.open("rb") as src:
                    shutil.copyfileobj(src, out, length=1024 * 1024)

            return _atomic_write_file(self.root / key, False, _copy)


def _without_expect(params: dict[str, Any], **_: Any) -> None:
    """Send the body at once instead of asking first (``Expect: 100-continue``),
    which not every proxy answers."""
    params["headers"].pop("Expect", None)


class S3Store(Store):
    """S3-compatible object store with conditional writes and writer locks."""

    def __init__(
        self,
        bucket: str,
        prefix: str,
        region: str,
        endpoint: str | None = None,
        access_key_id: str | None = None,
        secret_access_key: str | None = None,
        session_token: str | None = None,
        session: Session | boto3.Session | None = None,
        retries: int = RETRIES,
    ) -> None:
        from botocore.config import Config as BotoConfig

        super().__init__(retries=retries)
        self.bucket = bucket
        self.prefix = prefix.strip("/")
        self.region = region
        self.endpoint = endpoint
        cfg = BotoConfig(
            signature_version="s3v4",
            s3={"addressing_style": "path"},
            retries={"max_attempts": 1},
            # A plain PUT, with its length and no trailing checksum: a proxy in
            # front of the bucket may never answer the chunked form boto3 sends.
            request_checksum_calculation="when_required",
        )
        if session is not None:
            # The CLI uses botocore's low-level operations only. Continue to
            # accept an explicitly supplied boto3 session from an embedder.
            client = session.create_client if hasattr(session, "create_client") else session.client
            self.client = client(
                "s3",
                region_name=region,
                endpoint_url=endpoint,
                config=cfg,
            )
        else:
            import boto3

            self.client = boto3.client(
                "s3",
                region_name=region,
                endpoint_url=endpoint,
                aws_access_key_id=access_key_id,
                aws_secret_access_key=secret_access_key,
                aws_session_token=session_token,
                config=cfg,
            )

        self.client.meta.events.register_last("before-call.s3", _without_expect)

    def full_key(self, key: str) -> str:
        if not self.prefix:
            return key
        if not key:
            return f"{self.prefix}/"
        return f"{self.prefix}/{key}"

    def retry_s3(self, fn: Callable[[], T]) -> T:
        tries = 0
        while True:
            try:
                return fn()
            except ClientError as exc:
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
                if status in _RETRYABLE_STATUSES and tries < self.retries:
                    wait = float(1 << tries)
                    note_retry(wait, status)
                    time.sleep(wait)
                    tries += 1
                    continue
                raise
            except BotoCoreError as exc:
                if tries < self.retries:
                    wait = float(1 << tries)
                    note_retry(wait, exc)
                    time.sleep(wait)
                    tries += 1
                    continue
                raise

    @staticmethod
    def _is_not_found(exc: ClientError) -> bool:
        code = exc.response.get("Error", {}).get("Code", "")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        return status == 404 or code in ("404", "NoSuchKey", "NotFound")

    @staticmethod
    def _is_precondition_failed(exc: ClientError) -> bool:
        code = exc.response.get("Error", {}).get("Code", "")
        status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode", 0)
        return status == 412 or code in ("PreconditionFailed", "412")

    def _claim(self, writer: dict[str, Any]) -> Object | None:
        payload = json.dumps(writer, separators=(",", ":")).encode("utf-8")
        # A released lock stays on S3. Read its owner and ETag together
        # instead of first losing a conditional create on every acquisition.
        try:
            obj = self.read(WRITER)
        except ClientError as exc:
            # Without ListBucket an absent key can be reported as forbidden.
            if exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode") != 403:
                raise
            obj = None
        if obj is None:
            return self._create_raw(WRITER, payload)
        value = json.loads(obj.bytes.decode("utf-8"))
        if value.get("owner") is not None:
            return None
        return self._replace_raw(WRITER, payload, obj.etag)

    def _heartbeat(self, writer: dict[str, Any]) -> None:
        obj = self.read(WRITER)
        if obj is None:
            raise FdlError("missing writer lock")
        value = json.loads(obj.bytes.decode("utf-8"))
        writer["heartbeat"] += 1
        payload = json.dumps(writer, separators=(",", ":")).encode("utf-8")
        if value.get("owner") != writer["owner"] or not self._replace_raw(WRITER, payload, obj.etag):
            raise FdlError("writer lock changed during heartbeat")

    def _release(self, owner: str) -> None:
        obj = self.read(WRITER)
        if obj is None:
            raise FdlError("missing writer lock")
        self._release_observed(owner, obj)

    def _release_observed(self, owner: str, obj: Object) -> None:
        value = json.loads(obj.bytes.decode("utf-8"))
        free = json.dumps({"owner": None, "released": owner}, separators=(",", ":")).encode("utf-8")
        if value.get("owner") != owner or not self._replace_raw(WRITER, free, obj.etag):
            raise FdlError("writer lock changed")

    def _locked(self, gate: _WriteGate, work: Callable[[], T]) -> T:
        writer = _make_writer()
        delay = 0.05
        claimed = None
        try:
            for attempt in range(12):
                if gate.is_stopping():
                    raise _WriterInterrupted(f"interrupted by {gate.signal_name()}")
                with gate.protect(raise_on_exit=False):
                    claimed = self._claim(writer)
                    if claimed is not None:
                        break
                if gate.is_stopping():
                    raise _WriterInterrupted(f"interrupted by {gate.signal_name()}")
                if attempt < 11:
                    time.sleep(delay)
                    delay = min(delay * 2.0, 1.0)
                else:
                    obj = self.read(WRITER)
                    status = _lock_status(obj) if obj else f"{WRITER} disappeared"
                    raise FdlError(
                        f"{status}; retry after the writer finishes or inspect with fdl host unlock"
                    )
        except BaseException:
            if claimed is None:
                try:
                    with gate.protect(raise_on_exit=False):
                        self._release(writer["owner"])
                except Exception:
                    pass
            raise

        stop_hb = threading.Event()
        hb_error: list[Exception] = []

        def _hb_loop() -> None:
            nonlocal claimed
            while not stop_hb.wait(HEARTBEAT):
                # Even a failed heartbeat may have replaced the lock.
                claimed = None
                try:
                    self._heartbeat(writer)
                except Exception as exc:
                    hb_error.append(exc)
                    gate.stop("heartbeat")
                    return

        hb_thread = threading.Thread(target=_hb_loop, daemon=True)
        hb_thread.start()

        prev_gate = self._gate
        self._gate = gate
        work_error: BaseException | None = None
        result: T | None = None
        try:
            if gate.is_stopping():
                raise _WriterInterrupted(f"interrupted by {gate.signal_name()}")
            result = work()
        except BaseException as exc:
            work_error = exc
        finally:
            gate.wait_drained()
            self._gate = prev_gate
            stop_hb.set()
            hb_thread.join(timeout=5.0)
            release_error: Exception | None = None
            try:
                with gate.protect(raise_on_exit=False):
                    # A successful claim pairs our owner with its ETag.
                    if not hb_thread.is_alive() and claimed is not None and claimed.etag:
                        self._release_observed(writer["owner"], claimed)
                    else:
                        self._release(writer["owner"])
            except Exception as exc:
                release_error = FdlError(f"failed to release the host writer lock: {exc}")
            if hb_error and work_error is None:
                work_error = hb_error[0]
            if release_error is not None:
                if work_error is not None:
                    raise FdlError(f"{release_error}: {work_error}") from work_error
                raise release_error
            if work_error is not None:
                raise work_error
        return result  # type: ignore[return-value]

    def unlock(self, stopped_owner: uuid.UUID | None) -> str:
        return self.observe_lock(stopped_owner, time.sleep)

    def observe_lock(
        self,
        stopped_owner: uuid.UUID | None,
        wait_fn: Callable[[float], None],
    ) -> str:
        observed = self.read(WRITER)
        if observed is None:
            if stopped_owner is not None:
                raise FdlError("missing writer lock")
            return f"{WRITER} is absent"
        status = _lock_status(observed)
        if stopped_owner is None:
            return status
        owner_str = str(stopped_owner)
        value = json.loads(observed.bytes.decode("utf-8"))
        if value.get("owner") != owner_str:
            raise FdlError(f"owner does not match: {status}")
        print(f"{status}; checking for activity for 30 seconds", file=sys.stderr)
        wait_fn(HEARTBEAT * 3.0)
        self._release_observed(owner_str, observed)
        return f"released {WRITER} for {owner_str}"

    def read(self, key: str) -> Object | None:
        check_key(key)
        full = self.full_key(key)

        def _get() -> Object:
            # Keep the bytes and their write precondition from the same
            # response, even when retrying a dropped body after an overwrite.
            response = self.client.get_object(Bucket=self.bucket, Key=full)
            body = response["Body"]
            try:
                etag = response.get("ETag")
                if not etag:
                    raise FdlError("store returned no ETag for conditional read")
                return Object(bytes=body.read(), etag=etag)
            finally:
                body.close()

        try:
            return self.retry_s3(_get)
        except ClientError as exc:
            if self._is_not_found(exc):
                return None
            raise

    def _create_raw(self, key: str, data: bytes) -> Object | None:
        return self._put_json(key, data, IfNoneMatch="*")

    def _replace_raw(self, key: str, data: bytes, etag: str | None) -> Object | None:
        if not etag or etag.strip() == "*":
            raise FdlError("cannot replace without ETag")
        return self._put_json(key, data, IfMatch=etag)

    def _put_json(self, key: str, data: bytes, **condition: str) -> Object | None:
        check_key(key)
        full = self.full_key(key)

        def _put():
            return self.client.put_object(
                Bucket=self.bucket,
                Key=full,
                Body=data,
                ContentType="application/json",
                CacheControl=json_cache_control(key),
                **condition,
            )

        try:
            response = self.retry_s3(_put)
            return Object(data, response.get("ETag"))
        except ClientError as exc:
            if self._is_precondition_failed(exc):
                obj = self.read(key)
                return obj if obj is not None and obj.bytes == data else None
            raise FdlError(
                f"conditional PUT failed for {key}; store must support If-Match and If-None-Match: {exc}"
            ) from exc

    def create(self, key: str, data: bytes) -> bool:
        with self.writing():
            return self._create_raw(key, data) is not None

    def replace(self, key: str, data: bytes, etag: str | None) -> bool:
        with self.writing():
            return self._replace_raw(key, data, etag) is not None

    def delete(self, key: str) -> None:
        with self.writing():
            check_key(key)
            full = self.full_key(key)
            self.retry_s3(lambda: self.client.delete_object(Bucket=self.bucket, Key=full))

    def delete_dir(self, dir_key: str) -> None:
        with self.writing():
            if not dir_key.endswith("/"):
                raise FdlError("directory without a slash")
            check_key(dir_key[:-1])
            prefix = self.full_key(dir_key)
            token: str | None = None
            while True:
                kwargs: dict[str, Any] = {"Bucket": self.bucket, "Prefix": prefix}
                if token:
                    kwargs["ContinuationToken"] = token
                resp = self.retry_s3(lambda: self.client.list_objects_v2(**kwargs))
                contents = resp.get("Contents", [])
                if contents:
                    objects = [{"Key": item["Key"]} for item in contents]
                    self._delete_objects(objects)
                if not resp.get("IsTruncated"):
                    break
                token = resp.get("NextContinuationToken")

    def _delete_objects(self, objects: list[dict[str, str]]) -> None:
        """Delete a page of objects. A 200 response still lists the keys it could not delete."""
        tries = 0
        while True:
            resp = self.retry_s3(
                lambda: self.client.delete_objects(
                    Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True}
                )
            )
            errors = resp.get("Errors") or []
            if not errors:
                return
            first = errors[0]
            reason = f"{first.get('Code')} for {first.get('Key')}"
            if tries >= self.retries or any(
                e.get("Code") not in _RETRYABLE_CODES for e in errors
            ):
                raise FdlError(f"{len(errors)} objects were not deleted: {reason}")
            wait = float(1 << tries)
            note_retry(wait, reason)
            time.sleep(wait)
            tries += 1
            objects = [{"Key": e["Key"]} for e in errors]

    def list(self, dir_key: str) -> list[str]:
        if dir_key:
            if not dir_key.endswith("/"):
                raise FdlError("directory without a slash")
            check_key(dir_key[:-1])
        prefix = self.full_key(dir_key)
        names: set[str] = set()
        token: str | None = None
        while True:
            kwargs: dict[str, Any] = {
                "Bucket": self.bucket,
                "Prefix": prefix,
                "Delimiter": "/",
            }
            if token:
                kwargs["ContinuationToken"] = token
            resp = self.retry_s3(lambda: self.client.list_objects_v2(**kwargs))
            for item in resp.get("Contents", []):
                rel = item["Key"][len(prefix) :]
                if rel:
                    names.add(rel)
            for cp in resp.get("CommonPrefixes", []):
                rel = cp["Prefix"][len(prefix) :]
                if rel:
                    names.add(rel)
            if not resp.get("IsTruncated"):
                break
            token = resp.get("NextContinuationToken")
        return sorted(names)

    project_root: Path | None = None

    def listed_subset(
        self, dir_key: str, keys: set[str], *,
        validators: dict[str, tuple[str, int]] | None = None,
    ) -> set[str] | None:
        """Probe exact relative keys using LIST. None requires individual probes."""
        from botocore.parsers import ResponseParserError

        if not dir_key.endswith("/"):
            raise FdlError("directory without a slash")
        check_key(dir_key[:-1])
        prefix = self.full_key(dir_key)
        kwargs = {"Bucket": self.bucket, "Prefix": prefix}
        tokens: set[str] = set()
        found: set[str] = set()
        while True:
            # This is optional. Fall back immediately rather than spending the
            # retry budget on a method the endpoint might not support.
            try:
                page = self.client.list_objects_v2(**kwargs)
            except (ClientError, BotoCoreError, ResponseParserError):
                return None
            items = page.get("Contents", [])
            if (
                page.get("Prefix") != prefix
                or not isinstance(items, list)
                or page.get("KeyCount") != len(items)
                or page.get("CommonPrefixes")
            ):
                return None
            for item in items:
                key = item.get("Key") if isinstance(item, dict) else None
                if not isinstance(key, str) or not key.startswith(prefix):
                    return None
                relative = dir_key + key[len(prefix):]
                if relative in keys:
                    if validators is not None:
                        if relative in found:
                            return None
                        tag, size = item.get("ETag"), item.get("Size")
                        if (isinstance(tag, str) and len(tag) > 2 and tag.startswith('"')
                                and tag.endswith('"') and type(size) is int and size > 0):
                            validators[relative] = (tag, size)
                    found.add(relative)
            token = page.get("NextContinuationToken")
            if page.get("IsTruncated") is False:
                return None if token else found
            if (
                page.get("IsTruncated") is not True
                or not items
                or not isinstance(token, str)
                or not token
                or token in tokens
            ):
                return None
            tokens.add(token)
            kwargs["ContinuationToken"] = token

    def matches(self, key: str, expected_hash: str | None, expected_bytes: int) -> bool | None:
        if expected_hash is not None:
            found = self.hash(key)
            return None if found is None else (found == expected_hash)
        check_key(key)
        full = self.full_key(key)

        def _head():
            try:
                return self.client.head_object(Bucket=self.bucket, Key=full)
            except ClientError as exc:
                if self._is_not_found(exc):
                    return None
                raise

        meta = self.retry_s3(_head)
        if meta is None:
            return None
        return int(meta.get("ContentLength", -1)) == expected_bytes

    def hash(self, key: str) -> str | None:
        return self.stream_hash(key)

    def stream_hash(
        self, key: str, expected_bytes: int | None = None, mirror: Path | None = None
    ) -> str | None:
        """Read a single object version, optionally retaining it for the current scan."""
        check_key(key)
        full = self.full_key(key)

        def _head():
            try:
                return self.client.head_object(Bucket=self.bucket, Key=full)
            except ClientError as exc:
                if self._is_not_found(exc):
                    return None
                raise

        meta = self.retry_s3(_head)
        if meta is None:
            return None
        etag = meta.get("ETag")
        if not etag:
            raise FdlError("missing data ETag")
        length = int(meta.get("ContentLength", 0))
        if expected_bytes is not None and expected_bytes != length:
            raise FdlError(f"{key} on the host has another size than the DuckLake catalog says")
        target = mirror / key if mirror is not None else None
        if target is not None:
            target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("xb") if target is not None else nullcontext() as output:
            def _get() -> str:
                # A retry must not append to the previous attempt or mix object versions.
                if output is not None:
                    output.seek(0)
                    output.truncate()
                sha = hashlib.sha256()
                received = 0
                response = self.client.get_object(Bucket=self.bucket, Key=full, IfMatch=etag)
                with closing(response["Body"]) as body:
                    while chunk := body.read(1024 * 1024):
                        received += len(chunk)
                        sha.update(chunk)
                        if output is not None:
                            output.write(chunk)
                if received != length:
                    raise FdlError(f"incomplete object for {key}")
                return f"sha256:{sha.hexdigest()}"

            return self.retry_s3(_get)

    def create_binary(self, key: str, data: bytes, content_type: str) -> bool:
        check_key(key)
        with self.writing():
            try:
                self.retry_s3(lambda: self.client.put_object(
                    Bucket=self.bucket, Key=self.full_key(key), Body=data,
                    ContentType=content_type, IfNoneMatch="*",
                ))
                return True
            except ClientError as exc:
                if self._is_precondition_failed(exc):
                    return False
                raise FdlError(
                    f"conditional PUT failed for {key}; store must support If-Match and If-None-Match: {exc}"
                ) from exc

    def upload(self, key: str, path: Path, mediatype: str | None = None) -> bool:
        check_key(key)
        if key.endswith(".json"):
            return self.create(key, path.read_bytes())
        size = path.stat().st_size
        content_type = mediatype or "application/octet-stream"
        if size <= CHUNK:
            return self.create_binary(key, path.read_bytes(), content_type)
        with self.writing():
            full = self.full_key(key)
            chunk_size = max(CHUNK, (size + 9999) // 10000)
            mpu = self.retry_s3(
                lambda: self.client.create_multipart_upload(
                    Bucket=self.bucket, Key=full, ContentType=content_type
                )
            )
            upload_id = mpu["UploadId"]
            parts: list[dict[str, Any]] = []
            try:
                with path.open("rb") as f:
                    part_num = 1
                    while True:
                        buf = f.read(chunk_size)
                        if not buf:
                            break
                        resp = self.retry_s3(
                            lambda pn=part_num, b=buf: self.client.upload_part(
                                Bucket=self.bucket,
                                Key=full,
                                UploadId=upload_id,
                                PartNumber=pn,
                                Body=b,
                            )
                        )
                        parts.append({"ETag": resp["ETag"], "PartNumber": part_num})
                        part_num += 1
                try:
                    self.retry_s3(
                        lambda: self.client.complete_multipart_upload(
                            Bucket=self.bucket,
                            Key=full,
                            UploadId=upload_id,
                            MultipartUpload={"Parts": parts},
                            IfNoneMatch="*",
                        )
                    )
                    return True
                except ClientError as exc:
                    if self._is_not_found(exc) or self._is_precondition_failed(exc):
                        return False
                    raise
            except Exception:
                try:
                    self.client.abort_multipart_upload(
                        Bucket=self.bucket, Key=full, UploadId=upload_id
                    )
                except Exception:
                    pass
                raise


class CatalogWrites:
    """Keep at most 8 MiB of checksum-confirmed metadata for one push."""

    def __init__(self, store: S3Store) -> None:
        self.store = store
        self.confirmed: dict[str, bytes] = {}
        self._remaining = 8 * 1024 * 1024
        self._lock = threading.Lock()

    def create(self, key: str, data: bytes, *, binary: bool = False) -> bool:
        check_key(key)
        store = self.store
        with self._lock:
            verify = len(data) <= self._remaining
            if verify:
                self._remaining -= len(data)
        if verify:
            digest = base64.b64encode(hashlib.sha256(data).digest()).decode("ascii")
            headers = {"ContentType": "application/octet-stream"} if binary else {
                "ContentType": "application/json", "CacheControl": json_cache_control(key)
            }
            try:
                with store.writing():
                    response = store.retry_s3(lambda: store.client.put_object(
                        Bucket=store.bucket, Key=store.full_key(key), Body=data,
                        ContentLength=len(data), IfNoneMatch="*", ChecksumAlgorithm="SHA256",
                        ChecksumSHA256=digest, **headers,
                    ))
            except ClientError as exc:
                if store._is_precondition_failed(exc):
                    return False
                # Retry only unsupported checksum headers without them.
                code = exc.response.get("Error", {}).get("Code")
                status = exc.response.get("ResponseMetadata", {}).get("HTTPStatusCode")
                if status != 501 and code not in (
                    "NotImplemented", "InvalidArgument", "InvalidRequest", "UnsupportedHeader"
                ):
                    raise FdlError(f"conditional metadata PUT failed for {key}: {exc}") from exc
                with self._lock:
                    self._remaining = 0
            else:
                returned = response.get("ChecksumSHA256")
                if returned and response.get("ChecksumType", "FULL_OBJECT") == "FULL_OBJECT":
                    if returned != digest:
                        raise FdlError(f"SHA-256 mismatch after uploading {key}")
                    with self._lock:
                        self.confirmed[key] = data
                return True
        if binary:
            return store.create_binary(key, data, "application/octet-stream")
        return store.create(key, data)

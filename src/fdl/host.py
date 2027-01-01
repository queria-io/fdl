"""Hosts of `fdl:publish`: where files are written and where readers fetch them."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fdl import checksum
from fdl.disk import read_object, sha256_file, slashed, write_json
from fdl.errors import FdlError
from fdl.project import STATE_DIR, Project, check_name, ignore
from fdl.store import RETRIES, S3Store, Store, check_location
from fdl.uuidv7 import parse_uuid

LOCAL_URL = "http://localhost:8000/"
READ_CACHE = "read.json"


@dataclass
class Host:
    name: str
    url: str
    store: Store

    def note_read(self, project: Project, hashes: dict[str, str]) -> None:
        """Record hashes verified during commit so push avoids re-reading them."""
        all_hashes = self.already_read(project)
        all_hashes.update(hashes)
        write_json(project.root / STATE_DIR / READ_CACHE, {self.url: all_hashes})

    def already_read(self, project: Project) -> dict[str, str]:
        path = project.root / STATE_DIR / READ_CACHE
        if not path.is_file():
            return {}
        data = read_object(path)
        entry = data.get(self.url)
        if isinstance(entry, dict):
            return {str(k): str(v) for k, v in entry.items()}
        return {}

    def forget_read(self, project: Project) -> None:
        if self.already_read(project):
            (project.root / STATE_DIR / READ_CACHE).unlink(missing_ok=True)


def root_url(url: str) -> str:
    """Validate and normalize a dataset root URL with a trailing slash."""
    if not (url.startswith("https://") or url.startswith("http://") or url.startswith("file://")):
        raise FdlError("the URL must start with https://, http:// or file://")
    return url if url.endswith("/") else f"{url}/"


def _config(source: dict[str, Any], name: str | None) -> tuple[str, dict[str, Any]]:
    hosts_obj = source.get("fdl:publish")
    if not isinstance(hosts_obj, dict) or not hosts_obj:
        raise FdlError("no hosts: add one with `fdl host add <FOLDER>`")
    if name is not None:
        if name not in hosts_obj:
            raise FdlError(f'host {name!r} is not in "fdl:publish"')
        return name, hosts_obj[name]
    if len(hosts_obj) == 1:
        only_name = next(iter(hosts_obj))
        return only_name, hosts_obj[only_name]
    if "default" in hosts_obj:
        return "default", hosts_obj["default"]
    raise FdlError("several hosts are configured: name one")


def _address(cfg: dict[str, Any]) -> str:
    url = cfg.get("url")
    if not isinstance(url, str):
        raise FdlError('host needs a "url"')
    return root_url(url)


def open_host(project: Project, name: str | None = None, retries: int = RETRIES) -> Host:
    """Open a configured host from `fdl:publish`."""
    source = project.source()
    host_name, cfg = _config(source, name)
    if "dir" in cfg:
        raise FdlError(f"host {host_name!r}: rename `dir` to `store` in fdl:publish")
    store_val = cfg.get("store")
    if not isinstance(store_val, str):
        raise FdlError("host needs a `store` to write to")
    return Host(
        name=host_name,
        url=_address(cfg),
        store=Store.open(project.root, store_val, retries=retries),
    )


def add_host(project: Project, name: str, url: str | None, store: str) -> str:
    """`fdl host add`: add a host to `fdl:publish` and return its normalized URL."""
    check_name(name)
    check_location(store)
    if url is not None:
        resolved_url = root_url(url)
    elif "://" in store:
        raise FdlError("say where readers get the files, with --url https://...")
    else:
        resolved_url = LOCAL_URL
    source = project.source()
    hosts_obj = source.setdefault("fdl:publish", {})
    if not isinstance(hosts_obj, dict):
        raise FdlError('"fdl:publish" in datapackage.json must be an object')
    if name in hosts_obj:
        raise FdlError(
            f'host {name!r} is already in "fdl:publish" of datapackage.json: '
            "edit it there, or add another one with --name"
        )
    hosts_obj[name] = {"url": resolved_url, "store": store}
    project.write_source(source)
    store_path = Path(store)
    if (
        resolved_url == LOCAL_URL
        and not store_path.is_absolute()
        and all(part not in ("", ".", "..") for part in store_path.parts)
    ):
        ignore(project, f"{slashed(store_path)}/")
    return resolved_url


def list_hosts(project: Project) -> list[tuple[str, str, str]]:
    """Return `(name, url, store)` for every configured host."""
    source = project.source()
    hosts_obj = source.get("fdl:publish")
    if not isinstance(hosts_obj, dict):
        return []
    return [
        (
            name,
            cfg.get("url", "-") if isinstance(cfg, dict) else "-",
            cfg.get("store", "-") if isinstance(cfg, dict) else "-",
        )
        for name, cfg in hosts_obj.items()
    ]


def default_url(source: dict[str, Any]) -> str | None:
    """Return the default host URL if unambiguous."""
    try:
        _, cfg = _config(source, None)
        return _address(cfg)
    except FdlError:
        return None


def is_pushed(host: Host, commit_id: str) -> bool:
    """Whether the host already holds the commit manifest."""
    try:
        parse_uuid(commit_id)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc
    return host.store.exists(f"datapackage-{commit_id}.json")


def absent(store: Store, keys: list[tuple[str, int | None]]) -> list[str]:
    """Return keys that the store lacks or holds with a different size."""
    def _check(item: tuple[str, int | None]) -> str | None:
        path, size = item
        found = store.matches(path, None, size if size is not None else 0)
        ok = found is not None and (found or size is None)
        return None if ok else path

    with ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(_check, keys))
    return [r for r in results if r is not None]


def place(
    host: Host,
    path: str,
    size: int,
    file_hash: str | None,
    mediatype: str | None,
    local_path: Path,
    checked: dict[str, str],
    *,
    verified_sizes: dict[str, int] | None = None,
) -> None:
    """Upload or verify an existing immutable object on the host."""
    kept_hash = (
        file_hash.removeprefix("sha256:")
        if (path.startswith("commits/") and path.endswith(".db") and file_hash and file_hash.startswith("sha256:"))
        else None
    )
    checksum_hex = checksum.named(path) or kept_hash
    if isinstance(host.store, S3Store) and checksum_hex is not None:
        rec = checksum.recorded(host.store, path)
        if rec is not None:
            if rec == checksum_hex:
                return
            raise FdlError(f"{path} already exists on host {host.name} with different content")
        if local_path.exists():
            if sha256_file(local_path) != checksum_hex:
                raise FdlError(f"{path} in the dataset differs from the commit")
            checksum.upload_checked(host.store, path, local_path, checksum_hex, mediatype)
            return

    unread_hash = file_hash if (file_hash and checked.get(path) != file_hash) else None
    # A small new file usually has no remote copy. Try an immutable
    # conditional PUT first. On conflict verify the winner as usual.
    if (
        isinstance(host.store, S3Store)
        and unread_hash is not None
        and checksum_hex is None
        and path not in checked
        and path.startswith(("tables/", "profiles/"))
        and size <= 64 * 1024
        and local_path.is_file()
        and local_path.stat().st_size == size
        and f"sha256:{sha256_file(local_path)}" == unread_hash
        and host.store.upload(path, local_path, mediatype)
    ):
        return
    existing = host.store.matches(path, unread_hash, size)
    # A hash-only match, successful PUT or lost creation race does not
    # establish the size. Keep the final publication probe in those cases.
    if existing is True and unread_hash is None and verified_sizes is not None:
        verified_sizes[path] = size
    if existing is None:
        if not local_path.exists():
            raise FdlError(f"{path} is neither on host {host.name} nor in the dataset")
        if file_hash is not None:
            valid = f"sha256:{sha256_file(local_path)}" == file_hash
        else:
            valid = local_path.stat().st_size == size
        if not valid:
            raise FdlError(f"{path} in the dataset differs from the commit")
        if host.store.upload(path, local_path, mediatype):
            return
        existing = host.store.matches(path, file_hash, size)
    if existing is True:
        return
    raise FdlError(f"{path} already exists on host {host.name} with different content")

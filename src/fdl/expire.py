"""`fdl host expire`: delete all host files and commit manifests of retired versions."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
import json
from typing import Any

from fdl import checksum, fetch, local, manifest, releases, rest, shared, table
from fdl import store as store_mod, versions as versions_mod
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host
from fdl.manifest import EXPIRED, all_paths, catalog_dir
from fdl.semver import Version
from fdl.store import LocalStore, S3Store, Store


@dataclass
class Plan:
    versions: list[tuple[Version, str, str]] = field(default_factory=list)
    delete: set[str] = field(default_factory=set)
    kept: int = 0
    checkpoints: list[tuple[str, bytes]] = field(default_factory=list)


def _delete_catalog(store: Store, commit_id: str, manifest_path: str) -> None:
    store.delete(fetch.recovery_key(commit_id))
    store.delete_dir(catalog_dir(commit_id))
    if isinstance(store, S3Store):
        desc = versions_mod.stored_manifest_at(store, manifest_path)
        if desc is not None:
            for key in rest.keys(store, commit_id, manifest.tables(desc)):
                store.delete(key)
    store.delete_dir(f"rest/{commit_id}/")


def expire(host: Host, targets: list[Version], delete: bool, resume: bool) -> Plan:
    """Compute expiration plan and optionally execute deletions under host lock."""
    if delete:
        return host.store.exclusive(lambda: _expire_locked(host, targets, delete, resume))
    return _expire_locked(host, targets, delete, resume)


def _expire_locked(host: Host, targets: list[Version], delete: bool, resume: bool) -> Plan:
    store = host.store

    def _mark_expiring() -> Plan | None:
        recorded = releases.recorded(store)
        current_obj, vlist = versions_mod.read_list(host)
        listed = versions_mod.Listed.read(vlist)
        if recorded != sorted(v.number for v in listed):
            raise FdlError("incomplete version list: run `fdl host repair` first")
        releases.check_records(store, listed, vlist)
        for v in listed:
            if v.expiring and not resume:
                raise FdlError(
                    f"the data of version {v.number} is being deleted: wait, or add --resume "
                    "if you are sure that no other `fdl host expire` is running"
                )
        ds_id = vlist["id"]
        versions_mod.reservation(store, ds_id, vlist["name"])
        p = _plan(host, ds_id, listed, targets)
        if not delete or not p.versions:
            return p
        now = manifest.now_rfc3339()
        before = json.loads(json.dumps(vlist))
        target_nums = {num for num, _, _ in p.versions}
        for v in listed:
            if v.number in target_nums and not v.expiring:
                entry = vlist["resources"][v.position]
                if not isinstance(entry, dict):
                    raise FdlError("invalid release")
                releases.retire(store, v.number, now)
                entry[EXPIRED] = now
                entry.pop("hash", None)
        if vlist == before or versions_mod.write_list(store, current_obj, vlist):
            return p
        return None

    plan = versions_mod.retry_conflicts(_mark_expiring)
    if not delete or not plan.versions:
        return plan

    shared_keys = {key for key in plan.delete if key.startswith("catalog/shared/")}
    ordinary = plan.delete - shared_keys if shared_keys else plan.delete
    if ordinary:
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(store.delete, sorted(ordinary)))

    # Durable checkpoints barrier before removing Iceberg catalogs.
    for key, payload in plan.checkpoints:
        if not store.create(key, payload):
            existing = store.read(key)
            if existing is None or existing.bytes != payload:
                raise FdlError(f"conflicting expiration checkpoint {key}")

    # Keep the pinned REST response for recovery until all shared deletes have succeeded.
    if shared_keys:
        with ThreadPoolExecutor(max_workers=16) as pool:
            list(pool.map(store.delete, sorted(shared_keys)))

    for _, cid, mpath in plan.versions:
        _delete_catalog(store, cid, mpath)
    for _, _, mpath in plan.versions:
        store.delete(mpath)

    return plan


def _hash_prefixed(data: bytes) -> str:
    return f"sha256:{sha256_bytes(data)}"


def _shared_keys(store: Store, prefix: str) -> set[str]:
    keys = {key for key, _ in table.table_keys(prefix, [])}
    for key in keys:
        check_local_path(store, key)
    return keys


def _response(store: Store, key: str) -> dict[str, Any] | None:
    store_mod.check_key(key)
    check_local_path(store, key)
    obj = store.read(key)
    if obj is None:
        return None
    try:
        response = json.loads(obj.bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid REST response at {key}") from exc
    if not isinstance(response, dict) or not isinstance(response.get("metadata"), dict):
        raise FdlError(f"invalid REST response at {key}")
    return response


def _shared_catalog(
    host: Host, cid: str, catalog: dict[str, dict[str, Any]]
) -> tuple[set[str], dict[str, str]]:
    keys: set[str] = set()
    hashes: dict[str, str] = {}
    for name, doc in catalog.items():
        prefix, _ = local.table_location(host.url, cid, name, doc.get("location"))
        if not prefix.startswith("catalog/shared/"):
            continue
        keys.update(_shared_keys(host.store, prefix))
        hashes[name] = _hash_prefixed(prefix.encode())
    return keys, hashes


def _resume_shared(host: Host, cid: str, desc: dict[str, Any], hashes: object) -> set[str]:
    """Derive keys from the descriptor and the pinned REST response, never the checkpoint."""
    names = {r["name"] for r in manifest.tables(desc) if isinstance(r.get("name"), str)}
    if not isinstance(hashes, dict) or not hashes.keys() <= names:
        raise FdlError(f"invalid shared checkpoint for {cid}")
    keys: set[str] = set()
    for name, digest in hashes.items():
        response = _response(host.store, shared.response_key(cid, name))
        if response is None:
            # REST removal starts only after all shared objects are gone or retained.
            continue
        prefix, _ = local.table_location(host.url, cid, name, response["metadata"].get("location"))
        if (
            not prefix.startswith("catalog/shared/")
            or _hash_prefixed(prefix.encode()) != digest
            or response.get("metadata-location") != f"{host.url}{prefix}/metadata/v1.metadata.json"
        ):
            raise FdlError(f"invalid shared checkpoint for {name}")
        keys.update(_shared_keys(host.store, prefix))
    return keys


def _plan(
    host: Host,
    dataset: str,
    listed: list[versions_mod.Listed],
    targets: list[Version],
) -> Plan:
    store = host.store
    for t in targets:
        if not any(v.number == t for v in listed):
            raise FdlError(f"no version {t} on host {host.name}")
    if store.list("versions/"):
        raise FdlError(
            f"host {host.name} also has versions of the Python CLI (versions/), which may read the same files"
        )
    latest_num = versions_mod.Listed.latest(listed).number
    plan = Plan()
    known_commits: set[str] = set()
    numbers: set[Version] = set()
    commits: list[tuple[str, str, versions_mod.Listed | None, bool]] = []

    for v in listed:
        cid = v.commit
        manifest.commit_ms(cid)
        if cid in known_commits or v.number in numbers:
            raise FdlError("duplicate version or commit in catalog")
        known_commits.add(cid)
        numbers.add(v.number)
        is_target = v.number in targets or v.expiring
        if is_target and v.number == latest_num:
            raise FdlError(f"version {latest_num} is the latest: its data stays")
        if is_target and (v.expired is None or v.expiring):
            plan.versions.append((v.number, cid, v.path))
        commits.append((cid, v.path, v, is_target))

    if not plan.versions:
        return plan

    for path in store.list(""):
        if path.startswith("datapackage-") and path.endswith(".json"):
            cid = path.removeprefix("datapackage-").removesuffix(".json")
            manifest.commit_ms(cid)
            if cid not in known_commits:
                commits.append((cid, path, None, False))

    def _inspect(
        item: tuple[str, str, versions_mod.Listed | None, bool],
    ) -> tuple[bool, set[str], tuple[str, bytes] | None]:
        cid, path, ver, is_target = item
        marker = f"expiration/{cid}.json"
        if is_target:
            check_local_path(store, marker)
            check_local_path(store, fetch.recovery_key(cid))
            check_local_path(store, f"catalog/{cid}")
            check_local_path(store, f"rest/{cid}")
        done_obj = store.read(marker)
        obj = store.read(path)
        ckpt = None
        if done_obj is not None:
            try:
                ckpt = json.loads(done_obj.bytes.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise FdlError(f"invalid checkpoint {marker}: {exc}") from exc
            if not (
                isinstance(ckpt, dict)
                and ver is not None
                and ver.expired is not None
                and ckpt.get("commit") == cid
                and ckpt.get("version") == str(ver.number)
                and isinstance(ckpt.get("hash"), str)
            ):
                raise FdlError(f"invalid checkpoint {marker}")
            if obj is not None and ckpt["hash"] != _hash_prefixed(obj.bytes):
                raise FdlError(f"changed descriptor {path}")
            if obj is None or not ver.expiring or "shared" not in ckpt:
                return (is_target, set(), None)
        if ver is not None and ver.expired is not None and not ver.expiring:
            raise FdlError(f"missing expiration checkpoint {marker}")
        if obj is None:
            raise FdlError(f"missing manifest {path}")
        digest = _hash_prefixed(obj.bytes)
        if ver is not None:
            rel_key = f"releases/{ver.number}.json"
            rec_obj = store.read(rel_key)
            if rec_obj is not None:
                try:
                    rec = json.loads(rec_obj.bytes.decode("utf-8"))
                except (UnicodeDecodeError, json.JSONDecodeError) as exc:
                    raise FdlError(f"descriptor disagrees with {rel_key}: {exc}") from exc
                if (
                    not isinstance(rec, dict)
                    or rec.get("fdl:commit") != cid
                    or rec.get("path") != path
                    or rec.get("hash") != digest
                ):
                    raise FdlError(f"descriptor disagrees with {rel_key}")
            elif ver.hash is None:
                raise FdlError(f"missing {rel_key} and descriptor hash")
            if not ((ver.expiring and ver.hash is None) or ver.hash == digest):
                raise FdlError(f"invalid hash of {path}")
        desc = manifest.parse_manifest(obj.bytes)
        if (
            desc.get("fdl:commit") != cid
            or manifest.dataset_id(desc) != dataset
        ):
            raise FdlError(f"wrong dataset or commit in {path}")
        if ckpt is not None:
            return (is_target, _resume_shared(host, cid, desc, ckpt["shared"]), None)
        snap = local.remote(host, desc)
        if not is_target and manifest.tables(desc) and manifest.KEPT not in snap.descriptor:
            # Without the writer record this commit may still share another
            # commit's catalog. Protect every candidate until it is repaired.
            unknown_recovery.set()
        paths_set = all_paths(snap)
        for key in paths_set:
            check_shared(store, key)
        shared_keys, hashes = _shared_catalog(host, cid, snap.catalog)
        paths_set.update(shared_keys)
        checkpoint = None
        if ver is not None and is_target:
            record: dict[str, Any] = {"commit": cid, "version": str(ver.number), "hash": digest}
            if hashes:
                record["shared"] = hashes
            rec_bytes = json.dumps(record, separators=(",", ":")).encode("utf-8")
            checkpoint = (marker, rec_bytes)
        return (is_target, paths_set, checkpoint)

    from threading import Event

    unknown_recovery = Event()
    old_paths: set[str] = set()
    needed_paths: set[str] = set()
    with ThreadPoolExecutor(max_workers=8) as pool:
        for is_target, paths_set, ckpt in pool.map(_inspect, commits):
            if is_target:
                old_paths.update(paths_set)
                if ckpt is not None:
                    plan.checkpoints.append(ckpt)
            else:
                needed_paths.update(paths_set)

    if unknown_recovery.is_set():
        needed_paths.update(key for key in old_paths if key.startswith("commits/"))
    plan.kept = len(old_paths & needed_paths)
    plan.delete = old_paths - needed_paths
    return plan


def check_shared(store: Store, key: str) -> None:
    """Reject control prefixes and unsafe paths from shared-object deletion."""
    store_mod.check_key(key)
    dir_part, file_part = key.split("/", 1) if "/" in key else ("", key)
    d = dir_part.lower()
    if d == "assets":
        valid = checksum.named(key) is not None
    elif d == "profiles":
        stem = file_part[:-5] if file_part.endswith(".json") else ""
        valid = len(stem) == 64 and all(c in "0123456789abcdefABCDEF" for c in stem)
    elif d == "commits":
        stem = file_part[:-3] if file_part.endswith(".db") else ""
        try:
            manifest.commit_ms(stem)
            valid = True
        except Exception:
            valid = False
    elif d in ("catalog", "rest", "releases", "expiration", "versions"):
        valid = False
    else:
        valid = key.lower().endswith(".parquet")
    if not valid:
        raise FdlError(f"unsupported file reference {key}")
    check_local_path(store, key)


def check_local_path(store: Store, key: str) -> None:
    if isinstance(store, LocalStore):
        cur = store.root
        for comp in key.split("/"):
            cur = cur / comp
            if cur.is_symlink():
                raise FdlError(f"symlink in shared file path {key}")
            if not cur.exists():
                break

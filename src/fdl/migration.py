"""Explicit, single-writer transition from a legacy release history."""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
import re
from typing import Any

from fdl import local, manifest, publish, push, releases, versions
from fdl.disk import sha256_bytes
from fdl.errors import FdlError
from fdl.host import Host, check_inputs
from fdl.project import Project
from fdl.semver import Version
from fdl.store import Store

KEY = "commits/legacy.json"


def check_record(store: Store, version: versions.Listed, row: dict[str, Any]) -> None:
    key = f"releases/{version.number}"
    record = releases._read(store, key + ".json")
    if "fdl:withdrawn" in record or manifest.EXPIRED in record or "previous" in record:
        raise FdlError(f"invalid legacy release {key}")
    if not isinstance(record.get("hash"), str) or not re.fullmatch(r"sha256:[a-f0-9]{64}", record["hash"]):
        raise FdlError(f"missing legacy release hash in {key}")
    for suffix, field in (("withdrawn", "fdl:withdrawn"), ("expired", manifest.EXPIRED)):
        marker = f"{key}.{suffix}.json"
        if store.exists(marker):
            value = releases._read(store, marker)
            if set(value) != {field} or field not in row:
                raise FdlError(f"inconsistent {marker}")
            record[field] = value[field]
            record.pop("hash", None)
            if "fdl:catalog" not in row:
                record.pop("fdl:catalog", None)
    if record != row:
        raise FdlError(f"legacy release conflicts with {key}.json")


def verify(store: Store, index: dict[str, Any], identity: dict[str, Any]) -> list[versions.Listed]:
    listed = versions.Listed.read(index)
    if not listed or any(not v.legacy for v in listed):
        raise FdlError("expected a legacy-only version list")
    versions.Listed.latest(listed)
    if index.get("name") != identity["name"] or index.get("id", identity["id"]) != identity["id"]:
        raise FdlError("legacy dataset name or id mismatch")

    def check(v: versions.Listed) -> None:
        check_record(store, v, index["resources"][v.position])
        if v.is_active():
            obj = store.read(v.path)
            if obj is None:
                raise FdlError(f"missing {v.path}")
            if v.verified(obj.bytes)["id"] != identity["id"]:
                raise FdlError(f"registered dataset id mismatch in {v.path}")

    with ThreadPoolExecutor(max_workers=12) as pool:
        list(pool.map(check, listed))
    return listed


def original(checkpoint: dict[str, Any]) -> dict[str, Any]:
    raw = checkpoint.get("index")
    if not isinstance(raw, str) or sha256_bytes(raw.encode()) != checkpoint.get("sha256"):
        raise FdlError("invalid legacy checkpoint")
    return versions.parse_list(raw.encode())


def check_prefix(store: Store, index: dict[str, Any], listed: list[versions.Listed]) -> None:
    count = sum(v.legacy for v in listed)
    if count == len(listed):
        raise FdlError("legacy history requires explicit `fdl host migrate`")
    checkpoint = releases._read(store, KEY)
    old = original(checkpoint)
    if (old.get("resources") != index["resources"][:count]
            or old.get("name") != index.get("name") or checkpoint.get("id") != index.get("id")
            or listed[count].commit != checkpoint.get("first")
            or (listed[count].is_active() and listed[count].hash != f"sha256:{checkpoint.get('manifest')}")):
        raise FdlError("migration history conflicts with legacy checkpoint")


def migrate(project: Project, host: Host, cid: str, registered: str, digest: str, write: bool) -> Version:
    store = host.store
    frozen = local.distribution(project, cid)
    desc = manifest.parse_manifest(frozen)
    check_inputs(host, desc)
    if manifest.dataset_id(desc) != registered:
        raise FdlError("local dataset id differs from registered id")
    identity = {"name": desc["name"], "id": registered}

    def attempt() -> Version:
        current, index = versions.read_list(host)
        if store.exists("commits/ID"):
            versions.reservation(store, registered, desc["name"])
        saved = releases._read(store, KEY) if store.exists(KEY) else None
        if saved is not None:
            baseline = original(saved)
            if (saved.get("id"), saved.get("sha256"), saved.get("first")) != (registered, digest, cid):
                raise FdlError("migration already bound to another snapshot or index")
            if saved.get("manifest") != sha256_bytes(frozen):
                raise FdlError("local snapshot changed since migration")
            existing = versions.Listed.read(index)
            if any(not v.legacy for v in existing):
                versions.reservation(store, registered, desc["name"])
                releases.current(store)
                verify(store, baseline, identity)
                first_release = versions.Listed.find(existing, cid)
                releases.verify_active(host, first_release)
                return first_release.number
        if sha256_bytes(current.bytes) != digest:
            raise FdlError("legacy index SHA-256 mismatch")
        listed = verify(store, index, identity)
        if any(v.commit == cid for v in listed):
            raise FdlError("migration requires a new commit")
        first = Version(max(v.number.major for v in listed) + 1, 0, 0)
        if not first.is_portable():
            raise FdlError("version exceeds the portable numeric range")
        history = {v.number for v in listed}
        numbers = set(releases.recorded(store))
        if saved is not None and first in numbers:
            record = releases._read(store, f"releases/{first}.json")
            if (numbers != history | {first} or record.get("fdl:commit") != cid
                    or record.get("hash") != "sha256:" + sha256_bytes(frozen)):
                raise FdlError("conflicting first release")
            releases.repair(host, _locked=write, _dry_run=not write)
            return first
        if numbers != history:
            raise FdlError("legacy index and release history disagree")
        prior = store.read(manifest.manifest_name(cid))
        if prior is not None and prior.bytes != frozen:
            raise FdlError("migration commit already exists with different content")
        if not write:
            return first
        releases._create(store, KEY, {
            "manifest": sha256_bytes(frozen),
            "index": current.bytes.decode(), "sha256": digest, "id": registered, "first": cid,
        })
        push.push(project, host, cid, _migrating=True)
        return publish.publish(project, host, cid, _migration=current)

    return store.exclusive(attempt) if write else attempt()

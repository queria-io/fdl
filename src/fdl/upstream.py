"""Dataset dependencies and `fdl-lock.json` lockfile management."""

from __future__ import annotations

import copy as _copy
from dataclasses import dataclass
import json
from pathlib import Path
from typing import TYPE_CHECKING, Any

from fdl import http_auth
from fdl.disk import read_object, sha256_bytes, write_json
from fdl.errors import FdlError
from fdl.http_auth import Scope, validate_url
from fdl.manifest import (
    DEPENDENCIES,
    LOCK_SCHEMA,
    Part,
    dataset_id,
    manifest_name,
    tables,
)
from fdl.project import LOCKFILE, SOURCE, Project, dependency_name
from fdl.semver import Version, VersionReq
from fdl.uuidv7 import parse_uuid
from fdl.versions import Listed

if TYPE_CHECKING:
    from jsonschema import Draft202012Validator


_LOCK_SCHEMA_PATH = Path(__file__).parent / "schemas" / "v2" / "lock.json"
_LOCK_VALIDATOR: Draft202012Validator | None = None


@dataclass
class DeclaredDep:
    """A dependency declared in `datapackage.json`."""

    url: str
    version: str
    req: VersionReq
    requested: dict[str, str]


def _get_lock_validator() -> Draft202012Validator:
    from jsonschema import Draft202012Validator, FormatChecker

    global _LOCK_VALIDATOR
    if _LOCK_VALIDATOR is None:
        schema = json.loads(_LOCK_SCHEMA_PATH.read_text(encoding="utf-8"))
        _LOCK_VALIDATOR = Draft202012Validator(schema, format_checker=FormatChecker())
    return _LOCK_VALIDATOR


def _validate_schema(lock_obj: dict[str, Any]) -> None:
    """Validate `fdl-lock.json` against the bundled v2 lockfile JSON Schema."""
    try:
        from fdl import descriptions

        if hasattr(descriptions, "check_lockfile"):
            descriptions.check_lockfile(lock_obj)
            return
    except ImportError:
        pass
    validator = _get_lock_validator()
    errors = sorted(validator.iter_errors(lock_obj), key=lambda e: list(e.path))
    if errors:
        messages = [
            f"{LOCKFILE}: {err.message}"
            if not err.path
            else f"{LOCKFILE}/{'/'.join(str(p) for p in err.path)}: {err.message}"
            for err in errors
        ]
        raise FdlError("\n".join(messages))


def _check_releases(*groups: dict[str, Any]) -> None:
    """A dataset version must have the same contents across aliases and mirrors."""
    known = {}
    for entries in groups:
        for name, pin in entries.items():
            key = (pin["id"], pin["version"])
            content = (pin["commit"], pin["hash"])
            if known.setdefault(key, content) != content:
                raise FdlError(f"{name}@{pin['version']}: locked commit or manifest hash changed")


def check_lockfile(lock_obj: dict[str, Any]) -> None:
    _validate_schema(lock_obj)
    _check_releases(lock_obj.get(DEPENDENCIES, {}))


def _lockfile_path(project: Project) -> Path:
    return project.root / LOCKFILE


def _requirement(value: str, at: str) -> VersionReq:
    try:
        return VersionReq.parse(value)
    except ValueError as exc:
        raise FdlError(f"{at}: invalid SemVer requirement {value!r}: {exc}") from exc


def declared(source: dict[str, Any], key: str) -> dict[str, DeclaredDep]:
    """Parse and validate declared dependencies from `datapackage.json`."""
    raw = source.get(key)
    if key not in source:
        return {}
    if not isinstance(raw, dict):
        raise FdlError(f"{SOURCE}/{key}: expected an object")
    out: dict[str, DeclaredDep] = {}
    for name in sorted(raw.keys()):
        spec = raw[name]
        at = f"{SOURCE}/{key}/{name}"
        if not dependency_name(name):
            raise FdlError(
                f"{at}: dependency name must match [a-z_][a-z0-9_]* and must not end with "
                "_version, _manifest, or _token"
            )
        if not isinstance(spec, dict) or set(spec) != {"url", "version"}:
            raise FdlError(f"{at}: expected url and version; use `fdl install OWNER/DATASET@REQ --name {name}`")
        raw_url, raw_version = spec["url"], spec["version"]
        if not isinstance(raw_url, str) or not isinstance(raw_version, str):
            raise FdlError(f"{at}: expected URL and version strings")
        norm_url = validate_url(raw_url, at)
        req = _requirement(raw_version, at)
        out[name] = DeclaredDep(url=norm_url, version=raw_version, req=req, requested=spec)
    return out


def _get(url: str, key: str, name: str) -> bytes:
    found = http_auth.fetch(url, key, Scope.dependency(name))
    if found is None:
        raise FdlError(f"{url}{key} not found")
    return found


def validate_lock_entry(section: str, name: str, entry: dict[str, Any]) -> None:
    """Validate one entry inside `fdl-lock.json`."""
    at = f"{LOCKFILE}/{section}/{name}"
    if not dependency_name(name):
        raise FdlError(f"{at}: invalid dependency name {name!r}")
    if not isinstance(entry, dict):
        raise FdlError(f"{at}: expected object")
    url = entry.get("url")
    if not isinstance(url, str):
        raise FdlError(f'{at}: missing "url"')
    normalized_url = validate_url(url, at)
    if url != normalized_url:
        raise FdlError(
            f'{at}: "url" must end with \'/\' and contain no whitespace, query, fragment, or userinfo'
        )
    version = entry.get("version")
    if not isinstance(version, str):
        raise FdlError(f'{at}: missing "version"')
    try:
        parsed = Version.parse(version)
        if not parsed.is_portable() or str(parsed) != version:
            raise ValueError("expected a complete stable version")
    except ValueError as exc:
        raise FdlError(f"{at}: invalid SemVer version {version!r}: {exc}") from exc
    commit = entry.get("commit")
    if not isinstance(commit, str):
        raise FdlError(f'{at}: missing "commit"')
    try:
        parse_uuid(commit)
    except ValueError as exc:
        raise FdlError(f"{at}: invalid commit UUID {commit!r}: {exc}") from exc
    request = entry.get("requested")
    dep = declared({DEPENDENCIES: {name: request}}, DEPENDENCIES)[name]
    if not _lock_entry_satisfies(entry, dep):
        raise FdlError(f"{at}: locked URL or version differs from requested dependency")


def read_lock(project: Project) -> dict[str, Any] | None:
    """Read and validate `fdl-lock.json` if it exists."""
    return _read_lock(project)[0]


def _import_v1(obj: dict[str, Any], deps: dict[str, DeclaredDep]) -> dict[str, str]:
    """Normalize in memory. Never fetch an unchecked path from a legacy pin."""
    paths: dict[str, str] = {}
    entries = obj.get(DEPENDENCIES, {})
    if not isinstance(entries, dict):
        raise FdlError(f"{LOCKFILE}: expected dependencies object")
    for name, entry in entries.items():
        at = f"{LOCKFILE}/{DEPENDENCIES}/{name}"
        if not isinstance(entry, dict) or not isinstance(entry.get("requested"), str):
            raise FdlError(f"{at}: expected a legacy version requirement")
        commit, url = entry.get("commit"), entry.get("url")
        path = entry.pop("path", None)
        if not isinstance(commit, str) or path not in (manifest_name(commit), f"commits/{commit}.json"):
            raise FdlError(f"{at}: invalid locked path")
        if "catalog" in entry and entry.pop("catalog") != f"{url}rest/{commit}":
            raise FdlError(f"{at}: invalid locked catalog")
        paths[name] = path
        # Format 1 stored only the normalized URL. Recover the original
        # spelling when it names exactly the same endpoint.
        dep = deps.get(name)
        original_url = dep.requested["url"] if dep and dep.url == url else url
        entry["requested"] = {"url": original_url, "version": entry["requested"]}
    obj["lockfileVersion"] = 2
    return paths


def _read_lock(project: Project) -> tuple[dict[str, Any] | None, dict[str, str] | None]:
    path = _lockfile_path(project)
    if not path.is_file():
        return None, None
    obj = read_object(path)
    if "definitions" in obj:
        raise FdlError(f"{LOCKFILE}: legacy definitions are unsupported")
    version = obj.get("lockfileVersion")
    paths = None
    if type(version) is int and version == 1:
        paths = _import_v1(obj, declared(project.source(), DEPENDENCIES))
    check_lockfile(obj)
    for name, entry in obj.get(DEPENDENCIES, {}).items():
        validate_lock_entry(DEPENDENCIES, name, entry)
    return obj, paths


def write_lock(project: Project, lock_obj: dict[str, Any]) -> None:
    """Validate and write `fdl-lock.json` atomically."""
    check_lockfile(lock_obj)
    write_json(_lockfile_path(project), lock_obj)


def _empty_lock() -> dict[str, Any]:
    return {
        "$schema": LOCK_SCHEMA,
        "lockfileVersion": 2,
    }


def _read_list(url: str, name: str) -> dict[str, Any]:
    try:
        obj = json.loads(_get(url, SOURCE, name).decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid version list: {exc}") from exc
    if not isinstance(obj, dict):
        raise FdlError("invalid version list")
    return obj


def _resolve_one(
    name: str,
    dep: DeclaredDep,
    catalog: dict[str, Any] | None = None,
    *, pinned: dict[str, Any] | None = None,
) -> tuple[dict[str, Any], Version]:
    if catalog is None:
        catalog = _read_list(dep.url, name)
    versions = Listed.read(catalog)
    matching = [v for v in versions if v.is_active() and dep.req.matches(v.number)]
    if not matching:
        raise FdlError(
            f"no active version of {name} at {dep.url} matches {dep.version}"
        )
    if pinned is not None:
        # A repeated install must still check the publisher and the pinned bytes.
        if catalog.get("id") is not None and catalog["id"] != pinned["id"]:
            raise _changed_id(name)
        if not any(str(v.number) == pinned["version"] for v in matching):
            if max(v.number for v in matching) < Version.parse(pinned["version"]):
                raise FdlError(f"{name}: refusing downgrade; specify an exact version")
            raise FdlError(f"{name}: locked version unavailable; run `fdl update {name}`")
        matching = [v for v in matching if str(v.number) == pinned["version"]]
    chosen = max(matching, key=lambda v: v.number)
    try:
        parse_uuid(chosen.commit)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc

    manifest_bytes = _get(dep.url, chosen.path, name)
    manifest = chosen.verified(manifest_bytes)
    ds_id = dataset_id(manifest)
    if ds_id is None:
        raise FdlError("upstream manifest has no dataset id")
    if catalog.get("id", ds_id) != ds_id:
        raise FdlError("dataset id mismatch between version list and manifest")
    if chosen.hash is None:
        raise FdlError("upstream catalog entry has no hash")

    entry: dict[str, Any] = {
        "url": dep.url,
        "requested": dep.requested,
        "id": ds_id,
        "version": str(chosen.number),
        "commit": chosen.commit,
        "hash": chosen.hash,
    }

    return entry, chosen.number


def _lock_entry_satisfies(entry: Any, dep: DeclaredDep) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("url") != dep.url or entry.get("requested") != dep.requested:
        return False
    ver_str = entry.get("version")
    if not isinstance(ver_str, str):
        return False
    try:
        ver = Version.parse(ver_str)
    except ValueError:
        return False
    return dep.req.matches(ver)


def _changed_id(name: str) -> FdlError:
    return FdlError(
        f"{name}: dataset ID changed. Verify the publisher and the new ID. "
        f"To accept the replacement, run `fdl uninstall {name}`, then use `fdl install` "
        "with the verified package and version."
    )


def _guard_pin(name: str, candidate: dict[str, Any], old: dict[str, Any] | None) -> None:
    """Every resolution path must preserve the identity of already known releases."""
    if old and old["id"] != candidate["id"]:
        raise _changed_id(name)
    version = candidate["version"]
    if old and Version.parse(version) < Version.parse(old["version"]):
        if candidate["requested"]["version"] not in (version, "=" + version):
            raise FdlError(
                f"{name}: refusing downgrade from {old['version']} to {version}; "
                f"specify the exact version with `fdl install {candidate['url']} --name {name} --version {version}`"
            )


def dep_add(
    project: Project,
    name: str,
    url: str,
    version: str | None = None,
) -> tuple[str, Version]:
    """`fdl install <url> --name <name> [--version <req>]`."""
    section_key = DEPENDENCIES
    at = f"{SOURCE}/{section_key}/{name}"
    if not dependency_name(name):
        raise FdlError(
            f"{at}: dependency name must match [a-z_][a-z0-9_]* and must not end with "
            "_version, _manifest, or _token"
        )
    norm_url = validate_url(url, at)

    source = project.source()
    section = source.setdefault(section_key, {})
    if not isinstance(section, dict):
        raise FdlError(f"{SOURCE}/{section_key} must be an object")
    existing, paths = _read_lock(project)
    lock_obj = existing or _empty_lock()
    lock_section = DEPENDENCIES
    entries = lock_obj.setdefault(lock_section, {})
    previous = entries.get(name)
    old = declared(source, section_key).get(name)
    if (old and old.url != norm_url) or (previous and previous["url"] != norm_url):
        raise FdlError(f"{at}: URL changed, remove the dependency or use another alias")

    catalog = None
    if old is not None and version is None:
        req_str = old.version
    elif version is not None and version != "latest":
        req_str = version
    else:
        catalog = _read_list(norm_url, name)
        versions = Listed.read(catalog)
        newest = Listed.latest([v for v in versions if v.number.is_portable()])
        req_str = f"^{newest.number}"

    # Reinstalling an unchanged declaration must not normalize its
    # spelling and thereby invalidate a matching lock.
    if old is None or old.version != req_str:
        section[name] = {"url": norm_url, "version": req_str}
    dep = declared(source, section_key)[name]
    pinned = previous if _lock_entry_satisfies(previous, dep) else None
    if pinned and paths:
        catalog = catalog or _read_list(norm_url, name)
        found = Listed.find(Listed.read(catalog), pinned["version"])
        if found.path != paths[name]:
            raise FdlError(f"locked path for {name} does not match host catalog")
    locked_entry, resolved_ver = _resolve_one(name, dep, catalog, pinned=pinned)
    _guard_pin(name, locked_entry, previous)
    _check_releases(entries, {name: locked_entry})
    if pinned is not None and old == dep:
        return req_str, resolved_ver
    entries[name] = locked_entry
    check_lockfile(lock_obj)
    project.write_source(source)
    write_lock(project, lock_obj)
    return req_str, resolved_ver


def dep_remove(project: Project, name: str) -> None:
    """`fdl uninstall <name>`."""
    section_key = DEPENDENCIES
    source = project.source()
    section = source.get(section_key)
    if not isinstance(section, dict) or name not in section:
        raise FdlError(f"no entry {name!r} in {SOURCE}/{section_key}")
    section.pop(name)
    if not section:
        source.pop(section_key, None)
    lock_obj = read_lock(project)
    project.write_source(source)
    if lock_obj is not None:
        lock_section = DEPENDENCIES
        entries = lock_obj.get(lock_section)
        if isinstance(entries, dict):
            entries.pop(name, None)
            if not entries:
                lock_obj.pop(lock_section, None)
        write_lock(project, lock_obj)


def dep_list(project: Project) -> list[str]:
    """`fdl list`: tab-separated summary of declared dependencies."""
    source = project.source()
    lock_obj = read_lock(project) or _empty_lock()
    lines: list[str] = []
    for name, dep in declared(source, DEPENDENCIES).items():
        locked = lock_obj.get(DEPENDENCIES, {}).get(name, {}).get("version", "unlocked")
        lines.append(f"dependency\t{name}\t{dep.version}\t{locked}\t{dep.url}")
    return lines


def verify_locked(
    name: str, entry: dict[str, Any], *, expected_path: str | None = None,
) -> str | None:
    return verified_input(name, entry, expected_path=expected_path)[0]


def verified_input(
    name: str, entry: dict[str, Any], *, expected_path: str | None = None,
) -> tuple[str | None, dict]:
    """Check the release and manifest, returning the fixed REST root for tables."""
    for field_name in ("url", "hash", "version", "commit", "id"):
        if not isinstance(entry.get(field_name), str):
            raise FdlError(f"locked entry missing {field_name}")
    url: str = entry["url"]
    expected_hash: str = entry["hash"]
    expected_ver: str = entry["version"]
    expected_commit: str = entry["commit"]
    expected_id: str = entry["id"]

    list_obj = _read_list(url, name)
    if list_obj.get("id", expected_id) != expected_id:
        raise FdlError(f"dataset id mismatch for locked {name}@{expected_ver}")
    versions = Listed.read(list_obj)
    try:
        found = Listed.find(versions, expected_ver)
    except FdlError as exc:
        raise FdlError(
            f"locked version {expected_ver} of {name} is unavailable: {exc}"
        ) from exc
    if expected_path is not None and found.path != expected_path:
        raise FdlError(f"locked path for {name}@{expected_ver} does not match host catalog")
    if found.commit != expected_commit:
        raise FdlError(
            f"locked commit for {name}@{expected_ver} does not match host catalog"
        )
    manifest_bytes = _get(url, found.path, name)
    actual_hash = f"sha256:{sha256_bytes(manifest_bytes)}"
    if actual_hash != expected_hash or found.hash != expected_hash:
        raise FdlError(f"hash mismatch for locked {name}@{expected_ver}")
    manifest = found.verified(manifest_bytes)
    if dataset_id(manifest) != expected_id:
        raise FdlError(f"dataset id mismatch for locked {name}@{expected_ver}")
    if tables(manifest):
        rest_cfg = f"rest/{expected_commit}/v1/config"
        if http_auth.fetch(url, rest_cfg, Scope.dependency(name)) is None:
            raise FdlError(f"locked catalog endpoint {url}rest/{expected_commit} is unavailable")
        return f"{url}rest/{expected_commit}", manifest
    return None, manifest


def _check_declarations(source: dict[str, Any], existing: dict[str, Any]) -> None:
    declarations = declared(source, DEPENDENCIES)
    entries = existing.get(DEPENDENCIES, {})
    for name, dep in declarations.items():
        if not _lock_entry_satisfies(entries.get(name), dep):
            raise FdlError(f"{LOCKFILE}/{DEPENDENCIES}/{name} is missing or out of date: run `fdl install`")
    for name in entries:
        if name not in declarations:
            raise FdlError(f"{LOCKFILE}/{DEPENDENCIES}/{name} is not declared in {SOURCE}: run `fdl install`")


def lock(project: Project, verify: bool = False) -> list[str]:
    """`fdl install [--frozen]`: resolve unlocked/changed declarations, preserving existing locks."""
    source = project.source()
    deps = declared(source, DEPENDENCIES)
    existing, paths = _read_lock(project)
    if verify or paths is not None:
        if existing is None:
            raise FdlError(f"missing {LOCKFILE}: run `fdl install` before verification")
        _check_declarations(source, existing)
        if verify:
            for name, entry in existing.get(DEPENDENCIES, {}).items():
                verify_locked(name, entry, expected_path=(paths or {}).get(name))
        return []
    existing = existing or _empty_lock()
    next_lock = _empty_lock()
    messages: list[str] = []

    if deps:
        existing_section = existing.get(DEPENDENCIES)
        out: dict[str, Any] = {}
        for name, dep in deps.items():
            prev = existing_section.get(name) if isinstance(existing_section, dict) else None
            if prev is not None and _lock_entry_satisfies(prev, dep):
                out[name] = _copy.deepcopy(prev)
            else:
                try:
                    entry, ver = _resolve_one(name, dep)
                except FdlError as exc:
                    raise FdlError(f"resolving {name}: {exc}") from exc
                _guard_pin(name, entry, prev)
                messages.append(f"locked {name} at {ver}")
                out[name] = entry
        _check_releases(existing_section or {}, out)
        next_lock[DEPENDENCIES] = out

    if next_lock != existing:
        write_lock(project, next_lock)
    return messages


def update(project: Project, targets: list[str] | None = None) -> list[str]:
    """`fdl update [name...]`: re-resolve named (or all) dependencies to latest matching versions."""
    target_list = list(targets or [])
    source = project.source()
    deps = declared(source, DEPENDENCIES)
    for target in target_list:
        if target not in deps:
            raise FdlError(f"unknown dependency {target!r}")
    existing, paths = _read_lock(project)
    pins = (existing or {}).get(DEPENDENCIES, {})
    selected = set(target_list or deps)
    # A targeted update must not implicitly resolve or discard other inputs.
    for name in sorted((set(deps) | set(pins)) - selected):
        if name not in deps or not _lock_entry_satisfies(pins.get(name), deps[name]):
            raise FdlError(f"{name} is outside this update and out of date: run `fdl install` first")
    out = {}
    messages: list[str] = []
    for name, dep in deps.items():
        old = pins.get(name)
        if name not in selected:
            out[name] = old
            continue
        try:
            entry, ver = _resolve_one(name, dep)
        except FdlError as exc:
            raise FdlError(f"updating {name}: {exc}") from exc
        _guard_pin(name, entry, old)
        if not old:
            messages.append(f"locked {name} at {ver}")
        elif old["version"] != str(ver):
            messages.append(f"updated {name}: {old['version']} -> {ver}")
        elif entry != old:
            messages.append(f"updated declaration for {name} at {ver}")
        out[name] = entry
    _check_releases(pins, out)
    if paths is not None:
        project.write_source(source)
    if out != pins or paths is not None:
        write_lock(project, {**_empty_lock(), DEPENDENCIES: out})
    return messages


def checked_lock(project: Project) -> dict[str, Any]:
    """Check local pins without resolving names or contacting a host."""
    return checked_lock_with_paths(project)[0]


def checked_lock_with_paths(project: Project) -> tuple[dict[str, Any], dict[str, str]]:
    """Keep historical paths for callers that need the physical manifest URL."""
    existing, paths = _read_lock(project)
    if existing is None:
        existing = {**_empty_lock(), DEPENDENCIES: {}}
    _check_declarations(project.source(), existing)
    return existing, paths or {}


def _to_manifest_entry(
    name: str, locked: dict[str, Any]
) -> dict[str, Any]:
    obj: dict[str, Any] = {"name": name}
    for key in ("url", "id", "version", "commit", "hash"):
        if key in locked:
            obj[key] = _copy.deepcopy(locked[key])
    return obj


def attach(
    project: Project,
    manifest: dict[str, Any],
    part: Part | None = None,
    published: dict[str, Any] | None = None,
) -> None:
    """Verify `fdl-lock.json` against `datapackage.json` and attach locked info to `manifest`."""
    if part == Part.META:
        copy(published, manifest)
        return

    pins = checked_lock(project).get(DEPENDENCIES, {})
    entries = [_to_manifest_entry(name, pins[name]) for name in sorted(pins)]
    manifest.pop(DEPENDENCIES, None)
    if entries:
        manifest[DEPENDENCIES] = entries


def copy(
    from_manifest: dict[str, Any] | None, to_manifest: dict[str, Any]
) -> None:
    """Copy `dependencies` from `from_manifest` into `to_manifest`."""
    to_manifest.pop(DEPENDENCIES, None)
    if isinstance(from_manifest, dict) and DEPENDENCIES in from_manifest:
        to_manifest[DEPENDENCIES] = _copy.deepcopy(from_manifest[DEPENDENCIES])

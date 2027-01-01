"""Dataset dependencies, entity definitions, and `fdl-lock.json` lockfile management."""

from __future__ import annotations

import copy as _copy
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import subprocess
from typing import TYPE_CHECKING, Any

from fdl import http_auth
from fdl.disk import read_object, sha256_bytes, write_json
from fdl.errors import FdlError, HttpStatusError
from fdl.http_auth import Scope
from fdl.manifest import (
    DEFINITIONS,
    DEPENDENCIES,
    DEPENDS_ON,
    ENTITIES as MANIFEST_ENTITIES,
    ENTITY,
    LOCK_SCHEMA,
    SQL,
    Part,
    dataset_id,
    is_document,
    qualified,
)
from fdl.project import LOCKFILE, SOURCE, Project, dependency_name
from fdl.semver import Version, VersionReq
from fdl.store import Store, check_location
from fdl.uuidv7 import parse_uuid
from fdl.versions import Listed

if TYPE_CHECKING:
    from jsonschema import Draft202012Validator


ENTITIES_KEY = "entities"

_LOCK_SCHEMA_PATH = Path(__file__).parent / "schemas" / "v2" / "lock.json"
_LOCK_VALIDATOR: Draft202012Validator | None = None


@dataclass
class DeclaredDep:
    """A dependency or definition declared in `datapackage.json`."""

    url: str
    version: str
    req: VersionReq


@dataclass
class _Read:
    upstreams: set[str] = field(default_factory=set)
    own: set[str] = field(default_factory=set)
    sql: str | None = None


def _get_lock_validator() -> Draft202012Validator:
    from jsonschema import Draft202012Validator, FormatChecker

    global _LOCK_VALIDATOR
    if _LOCK_VALIDATOR is None:
        schema = json.loads(_LOCK_SCHEMA_PATH.read_text(encoding="utf-8"))
        _LOCK_VALIDATOR = Draft202012Validator(schema, format_checker=FormatChecker())
    return _LOCK_VALIDATOR


def check_lockfile(lock_obj: dict[str, Any]) -> None:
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


def _describes(entity: Any) -> bool:
    """Whether an entity defines what the identifier is, rather than only its register."""
    if not isinstance(entity, dict):
        return True
    if entity.get("register") is None:
        return True
    return any(k not in ("name", "register") for k in entity)


def _lockfile_path(project: Project) -> Path:
    return project.root / LOCKFILE


def validate_url(url: str, at: str) -> str:
    """Validate and normalize an upstream dataset root URL."""
    trimmed = url.rstrip("/")
    if "://" not in trimmed:
        raise FdlError(f"{at}: the URL must start with https://, http:// or file://")
    scheme, rest = trimmed.split("://", 1)
    if scheme not in ("https", "http", "file") or not rest:
        raise FdlError(f"{at}: the URL must start with https://, http:// or file://")
    authority = rest.split("/", 1)[0]
    if (
        any(c in "?#" or c.isspace() or ord(c) < 32 or ord(c) == 127 for c in rest)
        or "@" in authority
    ):
        raise FdlError(
            f"{at}: the URL must not include a user, a query, a fragment or spaces"
        )
    if http_auth.has_dot_segments(rest):
        raise FdlError(f"{at}: the URL must not include '.' or '..' path segments")
    return f"{trimmed}/"


def declared(source: dict[str, Any], key: str) -> dict[str, DeclaredDep]:
    """Parse and validate declared dependencies or definitions from `datapackage.json`."""
    raw = source.get(key)
    if not isinstance(raw, dict):
        return {}
    out: dict[str, DeclaredDep] = {}
    for name in sorted(raw.keys()):
        spec = raw[name]
        at = f"{SOURCE}/{key}/{name}"
        if not dependency_name(name):
            raise FdlError(
                f"{at}: dependency name must match [a-z_][a-z0-9_]* and must not end with "
                "_version, _manifest, or _token"
            )
        if not isinstance(spec, dict):
            raise FdlError(f'{at}: expected {{ "url": ..., "version": ... }}')
        raw_url = spec.get("url")
        if not isinstance(raw_url, str):
            raise FdlError(f'{at}: missing "url"')
        norm_url = validate_url(raw_url, at)
        raw_version = spec.get("version")
        if not isinstance(raw_version, str):
            raise FdlError(f'{at}: missing "version"')
        try:
            req = VersionReq.parse(raw_version)
        except ValueError as exc:
            raise FdlError(
                f"{at}: invalid SemVer requirement {raw_version!r}: {exc}"
            ) from exc
        out[name] = DeclaredDep(url=norm_url, version=raw_version, req=req)
    return out


def location(url: str, endpoint: str | None) -> str | None:
    """Return the `s3://` location when `url` lives under `endpoint`, else None."""
    if not endpoint:
        return None
    prefix = endpoint.rstrip("/") + "/"
    if not url.startswith(prefix):
        return None
    rest = url[len(prefix) :]
    loc = f"s3://{rest}"
    try:
        check_location(loc)
    except FdlError:
        return None
    return loc


def _get(url: str, key: str, name: str, with_data: bool) -> bytes:
    scope = Scope.dependency(name)
    refused = False
    found: bytes | None = None
    orig_err: Exception | None = None
    try:
        found = http_auth.fetch(url, key, scope)
        if found is None:
            refused = True
    except HttpStatusError as exc:
        if exc.status in (401, 403):
            refused = True
            orig_err = exc
        else:
            raise

    if refused and not with_data:
        loc = location(url, os.environ.get("AWS_ENDPOINT_URL") or None)
        if loc is not None:
            try:
                obj = Store.open(Path("."), loc).read(key)
            except FdlError as exc:
                raise FdlError(
                    f"cannot read {url}{key} with the S3 credentials: {exc}"
                ) from exc
            found = obj.bytes if obj is not None else None
            orig_err = None

    if orig_err is not None:
        raise orig_err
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
        Version.parse(version)
    except ValueError as exc:
        raise FdlError(f"{at}: invalid SemVer version {version!r}: {exc}") from exc
    commit = entry.get("commit")
    if not isinstance(commit, str):
        raise FdlError(f'{at}: missing "commit"')
    try:
        parse_uuid(commit)
    except ValueError as exc:
        raise FdlError(f"{at}: invalid commit UUID {commit!r}: {exc}") from exc
    path = entry.get("path")
    if not isinstance(path, str):
        raise FdlError(f'{at}: missing "path"')
    try:
        http_auth.check_url_key(path)
    except FdlError as exc:
        raise FdlError(f"{at}: invalid manifest path {path!r}: {exc}") from exc
    if any(c.isspace() for c in path):
        raise FdlError(f"{at}: manifest path must not contain whitespace")
    catalog = entry.get("catalog")
    if isinstance(catalog, str):
        expected = f"{url}rest/{commit}"
        if catalog != expected:
            raise FdlError(
                f'{at}: "catalog" ({catalog!r}) does not match expected {expected!r}'
            )


def read_lock(project: Project) -> dict[str, Any] | None:
    """Read and validate `fdl-lock.json` if it exists."""
    path = _lockfile_path(project)
    if not path.is_file():
        return None
    obj = read_object(path)
    check_lockfile(obj)
    for section in ("dependencies", "definitions"):
        entries = obj.get(section)
        if isinstance(entries, dict):
            for name, entry in entries.items():
                validate_lock_entry(section, name, entry)
    return obj


def write_lock(project: Project, lock_obj: dict[str, Any]) -> None:
    """Validate and write `fdl-lock.json` atomically."""
    check_lockfile(lock_obj)
    write_json(_lockfile_path(project), lock_obj)


def _empty_lock() -> dict[str, Any]:
    return {
        "$schema": LOCK_SCHEMA,
        "lockfileVersion": 1,
    }


def _resolve_one(
    name: str,
    dep: DeclaredDep,
    is_definition: bool,
) -> tuple[dict[str, Any], Version]:
    with_data = not is_definition
    list_bytes = _get(dep.url, SOURCE, name, with_data)
    try:
        list_obj = json.loads(list_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid version list: {exc}") from exc
    if not isinstance(list_obj, dict):
        raise FdlError("invalid version list")
    try:
        versions = Listed.read(list_obj)
    except FdlError as exc:
        raise FdlError(f"no valid versions in version list: {exc}") from exc

    matching = [v for v in versions if v.is_active() and dep.req.matches(v.number)]
    if not matching:
        raise FdlError(
            f"no active version of {name} at {dep.url} matches {dep.version}"
        )
    chosen = max(matching, key=lambda v: v.number)
    try:
        parse_uuid(chosen.commit)
    except ValueError as exc:
        raise FdlError("invalid commit ID") from exc

    manifest_bytes = _get(dep.url, chosen.path, name, with_data)
    manifest = chosen.verified(manifest_bytes)
    ds_id = dataset_id(manifest)
    if ds_id is None:
        raise FdlError("upstream manifest has no dataset id")
    if chosen.hash is None:
        raise FdlError("upstream catalog entry has no hash")

    entry: dict[str, Any] = {
        "url": dep.url,
        "requested": dep.version,
        "id": ds_id,
        "version": str(chosen.number),
        "commit": chosen.commit,
        "path": chosen.path,
        "hash": chosen.hash,
    }

    if is_definition:
        names_set: set[str] = set()
        raw_entities = manifest.get(MANIFEST_ENTITIES)
        if isinstance(raw_entities, list):
            for ent in raw_entities:
                if not _describes(ent):
                    continue
                if isinstance(ent, dict):
                    ent_name = ent.get("name")
                    if isinstance(ent_name, str):
                        names_set.add(ent_name)
                    formers = ent.get("fdl:formerNames")
                    if isinstance(formers, list):
                        for f in formers:
                            if isinstance(f, str):
                                names_set.add(f)
        entry[ENTITIES_KEY] = sorted(names_set)
    else:
        res_entry = list_obj["resources"][chosen.position]
        has_catalog = isinstance(res_entry, dict) and isinstance(
            res_entry.get("fdl:catalog"), str
        )
        if has_catalog:
            rest_cfg = f"rest/{chosen.commit}/v1/config"
            if http_auth.fetch(dep.url, rest_cfg, Scope.dependency(name)) is not None:
                entry["catalog"] = f"{dep.url}rest/{chosen.commit}"

    return entry, chosen.number


def _lock_entry_satisfies(entry: Any, dep: DeclaredDep) -> bool:
    if not isinstance(entry, dict):
        return False
    if entry.get("url") != dep.url or entry.get("requested") != dep.version:
        return False
    ver_str = entry.get("version")
    if not isinstance(ver_str, str):
        return False
    try:
        ver = Version.parse(ver_str)
    except ValueError:
        return False
    return dep.req.matches(ver)


def dep_add(
    project: Project,
    name: str,
    url: str,
    version: str | None = None,
    is_definition: bool = False,
) -> tuple[str, Version]:
    """`fdl dep add <name> <url> [--version <req>] [--definitions]`."""
    section_key = DEFINITIONS if is_definition else DEPENDENCIES
    at = f"{SOURCE}/{section_key}/{name}"
    if not dependency_name(name):
        raise FdlError(
            f"{at}: dependency name must match [a-z_][a-z0-9_]* and must not end with "
            "_version, _manifest, or _token"
        )
    norm_url = validate_url(url, at)

    if version is not None:
        try:
            req = VersionReq.parse(version)
        except ValueError as exc:
            raise FdlError(f"invalid SemVer requirement {version!r}: {exc}") from exc
        req_str = version
    else:
        list_bytes = _get(norm_url, SOURCE, name, not is_definition)
        try:
            list_obj = json.loads(list_bytes.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise FdlError(f"invalid version list: {exc}") from exc
        if not isinstance(list_obj, dict):
            raise FdlError("invalid version list")
        versions = Listed.read(list_obj)
        newest = Listed.latest(versions)
        req_str = f"^{newest.number}"
        req = VersionReq.parse(req_str)

    dep = DeclaredDep(url=norm_url, version=req_str, req=req)
    locked_entry, resolved_ver = _resolve_one(name, dep, is_definition)

    source = project.source()
    section = source.setdefault(section_key, {})
    if not isinstance(section, dict):
        raise FdlError(f"{SOURCE}/{section_key} must be an object")
    section[name] = {"url": norm_url, "version": req_str}
    project.write_source(source)

    lock_obj = read_lock(project) or _empty_lock()
    lock_section = "definitions" if is_definition else "dependencies"
    entries = lock_obj.setdefault(lock_section, {})
    entries[name] = locked_entry
    write_lock(project, lock_obj)
    return req_str, resolved_ver


def dep_remove(project: Project, name: str, is_definition: bool = False) -> None:
    """`fdl dep remove <name> [--definitions]`."""
    section_key = DEFINITIONS if is_definition else DEPENDENCIES
    source = project.source()
    section = source.get(section_key)
    if not isinstance(section, dict) or name not in section:
        raise FdlError(f"no entry {name!r} in {SOURCE}/{section_key}")
    section.pop(name)
    if not section:
        source.pop(section_key, None)
    project.write_source(source)

    lock_obj = read_lock(project)
    if lock_obj is not None:
        lock_section = "definitions" if is_definition else "dependencies"
        entries = lock_obj.get(lock_section)
        if isinstance(entries, dict):
            entries.pop(name, None)
            if not entries:
                lock_obj.pop(lock_section, None)
        write_lock(project, lock_obj)


def dep_list(project: Project) -> list[str]:
    """`fdl dep list`: tab-separated summary of declared dependencies and definitions."""
    source = project.source()
    lock_obj = read_lock(project) or _empty_lock()
    lines: list[str] = []
    for kind, src_key, lock_key in (
        ("dependency", DEPENDENCIES, "dependencies"),
        ("definition", DEFINITIONS, "definitions"),
    ):
        lock_section = lock_obj.get(lock_key)
        for name, dep in declared(source, src_key).items():
            locked = "unlocked"
            if isinstance(lock_section, dict):
                entry = lock_section.get(name)
                if isinstance(entry, dict) and isinstance(entry.get("version"), str):
                    locked = entry["version"]
            lines.append(f"{kind}\t{name}\t{dep.version}\t{locked}\t{dep.url}")
    return lines


def _verify_locked(name: str, entry: dict[str, Any], is_def: bool) -> None:
    for field_name in ("url", "path", "hash", "version", "commit", "id"):
        if not isinstance(entry.get(field_name), str):
            raise FdlError(f"locked entry missing {field_name}")
    url: str = entry["url"]
    path: str = entry["path"]
    expected_hash: str = entry["hash"]
    expected_ver: str = entry["version"]
    expected_commit: str = entry["commit"]
    expected_id: str = entry["id"]

    list_bytes = _get(url, SOURCE, name, not is_def)
    try:
        list_obj = json.loads(list_bytes.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise FdlError(f"invalid version list: {exc}") from exc
    if not isinstance(list_obj, dict):
        raise FdlError("invalid version list")
    versions = Listed.read(list_obj)
    try:
        found = Listed.find(versions, expected_ver)
    except FdlError as exc:
        raise FdlError(
            f"locked version {expected_ver} of {name} is unavailable: {exc}"
        ) from exc
    if found.commit != expected_commit or found.path != path:
        raise FdlError(
            f"locked commit or path for {name}@{expected_ver} does not match host catalog"
        )
    manifest_bytes = _get(url, path, name, not is_def)
    actual_hash = f"sha256:{sha256_bytes(manifest_bytes)}"
    if actual_hash != expected_hash or found.hash != expected_hash:
        raise FdlError(f"hash mismatch for locked {name}@{expected_ver}")
    manifest = found.verified(manifest_bytes)
    if dataset_id(manifest) != expected_id:
        raise FdlError(f"dataset id mismatch for locked {name}@{expected_ver}")
    catalog = entry.get("catalog")
    if not is_def and isinstance(catalog, str):
        expected_catalog = f"{url}rest/{expected_commit}"
        if catalog != expected_catalog:
            raise FdlError(
                f"locked catalog URL {catalog!r} for {name} does not match {expected_catalog!r}"
            )
        rest_cfg = f"rest/{expected_commit}/v1/config"
        if http_auth.fetch(url, rest_cfg, Scope.dependency(name)) is None:
            raise FdlError(f"locked catalog endpoint {catalog} is unavailable")


def _verify_lock(project: Project, source: dict[str, Any]) -> None:
    existing = read_lock(project)
    if existing is None:
        raise FdlError(f"missing {LOCKFILE}: run `fdl lock` before verification")

    # Check both sections locally before contacting even the first host.
    for key, section in ((DEPENDENCIES, "dependencies"), (DEFINITIONS, "definitions")):
        if key in source and not isinstance(source[key], dict):
            raise FdlError(f"{SOURCE}/{key}: expected an object")
        declarations = declared(source, key)
        entries = existing.get(section, {})
        for name, dep in declarations.items():
            if not _lock_entry_satisfies(entries.get(name), dep):
                raise FdlError(f"{LOCKFILE}/{section}/{name} is missing or out of date: run `fdl lock`")
        for name in entries:
            if name not in declarations:
                raise FdlError(f"{LOCKFILE}/{section}/{name} is not declared in {SOURCE}: run `fdl lock`")

    for section in ("dependencies", "definitions"):
        for name, entry in existing.get(section, {}).items():
            _verify_locked(name, entry, section == "definitions")


def lock(project: Project, verify: bool = False) -> list[str]:
    """Verify an existing lock read-only or resolve new and changed declarations."""
    source = project.source()
    if verify:
        _verify_lock(project, source)
        return []

    deps = declared(source, DEPENDENCIES)
    defs = declared(source, DEFINITIONS)
    existing = read_lock(project) or _empty_lock()
    next_lock = _empty_lock()
    messages: list[str] = []

    for src_map, lock_key, is_def in (
        (deps, "dependencies", False),
        (defs, "definitions", True),
    ):
        if not src_map:
            continue
        existing_section = existing.get(lock_key)
        out: dict[str, Any] = {}
        for name, dep in src_map.items():
            prev = existing_section.get(name) if isinstance(existing_section, dict) else None
            if prev is not None and _lock_entry_satisfies(prev, dep):
                out[name] = _copy.deepcopy(prev)
            else:
                try:
                    entry, ver = _resolve_one(name, dep, is_def)
                except FdlError as exc:
                    raise FdlError(f"resolving {name}: {exc}") from exc
                messages.append(f"locked {name} at {ver}")
                out[name] = entry
        next_lock[lock_key] = out

    if deps or defs or _lockfile_path(project).is_file():
        write_lock(project, next_lock)
    return messages


def update(project: Project, targets: list[str] | None = None) -> list[str]:
    """`fdl update [name...]`: re-resolve named (or all) dependencies to latest matching versions."""
    target_list = list(targets or [])
    source = project.source()
    deps = declared(source, DEPENDENCIES)
    defs = declared(source, DEFINITIONS)
    for target in target_list:
        if target not in deps and target not in defs:
            raise FdlError(f"unknown dependency or definition {target!r}")
    existing = read_lock(project) or _empty_lock()
    next_lock = _empty_lock()
    messages: list[str] = []

    for src_map, lock_key, is_def in (
        (deps, "dependencies", False),
        (defs, "definitions", True),
    ):
        if not src_map:
            continue
        existing_section = existing.get(lock_key)
        out: dict[str, Any] = {}
        for name, dep in src_map.items():
            should_update = not target_list or name in target_list
            old = existing_section.get(name) if isinstance(existing_section, dict) else None
            if not should_update and old is not None and _lock_entry_satisfies(old, dep):
                out[name] = _copy.deepcopy(old)
                continue
            try:
                entry, ver = _resolve_one(name, dep, is_def)
            except FdlError as exc:
                raise FdlError(f"updating {name}: {exc}") from exc
            if isinstance(old, dict):
                old_id = old.get("id")
                if isinstance(old_id, str) and entry.get("id") != old_id:
                    new_id = entry.get("id", "<missing>")
                    raise FdlError(
                        f"{name} at {dep.url} changed dataset id from {old_id} to {new_id}: "
                        "remove and re-add it if this is intentional"
                    )
                old_ver = old.get("version") if isinstance(old.get("version"), str) else None
            else:
                old_ver = None
            if old_ver != str(ver):
                if old_ver is not None:
                    messages.append(f"updated {name}: {old_ver} -> {ver}")
                else:
                    messages.append(f"locked {name} at {ver}")
            out[name] = entry
        next_lock[lock_key] = out

    write_lock(project, next_lock)
    return messages


def env_vars(project: Project) -> list[tuple[str, str]]:
    """Return offline environment variables from `fdl-lock.json` (`fdl env` / `fdl run`).

    Never includes secret tokens from `credentials.toml`.
    """
    lock_obj = read_lock(project)
    if lock_obj is None:
        raise FdlError("fdl-lock.json not found: run `fdl lock` first")
    vars_out: list[tuple[str, str]] = []
    deps = lock_obj.get("dependencies")
    if isinstance(deps, dict):
        for name, entry in deps.items():
            if not isinstance(entry, dict):
                continue
            upper = name.upper()
            url = entry.get("url")
            path = entry.get("path")
            version = entry.get("version")
            commit = entry.get("commit")
            if not isinstance(url, str):
                raise FdlError("locked entry missing url")
            if not isinstance(path, str):
                raise FdlError("locked entry missing path")
            if not isinstance(version, str):
                raise FdlError("locked entry missing version")
            if not isinstance(commit, str):
                raise FdlError("locked entry missing commit")
            if isinstance(entry.get("catalog"), str):
                vars_out.append((f"FDL_DEP_{upper}", f"{url}rest/{commit}"))
            vars_out.append((f"FDL_DEP_{upper}_MANIFEST", f"{url}{path}"))
            vars_out.append((f"FDL_DEP_{upper}_VERSION", version))
    return vars_out


def run_command(project: Project, command: list[str]) -> int:
    """`fdl run -- <command...>`: inject dependency env vars offline and run command."""
    if not command:
        raise FdlError("expected a command after `--`")
    injected = dict(env_vars(project))
    env = dict(os.environ)
    env.update(injected)
    try:
        completed = subprocess.run(command, env=env, check=False)
    except OSError as exc:
        raise FdlError(f"failed to execute {command[0]!r}: {exc}") from exc
    return completed.returncode


def _to_manifest_entry(
    name: str, locked: dict[str, Any], include_entities: bool
) -> dict[str, Any]:
    obj: dict[str, Any] = {"name": name}
    for key in ("url", "id", "version", "commit", "hash"):
        if key in locked:
            obj[key] = _copy.deepcopy(locked[key])
    if include_entities and ENTITIES_KEY in locked:
        obj[ENTITIES_KEY] = _copy.deepcopy(locked[ENTITIES_KEY])
    return obj


def _definers(
    project: Project,
    source: dict[str, Any],
    published: dict[str, Any] | None,
) -> tuple[list[dict[str, Any]], list[str]]:
    lock_obj = read_lock(project)
    earlier = published.get(DEFINITIONS) if isinstance(published, dict) else None
    earlier_list = earlier if isinstance(earlier, list) else []
    lock_defs = lock_obj.get("definitions") if isinstance(lock_obj, dict) else None
    found: list[dict[str, Any]] = []
    unknown: list[str] = []
    for name, dep in declared(source, DEFINITIONS).items():
        locked = lock_defs.get(name) if isinstance(lock_defs, dict) else None
        if locked is not None and _lock_entry_satisfies(locked, dep):
            found.append(_to_manifest_entry(name, locked, True))
        else:
            prev = next(
                (
                    e
                    for e in earlier_list
                    if isinstance(e, dict)
                    and e.get("name") == name
                    and e.get("url") == dep.url
                ),
                None,
            )
            if prev is not None:
                found.append(_copy.deepcopy(prev))
            else:
                unknown.append(name)
    return found, unknown


def _definer_names(definer: dict[str, Any]) -> list[str]:
    raw = definer.get(ENTITIES_KEY)
    if not isinstance(raw, list):
        return []
    return [x for x in raw if isinstance(x, str)]


def defined(
    project: Project,
    source: dict[str, Any],
    published: dict[str, Any] | None = None,
) -> dict[str, list[str]]:
    """Return entity identifiers defined by upstream datasets -> list of defining dataset names."""
    out: dict[str, list[str]] = {}
    definers, _ = _definers(project, source, published)
    for definer in definers:
        dataset_name = definer.get("name")
        ds = dataset_name if isinstance(dataset_name, str) else ""
        for ent_name in sorted(set(_definer_names(definer))):
            out.setdefault(ent_name, []).append(ds)
    return dict(sorted(out.items()))


def _define(
    project: Project,
    source: dict[str, Any],
    manifest: dict[str, Any],
    part: Part | None,
    published: dict[str, Any] | None,
) -> None:
    if part == Part.DATA:
        raw = published.get(DEFINITIONS) if isinstance(published, dict) else None
        definers = [_copy.deepcopy(e) for e in raw if isinstance(e, dict)] if isinstance(raw, list) else []
    elif part == Part.META:
        definers, _ = _definers(project, source, published)
    else:
        definers, unknown = _definers(project, source, None)
        if unknown:
            raise FdlError(
                "fdl-lock.json is missing or out of date for definitions "
                f"{', '.join(unknown)}: run `fdl lock`"
            )
    write_definitions(manifest, definers)


def write_definitions(manifest: dict[str, Any], definers: list[dict[str, Any]]) -> None:
    """Keep only the upstream definitions whose entity names are referenced by `manifest`."""
    used: set[str] = set()
    for table in manifest.get("resources") or []:
        if not isinstance(table, dict):
            continue
        schema = table.get("schema")
        if not isinstance(schema, dict):
            continue
        for fld in schema.get("fields") or []:
            if not isinstance(fld, dict):
                continue
            ent = fld.get(ENTITY) or fld.get("entity")
            if isinstance(ent, str):
                used.add(ent)

    own_entities = manifest.get(MANIFEST_ENTITIES)
    if not isinstance(own_entities, list):
        own_entities = manifest.get(ENTITIES_KEY)
    if isinstance(own_entities, list):
        for ent in own_entities:
            if _describes(ent) and isinstance(ent, dict):
                ent_name = ent.get("name")
                if isinstance(ent_name, str):
                    used.discard(ent_name)

    entries: list[dict[str, Any]] = []
    for definer in definers:
        item = _copy.deepcopy(definer)
        kept = sorted({n for n in _definer_names(item) if n in used})
        if kept:
            item[ENTITIES_KEY] = kept
            entries.append(item)

    manifest.pop(DEFINITIONS, None)
    if entries:
        manifest[DEFINITIONS] = entries


def attach(
    project: Project,
    manifest: dict[str, Any],
    part: Part | None = None,
    published: dict[str, Any] | None = None,
) -> None:
    """Verify `fdl-lock.json` against `datapackage.json` and attach locked info to `manifest`."""
    source = project.source()
    _define(project, source, manifest, part, published)
    if part == Part.META:
        copy(published, manifest)
        return

    deps = declared(source, DEPENDENCIES)
    defs = declared(source, DEFINITIONS)
    lock_obj = read_lock(project)

    if lock_obj is not None:
        locked_deps = lock_obj.get("dependencies")
        if isinstance(locked_deps, dict):
            for name in locked_deps:
                if name not in deps:
                    raise FdlError(
                        f"fdl-lock.json has stale dependency {name!r} not in {SOURCE}: run `fdl lock`"
                    )
        locked_defs = lock_obj.get("definitions")
        if isinstance(locked_defs, dict):
            for name in locked_defs:
                if name not in defs:
                    raise FdlError(
                        f"fdl-lock.json has stale definition {name!r} not in {SOURCE}: run `fdl lock`"
                    )

    lock_deps = lock_obj.get("dependencies") if isinstance(lock_obj, dict) else None
    entries: list[dict[str, Any]] = []
    for name, dep in deps.items():
        locked = lock_deps.get(name) if isinstance(lock_deps, dict) else None
        if locked is None or not _lock_entry_satisfies(locked, dep):
            raise FdlError(
                f"fdl-lock.json is missing or out of date for dependency {name!r}: run `fdl lock`"
            )
        entries.append(_to_manifest_entry(name, locked, False))

    manifest.pop(DEPENDENCIES, None)
    if entries:
        manifest[DEPENDENCIES] = entries

    resources = manifest.get("resources")
    table_objs = (
        [r for r in resources if isinstance(r, dict) and not is_document(r)]
        if isinstance(resources, list)
        else []
    )
    names = {
        qualified(t["name"]).lower(): qualified(t["name"])
        for t in table_objs
        if isinstance(t.get("name"), str)
    }
    dbt_cfg = source.get("fdl:dbt")
    with_sql = isinstance(dbt_cfg, dict) and dbt_cfg.get("sql") is True
    dbt_manifest_path = dbt_cfg.get("manifest") if isinstance(dbt_cfg, dict) else None
    if isinstance(dbt_manifest_path, str):
        dbt_obj = read_object(project.root / dbt_manifest_path)
        table_lineage = read_tables(dbt_obj, deps, names)
    else:
        table_lineage = {}

    for tbl in table_objs:
        tbl.pop(DEPENDENCIES, None)
        tbl.pop(DEPENDS_ON, None)
        tbl.pop(SQL, None)
        tname = tbl.get("name")
        if not isinstance(tname, str):
            continue
        info = table_lineage.get(qualified(tname).lower())
        if info is not None:
            if info.upstreams:
                tbl[DEPENDENCIES] = sorted(info.upstreams)
            if info.own:
                tbl[DEPENDS_ON] = sorted(info.own)
            if with_sql and info.sql is not None:
                tbl[SQL] = info.sql


def copy(
    from_manifest: dict[str, Any] | None, to_manifest: dict[str, Any]
) -> None:
    """Copy `fdl:dependencies` from `from_manifest` into `to_manifest`."""
    to_manifest.pop(DEPENDENCIES, None)
    if isinstance(from_manifest, dict) and DEPENDENCIES in from_manifest:
        to_manifest[DEPENDENCIES] = _copy.deepcopy(from_manifest[DEPENDENCIES])


def read_tables(
    dbt: dict[str, Any],
    declared_deps: dict[str, DeclaredDep],
    names: dict[str, str],
) -> dict[str, _Read]:
    """Extract upstream sources, intra-dataset model dependencies, and SQL from a dbt manifest."""
    nodes = dbt.get("nodes") if isinstance(dbt.get("nodes"), dict) else {}
    sources = dbt.get("sources") if isinstance(dbt.get("sources"), dict) else {}

    def _node_name(node: Any) -> str:
        if not isinstance(node, dict):
            return "."
        schema = node.get("schema") if isinstance(node.get("schema"), str) else ""
        alias = node.get("alias")
        if not isinstance(alias, str) or not alias:
            raw_name = node.get("name")
            alias = raw_name if isinstance(raw_name, str) else ""
        return f"{schema}.{alias}".lower()

    def _next_nodes(node_id: str) -> list[str]:
        node = nodes.get(node_id)
        if not isinstance(node, dict):
            return []
        dep_on = node.get("depends_on")
        if not isinstance(dep_on, dict):
            return []
        dep_nodes = dep_on.get("nodes")
        if not isinstance(dep_nodes, list):
            return []
        return [n for n in dep_nodes if isinstance(n, str)]

    out: dict[str, _Read] = {}
    for node_id, node in nodes.items():
        if not isinstance(node, dict) or node.get("resource_type") != "model":
            continue
        info = _Read()

        # Walk transitively to find all declared upstream sources.
        seen: set[str] = set()
        pending = [node_id]
        while pending:
            cur = pending.pop()
            if cur in seen:
                continue
            seen.add(cur)
            src = sources.get(cur)
            if isinstance(src, dict):
                db = src.get("database") if isinstance(src.get("database"), str) else ""
                if db in declared_deps:
                    sch = src.get("schema") if isinstance(src.get("schema"), str) else ""
                    ident = src.get("identifier") if isinstance(src.get("identifier"), str) else ""
                    info.upstreams.add(f"{db}.{sch}.{ident}")
            pending.extend(_next_nodes(cur))

        # Walk to find direct (or through unexposed models) intra-dataset tables.
        seen_own: set[str] = {node_id}
        pending_own = _next_nodes(node_id)
        while pending_own:
            cur = pending_own.pop()
            if cur in seen_own:
                continue
            seen_own.add(cur)
            table_name = names.get(_node_name(nodes.get(cur)))
            if table_name is not None:
                info.own.add(table_name)
            else:
                pending_own.extend(_next_nodes(cur))

        if node.get("language") != "python":
            compiled = node.get("compiled_code")
            if isinstance(compiled, str):
                stripped = compiled.strip()
                if stripped:
                    info.sql = stripped

        out[_node_name(node)] = info
    return out


def identities(manifest: dict[str, Any], key: str) -> list[dict[str, Any]]:
    """Return identity projections of dependency/definition entries for diffing."""
    entries = manifest.get(key)
    if not isinstance(entries, list):
        return []
    out: list[dict[str, Any]] = []
    for e in entries:
        if not isinstance(e, dict):
            continue
        ds_id = e.get("id") if "id" in e else e.get("fdl:id")
        out.append(
            {
                "name": e.get("name"),
                "id": ds_id,
                ENTITIES_KEY: e.get(ENTITIES_KEY),
            }
        )
    return out

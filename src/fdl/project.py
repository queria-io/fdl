"""The dataset directory: source datapackage.json and FDL's local state."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fdl.disk import read_object, write_json
from fdl.errors import FdlError
from fdl.uuidv7 import now_v7, parse_uuid

SOURCE = "datapackage.json"
LOCKFILE = "fdl-lock.json"
STATE_DIR = ".fdl"
SETTINGS = f"{STATE_DIR}/config.json"
LEGACY_SETTINGS = {"fdl:publish": "hosts", "fdl:ducklake": "ducklake", "fdl:dbt": "dbt"}
OLD_DEPENDENCIES = ("fdl:dependencies", "fdl:definitions")
LEGACY_KEYS = set(LEGACY_SETTINGS).union(OLD_DEPENDENCIES) | {"fdl:id", "fdl:undescribed"}
OLD_DATASET_SCHEMA = "https://fdl.queria.io/schemas/dataset/v1.json"
DATASET_SCHEMA = "https://fdl.queria.io/schemas/v2/dataset.json"


def _merge_entries(doc: dict[str, Any], key: str, path: str) -> None:
    old = doc.pop(key)
    deps = doc.setdefault("dependencies", {})
    if not isinstance(old, dict) or not isinstance(deps, dict):
        raise FdlError(f"{path}: invalid dependency declarations")
    for name, value in old.items():
        if path == LOCKFILE and isinstance(value, dict):
            value.pop("entities", None)
        if deps.setdefault(name, value) != value:
            raise FdlError(f"{path}: conflicting dependency {name!r}, choose distinct aliases")


class Project:
    """A dataset directory on the author's machine."""

    def __init__(self, root: Path) -> None:
        self.root = root

    @classmethod
    def open(cls, root: Path) -> Project:
        if not (root / SOURCE).is_file():
            raise FdlError(f"{SOURCE} not found in {root}; run `fdl init` first")
        return cls(root)

    def source(self) -> dict[str, Any]:
        source = read_object(self.root / SOURCE)
        old = LEGACY_KEYS.intersection(source)
        if old:
            raise FdlError(f"{', '.join(sorted(old))} deprecated in {SOURCE}: run `fdl config migrate`")
        return source

    def settings(self) -> dict[str, Any]:
        path = self.root / SETTINGS
        if not path.exists():
            return {}
        value = read_object(path)
        _validate_settings(self, value)
        return value

    def write_settings(self, value: dict[str, Any]) -> None:
        _validate_settings(self, value)
        if "ducklake" in value:
            from fdl import ducklake

            ducklake.working_config(self.root, value)
        ignore(self, STATE_DIR)
        write_json(self.root / SETTINGS, value)

    def migrate_settings(self) -> bool:
        """Write settings first. A retry after interruption is safe."""
        source = read_object(self.root / SOURCE)
        settings = self.settings()
        lock_path = self.root / LOCKFILE
        lock = read_object(lock_path) if lock_path.exists() else {}
        if source.get("$schema") == OLD_DATASET_SCHEMA:
            source["$schema"] = DATASET_SCHEMA
        elif LEGACY_KEYS.isdisjoint(source) and "definitions" not in lock:
            return False
        for key in OLD_DEPENDENCIES:
            if key in source:
                _merge_entries(source, key, SOURCE)
        migrate_lock = "definitions" in lock
        if migrate_lock:
            from fdl.upstream import check_lockfile
            _merge_entries(lock, "definitions", LOCKFILE)
            check_lockfile(lock)
        if "fdl:id" in source:
            identity = source.pop("fdl:id")
            if not isinstance(identity, str):
                raise FdlError("invalid fdl:id")
            try:
                if str(parse_uuid(identity)) != identity.lower():
                    raise ValueError("expected a hyphenated UUID")
            except ValueError as exc:
                raise FdlError("invalid fdl:id") from exc
            if source.setdefault("id", identity) != identity:
                raise FdlError("conflicting id and fdl:id")
        if "fdl:undescribed" in source:
            if source.pop("fdl:undescribed") != "hidden":
                raise FdlError("fdl:undescribed must be hidden")
            listing = {"hideUndescribed": True}
            if settings.setdefault("listing", listing) != listing:
                raise FdlError(f"conflicting listing settings in {SETTINGS}")
        for key, section in LEGACY_SETTINGS.items():
            if key not in source:
                continue
            incoming = source.pop(key)
            if section == "hosts" and isinstance(incoming, dict):
                hosts = settings.setdefault("hosts", {})
                for name, config in incoming.items():
                    if name in hosts and hosts[name] != config:
                        raise FdlError(f"conflicting host {name!r} in {SETTINGS}")
                    hosts[name] = config
            elif section in settings and settings[section] != incoming:
                raise FdlError(f"conflicting {section} settings in {SETTINGS}")
            else:
                settings[section] = incoming
        if settings:
            self.write_settings(settings)
        if migrate_lock:
            write_json(lock_path, lock)
        self.write_source(source)
        return True

    def write_source(self, source: dict[str, Any]) -> None:
        write_json(self.root / SOURCE, source)

    def commit_dir(self, commit_id: str) -> Path:
        return self.root / STATE_DIR / "commits" / commit_id

    def head(self) -> str | None:
        path = self.root / STATE_DIR / "HEAD"
        if not path.exists():
            return None
        text = path.read_text(encoding="utf-8").strip()
        return text if text else None

    def commit_manifest(self, commit_id: str):
        from fdl import local

        return local.open_commit(self, commit_id)


def init_project(root: Path, name: str | None = None) -> None:
    """`fdl init`: create datapackage.json, README.md, and .gitignore."""
    source = root / SOURCE
    if source.exists():
        raise FdlError(f"{source} already exists")
    root.mkdir(parents=True, exist_ok=True)
    if name is None:
        name = (root.resolve().name or "dataset").lower()
    check_name(name)
    write_json(
        source,
        {
            "$schema": DATASET_SCHEMA,
            "id": str(now_v7()),
            "name": name,
            "resources": [],
        },
    )
    readme = root / "README.md"
    if not readme.exists():
        readme.write_text(f"# {name}\n", encoding="utf-8")
    gitignore = root / ".gitignore"
    if not gitignore.exists():
        gitignore.write_text(".fdl/\ntables/\n", encoding="utf-8")


def ignore(project: Project, line: str) -> None:
    """Add an entry to .gitignore if not already present."""
    path = project.root / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    target = line.strip("/")
    if not any(existing.strip("/") == target for existing in text.splitlines()):
        if text and not text.endswith("\n"):
            text += "\n"
        path.write_text(f"{text}{line}\n", encoding="utf-8")


def check_name(name: str) -> None:
    """Validate dataset and host names: lowercase ASCII letters, digits, '_' and '-'."""
    ok = bool(name) and all(
        ("a" <= c <= "z") or ("0" <= c <= "9") or c in ("_", "-") for c in name
    )
    if not ok:
        raise FdlError(
            f"invalid name {name!r}: use lowercase letters, digits, '_' and '-'"
        )


def identifier(name: str) -> bool:
    """Whether name matches `[a-z_][a-z0-9_]*`."""
    if not name:
        return False
    first = name[0]
    if not (("a" <= first <= "z") or first == "_"):
        return False
    return all(("a" <= c <= "z") or ("0" <= c <= "9") or c == "_" for c in name[1:])


def dependency_name(name: str) -> bool:
    """Valid dependency/definition key without reserved env var suffixes."""
    return identifier(name) and not any(
        name.endswith(suffix) for suffix in ("_version", "_manifest", "_token")
    )


def _validate_settings(project: Project, value: dict[str, Any]) -> None:
    from urllib.parse import urlsplit
    from jsonschema import Draft202012Validator
    from fdl import ducklake, host
    from fdl.store import check_location

    schema = read_object(Path(__file__).parent / "schemas" / "config.json")
    error = next(Draft202012Validator(schema).iter_errors(value), None)
    if error:
        key = "/".join(str(part) for part in error.path)
        raise FdlError(f"{SETTINGS}/{key}: invalid settings ({error.validator})")
    for name, cfg in value.get("hosts", {}).items():
        for address in (cfg["url"], cfg["store"]):
            if "://" in address:
                try:
                    parsed = urlsplit(address)
                except ValueError as exc:
                    raise FdlError(f"{SETTINGS}: invalid address for host {name!r}") from exc
                if parsed.username is not None or parsed.query or parsed.fragment:
                    raise FdlError(f"{SETTINGS}: host {name!r} cannot include credentials, query or fragment")
        host.root_url(cfg["url"])
        check_location(cfg["store"])
    if "ducklake" in value:
        ducklake.config(value["ducklake"])
    if "dbt" in value:
        file = (project.root / value["dbt"]["manifest"]).resolve()
        if not file.is_relative_to(project.root.resolve()):
            raise FdlError(f"{SETTINGS}/dbt: manifest outside project")

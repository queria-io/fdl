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
LEGACY_KEYS = {"fdl:publish", "fdl:ducklake", "fdl:dbt", "fdl:dependencies", "fdl:definitions", "fdl:id", "fdl:undescribed"}
DATASET_SCHEMA = "https://fdl.queria.io/schemas/v2/dataset.json"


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
        # 0.55 paired this spelling with lockfileVersion 1. Keep both files
        # untouched until the user explicitly changes dependencies.
        if (
            "fdl:dependencies" in source and "dependencies" not in source
            and (self.root / LOCKFILE).is_file()
            and read_object(self.root / LOCKFILE).get("lockfileVersion") == 1
        ):
            source["dependencies"] = source.pop("fdl:dependencies")
        old = LEGACY_KEYS.intersection(source)
        if old:
            raise FdlError(f"{', '.join(sorted(old))} unsupported in {SOURCE}")
        identity = source.get("id")
        try:
            if not isinstance(identity, str) or str(parse_uuid(identity)) != identity.lower():
                raise ValueError
        except ValueError as exc:
            raise FdlError(f"{SOURCE}/id: expected a dataset UUID") from exc
        return source

    def settings(self) -> dict[str, Any]:
        path = self.root / SETTINGS
        if not path.exists():
            return {}
        value = read_object(path)
        _validate_settings(value)
        return value

    def write_settings(self, value: dict[str, Any]) -> None:
        _validate_settings(value)
        if "ducklake" in value:
            from fdl import ducklake

            ducklake.working_config(self.root, value)
        ignore(self, STATE_DIR)
        write_json(self.root / SETTINGS, value)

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


def _validate_settings(value: dict[str, Any]) -> None:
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
        if cfg["store"].startswith(("https://", "http://")) and cfg["store"] != cfg["url"]:
            raise FdlError("gateway store and public URL must match")
    if "ducklake" in value:
        ducklake.config(value["ducklake"])

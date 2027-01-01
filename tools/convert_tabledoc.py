# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6,<7"]
# ///
"""Convert one tabledoc project in place. Review the diff before committing."""

import argparse
import json
import os
import re
import secrets
import subprocess
import sys
import time
import uuid
from functools import lru_cache
from pathlib import Path
from typing import ClassVar
from urllib.error import HTTPError
from urllib.parse import urlsplit, urlunsplit
from urllib.request import urlopen

import yaml


@lru_cache(maxsize=1)
def project_config(root):
    return yaml.safe_load((root / "dbt_project.yml").read_bytes()) or {}


@lru_cache(maxsize=1)
def model_files(manifest):
    data = json.loads(manifest.read_bytes())
    project = (data.get("metadata") or {}).get("project_name")
    files = {}
    for node in data["nodes"].values():
        cfg = node.get("config") or {}
        path = node.get("original_file_path")
        if (
            path
            and node.get("resource_type") == "model"
            and cfg.get("enabled") is not False
            and cfg.get("materialized") in ("table", "view", "incremental")
            and (project is None or node.get("package_name") == project)
        ):
            table = f"{node['schema']}.{node.get('alias') or node['name']}".lower()
            if path in files and files[path] != table:
                raise ValueError(f"{manifest}: ambiguous model {path}")
            files[path] = table
    return files


def _static_relation(root: Path, model: Path) -> str:
    """Infer literal config and the common generate_*_name macros without running dbt."""
    project = project_config(root)
    folders = next(
        (
            model.relative_to(root / base).parts[:-1]
            for base in project.get("model-paths", ["models"])
            if model.is_relative_to(root / base)
        ),
        None,
    )
    if folders is None:
        raise ValueError(f"{model}: outside dbt model paths")
    name = project["name"]
    config = {}
    tree = project.get("models") or {}
    for part in (name, *folders, model.stem):
        tree = tree.get(part) or {}
        for key in ("schema", "alias", "database", "materialized", "enabled"):
            value = tree.get("+" + key, tree.get(key))
            if value is not None and not isinstance(value, dict):
                config[key] = value
    text = model.read_text(encoding="utf-8")
    for block in re.findall(
        r"(?:\{\{\s*-?\s*|dbt\.)config\s*\((.*?)\)\s*(?:-?\}\}|$)",
        text,
        re.DOTALL | re.MULTILINE,
    ):
        for key, value in re.findall(
            r"\b(schema|alias|database|enabled|materialized)\s*=(?!>)\s*([^,\n]+)",
            block,
        ):
            value = value.strip()
            variable = re.fullmatch(r"""var\(['"]([^'"]+)['"]\)""", value)
            if variable and variable[1] in (project.get("vars") or {}):
                config[key] = project["vars"][variable[1]]
            elif value.lower() in ("true", "false"):
                config[key] = value.lower() == "true"
            elif re.fullmatch(r"""['"][^'"]+['"]""", value):
                config[key] = value[1:-1]
            else:
                raise ValueError(f"{model}: dynamic {key}, supply target/manifest.json")
    if config.get("enabled") is False or config.get("materialized", "view") not in (
        "table",
        "view",
        "incremental",
    ):
        raise ValueError(f"{model}: not a model that makes a table")
    schema = config.get("schema") or (folders[0] if folders else "main")
    database = config.get("database") or name
    alias = config.get("alias") or model.stem
    if any("{" in x for x in (schema, database, alias)):
        raise ValueError(f"{model}: dynamic relation, supply target/manifest.json")
    if (
        not config.get("alias")
        and (project.get("vars") or {}).get("public_names")
        and "mart" in folders
    ):
        for _ in range(6):
            for prefix in ("mart_", schema + "_", database + "_"):
                if alias.startswith(prefix) and len(alias) > len(prefix):
                    alias = alias[len(prefix) :]
    return f"{schema}.{alias}".lower()


def resolve(root: Path, path: Path, record: dict) -> tuple[str, Path | None]:
    """Match a table file by adjacent model path first, otherwise by its location."""
    stem = path.name.removesuffix(".tabledoc.yml")
    if record.get("name") not in (None, stem):
        raise ValueError(f"{path}: name must match {stem}")
    guide = path.with_name(stem + ".md")
    guide = guide if guide.is_file() else None
    if (root / "dbt_project.yml").is_file():
        models = [path.with_name(stem + suffix) for suffix in (".sql", ".py")]
        manifest = root / "target/manifest.json"
        if manifest.is_file():
            files = model_files(manifest)
            for model in models:
                key = model.relative_to(root).as_posix()
                if key in files:
                    return files[key], guide
        for model in models:
            if model.is_file():
                if manifest.is_file():
                    raise ValueError(
                        f"{model}: no matching enabled model in {manifest}"
                    )
                return _static_relation(root, model), guide
    parts = path.relative_to(root).parts
    if len(parts) > 2:
        raise ValueError(
            f"{path}: expected <schema>/<table>.tabledoc.yml or a sibling dbt model"
        )
    return f"{parts[0] if len(parts) == 2 else 'main'}.{stem}", guide


class Loader(getattr(yaml, "CSafeLoader", yaml.SafeLoader)):
    # Calendar dates in the source are strings.
    yaml_implicit_resolvers: ClassVar = {
        k: [entry for entry in entries if not entry[0].endswith(":timestamp")]
        for k, entries in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def construct_mapping(self, node, deep=False):
        keys = set()
        for key, _ in node.value:
            if key.tag.endswith(":merge"):
                continue
            if key.value in keys:
                raise ValueError(f"{key.start_mark}: duplicate key {key.value}")
            keys.add(key.value)
        return super().construct_mapping(node, deep)


def repository(root):
    result = subprocess.run(
        ["git", "remote", "get-url", "origin"],
        check=False,
        cwd=root,
        capture_output=True,
        text=True,
    )
    remote = result.stdout.strip()
    if not remote:
        print("warning: no origin, leaving repository unset", file=sys.stderr)
        return None
    remote = re.sub(r"^[^/@:]+@([^/:]+):", r"https://\1/", remote)
    url = urlsplit(remote)
    if not url.hostname or url.scheme not in {"http", "https", "ssh", "git"}:
        raise ValueError("Cannot derive an HTTPS repository from origin")
    host = url.hostname
    if url.scheme in {"http", "https"} and url.port:
        host += f":{url.port}"
    return urlunsplit(
        ("https", host, url.path.rstrip("/").removesuffix(".git"), "", "")
    )


def project_files(root):
    for folder, dirs, files in os.walk(root):
        here = Path(folder)
        dirs[:] = sorted(
            d
            for d in dirs
            if not d.startswith(".")
            and d not in {"target", "dbt_packages", "node_modules"}
            and not (here / d / "tabledoc.yml").exists()
            and not (here / d / ".tabledoc-export").exists()
        )
        for name in sorted(files):
            if name.endswith((".tabledoc.yml", ".md")) and not name.startswith("."):
                yield here / name


def check_vocabulary(record, path):
    if "entities" in record or "relations" in record:
        raise ValueError(f"{path}: move vocabulary definitions and relations to namespaced extensions first")
    for col in record.get("columns") or []:
        if isinstance(col, dict) and ("entity" in col or "form" in col or col.get("role") == "entity"):
            raise ValueError(f"{path}: replace entity with an explicit rdfType URI and move form to an extension")


def drop_open_end(record):
    """An `end: null` says the same as no end."""
    coverage = record.get("temporal_coverage")
    if isinstance(coverage, dict):
        record["temporal_coverage"] = {
            k: v for k, v in coverage.items() if v is not None
        }


REMOVED = {"title_reading", "issued", "distributions", "sql", "depends_on"}


def strip_removed(data, location, removed):
    if isinstance(data, list):
        for i, item in enumerate(data):
            strip_removed(item, f"{location}[{i}]", removed)
    elif isinstance(data, dict):
        for key in list(data):
            if key in REMOVED:
                removed.append(f"{location}: {key}")
                del data[key]
            else:
                strip_removed(data[key], f"{location}.{key}", removed)


def uuid7() -> str:
    """A UUIDv7 for the permanent dataset ID that table UUIDs derive from."""
    value = (time.time_ns() // 1_000_000) << 80 | secrets.randbits(80)
    value = value & ~(0xF << 76) | 7 << 76
    value = value & ~(0x3 << 62) | 0x2 << 62
    return str(uuid.UUID(int=value))


def schema_url(kind):
    return f"https://fdl.queria.io/schemas/{kind}/v1.json"


def dump(record):
    return yaml.safe_dump(record, sort_keys=False, allow_unicode=True)


def render(path, table, record, guide):
    header = {"$schema": schema_url("table"), "table": table}
    record.pop("name", None)
    output = {**header, **record}
    # Keep comments, block scalars and formatting when only the header changes.
    source = path.read_text(encoding="utf-8") if path.exists() else ""
    if source.startswith("$schema:"):
        source = source.partition("\n")[2]
    candidate = dump(header) + source
    try:
        if yaml.load(candidate, Loader=Loader) != output:
            candidate = dump(output)
    except (ValueError, yaml.YAMLError):
        candidate = dump(output)
    if guide:
        return (
            "---\n"
            + candidate
            + ("" if candidate.endswith("\n") else "\n")
            + "---\n"
            + guide.read_bytes().decode("utf-8")
        )
    return candidate


def update_links(path, body, renamed):
    def replace(match):
        target = match[1]
        if ":" in target or target.startswith("/"):
            return match[0]
        new = renamed.get(Path(os.path.abspath(path.parent / target)))
        return "](" + os.path.relpath(new, path.parent) if new else match[0]

    return re.sub(r"\]\(([^\s)#?]+)", replace, body)


def update_documents(files, outputs):
    # Link destinations are relative to the Markdown file, including in guides.
    renamed = {old: new for new, (_, sources) in outputs.items() for old in sources}
    for path in files:
        if path.suffix != ".md" or path.is_symlink():
            continue
        body = path.read_bytes().decode("utf-8")
        updated = update_links(path, body, renamed)
        if updated != body:
            if path in renamed:
                dest_path = renamed[path]
                text, sources = outputs[dest_path]
                outputs[dest_path] = (text.removesuffix(body) + updated, sources)
            else:
                outputs[path] = (updated, ())


def configure_dbt(root, records, files):
    project = root / "dbt_project.yml"
    if not project.is_file():
        return []

    dirs = [root / p for p in project_config(root).get("model-paths") or ["models"]]
    for folder in dirs:
        if folder.is_symlink():
            raise ValueError(
                f"{folder}: expand linked model directories in a disposable copy first"
            )
    # A model can have a guide without a separate table description.
    for guide in files:
        if (
            guide.suffix == ".md"
            and not guide.name.endswith(".fdl.md")
            and any(guide.is_relative_to(d) for d in dirs)
        ) and any(guide.with_suffix(ext).is_file() for ext in (".sql", ".py")):
            records.setdefault(guide.with_suffix(".tabledoc.yml"), {})
    print("Run `fdl config dbt target/manifest.json` in the build. Review compiled SQL before enabling --sql.", file=sys.stderr)
    if not (root / "target/manifest.json").exists():
        print(
            "warning: target/manifest.json unavailable, verify inferred dbt names",
            file=sys.stderr,
        )
    return dirs


def normalize_dataset_id(package):
    """Keep the root identity without touching field or attribution identifiers."""
    if "fdl:id" in package:
        legacy = package.pop("fdl:id")
        if package.setdefault("id", legacy) != legacy:
            raise ValueError("conflicting id and fdl:id")
    if "id" in package:
        if not isinstance(package["id"], str):
            raise ValueError("expected a dataset UUID")
        uuid.UUID(package["id"])


def published_id(url):
    """The dataset ID of the latest published version, which the source must keep."""

    def read(path):
        with urlopen(url.rstrip("/") + "/" + path, timeout=60) as answer:
            return json.load(answer)

    try:
        versions = read("datapackage.json")["resources"]
    except HTTPError as error:
        if error.code == 404:
            return None
        raise
    latest = max(versions, key=lambda r: tuple(map(int, r["fdl:version"].split("."))))
    descriptor = read(latest["path"])
    normalize_dataset_id(descriptor)
    return descriptor["id"]


def merge_own(root, package):
    """Move what `v2/datapackage.json` adds for FDL v2 into the source package. The
    `*.fdl.yml` files of that folder already work where they are."""
    path = root / "v2/datapackage.json"
    if not path.is_file():
        return ()
    for key, value in json.loads(path.read_bytes()).items():
        if key != "$schema" and package.setdefault(key, value) != value:
            raise ValueError(f"{path}: conflicting field {key}")
    return (path,)


def convert(root, drop, url=None):
    project_config.cache_clear()
    model_files.cache_clear()
    source = root / "tabledoc.yml"
    dest = root / "datapackage.json"
    if not source.exists() and dest.is_file():
        print("No changes.")
        return 0
    records = {}
    removed = []
    files = list(project_files(root))
    for path in [source, *(p for p in files if p.suffix == ".yml")]:
        with path.open(encoding="utf-8") as f:
            data = yaml.load(f, Loader=Loader)
        if not isinstance(data, dict):
            raise TypeError(f"{path}: expected a mapping")
        data.pop("$schema", None)
        strip_removed(data, str(path.relative_to(root)), removed)
        check_vocabulary(data, path)
        drop_open_end(data)
        records[path] = data
    for item in removed:
        print(f"removed: {item}", file=sys.stderr)
    if removed and not drop:
        print(
            "Use --drop-removed to discard these fields. No changes made.",
            file=sys.stderr,
        )
        return 1

    outputs = {}

    def plan(path, text, *old):
        if path.resolve() != path or any(p.is_symlink() for p in old):
            raise ValueError(f"refusing symlink at {path} or its source")
        if path in outputs or (
            path.exists() and path not in (dest, root / ".dbtignore")
        ):
            raise ValueError(f"destination already exists: {path}")
        outputs[path] = (text, old)

    package = json.loads(dest.read_bytes()) if dest.exists() else {}
    dataset = records.pop(source)
    for entry in dataset.pop("schemas", []):
        name = entry.pop("name")
        if not name or name.startswith(".") or Path(name).name != name:
            raise ValueError(f"invalid schema name: {name}")
        plan(
            root / "schemas" / f"{name}.fdl.yml",
            dump({"$schema": schema_url("schema"), "schema": name, **entry}),
            source,
        )
    for key, value in dataset.items():
        if key in package and package[key] != value:
            raise ValueError(f"{dest}: conflicting field {key}")
        package[key] = value
    package["$schema"] = schema_url("dataset")
    own = merge_own(root, package)
    check_vocabulary(package, dest)
    normalize_dataset_id(package)
    held = published_id(url) if url else None
    if held and package.setdefault("id", held) != held:
        raise ValueError(f"{dest}: id differs from the published {held}")
    package.setdefault("id", uuid7())
    if "repository" not in package and (url := repository(root)):
        package["repository"] = url
    build = root / "scripts/build.sh"
    if build.is_file() and re.search(
        r"""(?m)^\s*(?:export\s+)?FDL_UNDESCRIBED=["']?(?:hidden|\$\{FDL_UNDESCRIBED:-hidden\})["']?(?:\s|;|$)""",
        build.read_text(encoding="utf-8"),
    ):
        print("Run `fdl config listing --hide-undescribed` before building in each checkout.", file=sys.stderr)
    if {"fdl:dbt", "fdl:ducklake", "fdl:publish", "fdl:undescribed"} & package.keys():
        raise ValueError("move existing settings with `fdl config migrate` before converting")
    dirs = configure_dbt(root, records, files)
    plan(
        dest,
        json.dumps(package, ensure_ascii=False, indent=2, allow_nan=False) + "\n",
        source,
        *own,
    )

    for path, record in records.items():
        if "table" in record or "schema" in record:
            raise ValueError(f"{path}: target already set")
        if "tables" in path.relative_to(root).parts[:-1]:
            raise ValueError(f"{path}: FDL ignores tables directories")
        table, guide = resolve(root, path, record)
        base = path.name.removesuffix(".tabledoc.yml")
        target = path.with_name(base + (".fdl.md" if guide else ".fdl.yml"))
        other = target.with_suffix(".yml" if guide else ".md")
        if other.exists():
            raise ValueError(f"conflicting description: {other}")
        plan(
            target,
            render(path, table, record, guide),
            *(p for p in (path, guide) if p and p.exists()),
        )

    if dirs:
        ignore = root / ".dbtignore"
        rules = ignore.read_text(encoding="utf-8") if ignore.exists() else ""
        if any(
            p.suffix == ".yml" and any(p.is_relative_to(d) for d in dirs)
            for p in outputs
        ) and not any(
            line.strip().lstrip("/") in {"*.fdl.yml", "**/*.fdl.yml"}
            for line in rules.splitlines()
        ):
            plan(ignore, rules.rstrip("\n") + ("\n" if rules else "") + "*.fdl.yml\n")

    update_documents(files, outputs)
    for path, (text, _) in outputs.items():
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
    for old in {p for _, sources in outputs.values() for p in sources}:
        old.unlink()
    print("Source | Destination")
    for path, (_, sources) in outputs.items():
        print(
            ", ".join(str(p.relative_to(root)) for p in sources) or "-",
            "|",
            path.relative_to(root),
        )
    return 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("dataset", type=Path)
    parser.add_argument("--drop-removed", action="store_true")
    parser.add_argument(
        "--published",
        metavar="URL",
        help="where the dataset is already published with FDL v2, to keep its id",
    )
    args = parser.parse_args()
    try:
        return convert(args.dataset.resolve(), args.drop_removed, args.published)
    except (OSError, ValueError, KeyError, TypeError, yaml.YAMLError) as e:
        print(f"error: {e}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())

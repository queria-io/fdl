"""Files that the rows of a table point to, such as photos and map tiles.

A column with `asset: true` holds the SHA-256 of a file. The build leaves the
files in `data/assets/<SHA-256>.<extension>`, and a commit lists each one as
a resource about the tables that name it. They belong to the data.
"""

from __future__ import annotations

import copy
from pathlib import Path
from typing import Any

from fdl import checksum
from fdl.disk import sha256_file
from fdl.documents import mediatype
from fdl.errors import FdlError
from fdl.manifest import (
    ABOUT,
    ASSET,
    ASSET_FIELD,
    ROLE,
    Part,
    Snapshot,
    is_asset,
    qualified,
    scan,
    unchanged,
)
from fdl.project import Project
from fdl.sql import sql_ident

DIR = "data/assets"
# Missing files that an error shows.
EXAMPLES = 3


def local(project: Project) -> dict[str, Path]:
    """The files in the dataset directory by their path on a host."""
    directory = project.root / DIR
    out: dict[str, Path] = {}
    if not directory.is_dir():
        return out
    for entry in directory.iterdir():
        stem = entry.stem
        key = f"assets/{stem}"
        if checksum.named(key) is not None:
            out[key] = entry
    return out


def attach(
    project: Project,
    resources: list[dict[str, Any]],
    snapshots: list[Snapshot],
    part: Part | None,
    sources: Any,
) -> None:
    """Replace the assets in `resources` with the ones that the tables name.

    A file that the previous commit lists need not be in the dataset directory.
    `snapshots` has the latest version before any unpublished commit.
    """
    from fdl.profile import data as profile_data

    def _listed(resource: Any) -> bool:
        return isinstance(resource, dict) and is_asset(resource)

    resources[:] = [r for r in resources if not _listed(r)]
    earlier: list[list[dict[str, Any]]] = []
    for snap in snapshots:
        snap_res = snap.get("resources")
        if isinstance(snap_res, list):
            earlier.append(snap_res)

    if part == Part.META:
        _keep_columns(resources, earlier[0] if earlier else [])

    known: dict[str, dict[str, Any]] = {}
    for snap_res in earlier:
        for r in snap_res:
            if _listed(r) and isinstance(r.get("path"), str):
                known[r["path"]] = r

    used: dict[str, set[str]] = {}
    for resource in resources:
        cols = _columns(resource)
        if not cols:
            continue
        raw_name = resource.get("name") if isinstance(resource.get("name"), str) else ""
        name = qualified(raw_name)

        # The same data names the same files.
        same_rows: list[dict[str, Any]] | None = None
        for i, before in enumerate(earlier):
            if unchanged(snapshots[i].tables, sources.tables, raw_name) and any(
                p.get("name") == resource.get("name")
                and profile_data(p) == profile_data(resource)
                and _columns(p) == cols
                for p in before
                if isinstance(p, dict)
            ):
                same_rows = before
                break

        own: list[str] = []
        if same_rows is not None:
            for asset in same_rows:
                if not _listed(asset):
                    continue
                about_list = asset.get(ABOUT)
                if isinstance(about_list, list) and name in about_list:
                    apath = asset.get("path")
                    if isinstance(apath, str):
                        own.append(apath)

        # No files may also mean that an older FDL did not list them.
        unlisted = not own and sources.can_read(resource) and part != Part.META
        if same_rows is not None and not unlisted:
            paths = own
        else:
            try:
                source = sources.of(resource)
                paths = _read(source, resource, cols)
            except Exception as exc:
                raise FdlError(
                    f"cannot read which files the rows of table {name} name; "
                    f"its data files have to be all here, or all in the store of the host that --to names: {exc}"
                ) from exc

        for p in paths:
            used.setdefault(p, set()).add(name)

    local_files = local(project)
    missing: list[str] = []
    for path in sorted(used):
        about = sorted(used[path])
        if path in known:
            asset = copy.deepcopy(known[path])
        elif path in local_files:
            file = local_files[path]
            digest = sha256_file(file)
            if checksum.named(path) != digest:
                raise FdlError(f"the SHA-256 of {file} is {digest}")
            asset = {
                "name": path,
                "path": path,
                "bytes": file.stat().st_size,
                "hash": f"sha256:{digest}",
            }
            mt = mediatype(file)
            if mt is not None:
                asset["mediatype"] = mt
        else:
            missing.append(path)
            continue
        asset[ABOUT] = about
        asset[ROLE] = ASSET
        resources.append(asset)

    if missing:
        examples = [
            digest
            for p in missing[:EXAMPLES]
            if (digest := checksum.named(p)) is not None
        ]
        raise FdlError(
            f"{len(missing)} files that tables name are neither in {DIR} "
            f"nor in the previous commit, such as {', '.join(examples)}"
        )


def _keep_columns(
    resources: list[dict[str, Any]],
    before: list[dict[str, Any]],
) -> None:
    """Which columns name files stays as in the data that is kept."""
    for resource in resources:
        previous = next(
            (p for p in before if isinstance(p, dict) and p.get("name") == resource.get("name")),
            None,
        )
        schema = resource.get("schema")
        if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
            continue
        prev_fields = (
            previous.get("schema", {}).get("fields")
            if isinstance(previous, dict) and isinstance(previous.get("schema"), dict)
            else None
        )
        for fld in schema["fields"]:
            if not isinstance(fld, dict):
                continue
            own = (
                next(
                    (f for f in prev_fields if isinstance(f, dict) and f.get("name") == fld.get("name")),
                    None,
                )
                if isinstance(prev_fields, list)
                else None
            )
            fld.pop(ASSET_FIELD, None)
            fld.pop("asset", None)
            if isinstance(own, dict):
                if ASSET_FIELD in own:
                    fld[ASSET_FIELD] = copy.deepcopy(own[ASSET_FIELD])
                elif "asset" in own:
                    fld[ASSET_FIELD] = copy.deepcopy(own["asset"])


def _columns(resource: dict[str, Any]) -> list[str]:
    schema = resource.get("schema")
    if not isinstance(schema, dict) or not isinstance(schema.get("fields"), list):
        return []
    return [
        fld["name"]
        for fld in schema["fields"]
        if isinstance(fld, dict)
        and (fld.get(ASSET_FIELD) is True or fld.get("asset") is True)
        and isinstance(fld.get("name"), str)
    ]


def _read(source: Any, resource: dict[str, Any], columns: list[str]) -> list[str]:
    paths: list[str] = []
    name = resource.get("name")
    if not isinstance(name, str):
        raise FdlError("missing name")
    if not scan(source.tables, name):
        return paths
    relation = source.relation(resource)
    for column in columns:
        ident = sql_ident(column)
        sql = f"SELECT DISTINCT {ident} FROM {relation} WHERE {ident} IS NOT NULL"
        rows = source.db.execute(sql).fetchall()
        for (value,) in rows:
            if not isinstance(value, str):
                raise FdlError(
                    f"column {column} has a value that is not a SHA-256 in lowercase hexadecimal"
                )
            path = f"assets/{value}"
            if checksum.named(path) is None:
                raise FdlError(
                    f"column {column} has a value that is not a SHA-256 in lowercase hexadecimal"
                )
            paths.append(path)
    return paths

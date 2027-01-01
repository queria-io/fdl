"""`fdl log`, `fdl url`, `fdl diff --from`, and `fdl export --from`: reading published datasets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fdl import host as host_mod
from fdl import http_auth
from fdl import manifest as manifest_mod
from fdl.errors import FdlError
from fdl.host import Host
from fdl.http_auth import AuthKind, Scope
from fdl.project import SOURCE, Project
from fdl.uuidv7 import parse_uuid
from fdl.versions import Listed, parse_list


class Dataset:
    """A published dataset: either a local/S3 host of a project, or a reader URL."""

    def __init__(self, *, host: Host | None = None, served_url: str | None = None) -> None:
        if (host is None) == (served_url is None):
            raise FdlError("Dataset requires exactly one of host or served_url")
        self._host = host
        self._served_url = served_url

    @classmethod
    def open(
        cls,
        directory: Path,
        to: str | None = None,
        from_url: str | None = None,
    ) -> Dataset:
        """Open a published dataset from a `--from` URL or a project host (`--to`)."""
        if from_url is not None:
            return cls(served_url=host_mod.root_url(from_url))
        proj = Project.open(directory)
        return cls(host=host_mod.open_host(proj, to))

    @property
    def url(self) -> str:
        """The normalized root URL of the dataset (always ending with `/`)."""
        if self._host is not None:
            return self._host.url
        assert self._served_url is not None
        return self._served_url

    def find(self, key: str) -> bytes | None:
        """Read an object at relative `key`, returning None if absent (404)."""
        if self._host is not None:
            obj = self._host.store.read(key)
            return obj.bytes if obj is not None else None
        assert self._served_url is not None
        return http_auth.fetch(self._served_url, key, Scope.from_host())

    def _list(self) -> dict[str, Any]:
        raw = self.find(SOURCE)
        if raw is None:
            raise FdlError(f"nothing is published at {self.url}")
        return parse_list(raw)

    def manifest(self, version: str = "latest") -> dict[str, Any]:
        """Fetch and hash-verify the commit manifest of `version` (or `'latest'`)."""
        list_obj = self._list()
        try:
            versions = Listed.read(list_obj)
        except FdlError as exc:
            raise FdlError(f"no versions of FDL v2: {exc}") from exc
        wanted = Listed.find(versions, version)
        wanted.has_data()
        raw = self.find(wanted.path)
        if raw is None:
            raise FdlError(f"missing {wanted.path}")
        return wanted.verified(raw)

    def diff(self, before: str, after: str) -> list[Any]:
        """Diff two published versions of this dataset."""
        from fdl import diff as diff_mod
        from fdl import local

        a_raw = self.manifest(before)
        b_raw = self.manifest(after)
        a_snap = local.load(self.url, a_raw, self.find)
        b_snap = local.load(self.url, b_raw, self.find)
        return diff_mod.compare(a_snap, b_snap)

    def log(self) -> list[str]:
        """Return formatted version history lines, newest first."""
        list_obj = self._list()
        try:
            versions = Listed.read(list_obj)
        except FdlError as exc:
            raise FdlError(f"no versions of FDL v2: {exc}") from exc
        versions.sort(key=lambda v: v.number, reverse=True)
        resources = list_obj.get("resources") or []
        out: list[str] = []
        for version in versions:
            out.extend(_describe(version, resources[version.position]))
        return out

    def urls(self, version: str = "latest", sql: bool = False) -> list[str]:
        """Return table/catalog URLs for `version`, or DuckDB SQL statements if `sql=True`."""
        list_obj = self._list()
        try:
            versions = Listed.read(list_obj)
        except FdlError as exc:
            raise FdlError(f"no versions of FDL v2: {exc}") from exc
        wanted = Listed.find(versions, version)
        if wanted.withdrawn is not None:
            raise FdlError(f"version {wanted.number} was withdrawn: {wanted.withdrawn}")
        wanted.has_data()
        try:
            parse_uuid(wanted.commit)
        except ValueError as exc:
            raise FdlError("invalid commit ID") from exc

        entry = list_obj["resources"][wanted.position]
        catalog = entry.get("fdl:catalog") if isinstance(entry, dict) else None
        if not isinstance(catalog, str):
            raise FdlError("this dataset has no Iceberg catalog")

        manifest_bytes = self.find(wanted.path)
        if manifest_bytes is None:
            raise FdlError(f"missing {wanted.path}")
        verified = wanted.verified(manifest_bytes)
        names = [
            manifest_mod.qualified(tbl["name"])
            for tbl in manifest_mod.tables(verified)
            if isinstance(tbl.get("name"), str)
        ]

        url = self.url
        auth = http_auth.auth_kind(url, Scope.from_host()) if self._host is None else None
        pinned = f"rest/{wanted.commit}"
        served = not url.startswith("file://")
        if served and self.find(f"{pinned}/v1/config") is not None:
            endpoint = f"{url}rest" if version == "latest" else f"{url}{pinned}"
            raw_name = list_obj.get("name")
            name = raw_name if isinstance(raw_name, str) else "dataset"
            if sql:
                stmt = attach(endpoint, name, names)
                if auth is not None:
                    return [f"{secret(url, auth)}\n{stmt}"]
                return [stmt]
            return [endpoint]

        # A file:// view may point at the staging directory of an HTTP
        # host. Emit local paths only, never a URL taken from a response.
        from fdl import local, shared

        files = []
        for resource in manifest_mod.tables(verified):
            name = resource["name"]
            qualified = manifest_mod.qualified(name)
            prefix = manifest_mod.catalog_dir(wanted.commit) + qualified
            if "fdl:files" not in resource:
                key = shared.response_key(wanted.commit, name)
                data = self.find(key)
                if data is None:
                    raise FdlError(f"missing {key}")
                response = local._parse_json(data, key)
                doc = response.get("metadata") if isinstance(response, dict) else None
                location = doc.get("location") if isinstance(doc, dict) else None
                if not isinstance(location, str) or (
                    response.get("metadata-location") != location + "/metadata/v1.metadata.json"
                ):
                    raise FdlError(f"inconsistent Iceberg REST response at {key}")
                if not (url.startswith("file://") and location.endswith("/" + prefix)):
                    prefix, _ = local.table_location(url, wanted.commit, name, location)
            files.append(f"{url}{prefix}/metadata/v1.metadata.json")
        if sql:
            return [f"SELECT * FROM iceberg_scan('{_quoted(file, chr(39))}');" for file in files]
        return files


def _describe(version: Listed, entry: dict[str, Any]) -> list[str]:
    if version.withdrawn is not None:
        mark = f"  (withdrawn: {version.withdrawn})"
    elif version.expired is not None:
        mark = "  (expired)"
    else:
        mark = ""

    published = entry.get("fdl:published")
    pub_str = published if isinstance(published, str) else ""
    author = entry.get("fdl:author")
    author_name = (
        author.get("name")
        if isinstance(author, dict) and isinstance(author.get("name"), str)
        else ""
    )
    first = "  ".join([str(version.number), version.commit, pub_str, author_name]).rstrip()
    lines = [f"{first}{mark}"]

    message = entry.get("fdl:message")
    if isinstance(message, str) and message:
        for line in message.splitlines():
            lines.append(f"    {line}".rstrip())
    return lines


def attach(endpoint: str, name: str, tables: list[str]) -> str:
    """Build a DuckDB `ATTACH` statement for an Iceberg REST catalog."""
    has_main = any(t.startswith("main.") for t in tables)
    default_schema = ", DEFAULT_SCHEMA 'main'" if has_main else ""
    return (
        f'ATTACH \'x\' AS "{_quoted(name, chr(34))}" '
        f"(TYPE iceberg, ENDPOINT '{_quoted(endpoint, chr(39))}', "
        f"AUTHORIZATION_TYPE 'none', ACCESS_DELEGATION_MODE 'none'{default_schema});"
    )


def secret(url: str, auth: AuthKind) -> str:
    """Build a DuckDB `CREATE SECRET` placeholder statement for an authenticated host."""
    if auth.kind == "bearer":
        note = ""
        credentials = "BEARER_TOKEN '<FDL_TOKEN>'"
    else:
        pairs = ", ".join(
            f"'{_quoted(n, chr(39))}': '<{_quoted(n, chr(39))}>'"
            for n in auth.header_names
        )
        note = (
            "-- If this host redirects to another host, "
            "DuckDB sends these headers there too.\n"
        )
        credentials = f"EXTRA_HTTP_HEADERS MAP {{{pairs}}}"
    return (
        f"{note}CREATE SECRET fdl_auth "
        f"(TYPE http, {credentials}, SCOPE '{_quoted(url, chr(39))}');"
    )


def _quoted(text: str, quote: str) -> str:
    return text.replace(quote, quote + quote)

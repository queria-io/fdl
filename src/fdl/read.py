"""`fdl log`, `fdl url`, `fdl diff --from`, and `fdl export --from`: reading published datasets."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from fdl import host as host_mod
from fdl import http_auth
from fdl import manifest as manifest_mod
from fdl.errors import FdlError
from fdl.host import Host
from fdl.http_auth import Scope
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
        return self._resolve(version)[1]

    def _resolve(self, version: str) -> tuple[Listed, dict[str, Any]]:
        """Choose a release once, then verify the immutable descriptor."""
        list_obj = self._list()
        try:
            versions = Listed.read(list_obj)
        except FdlError as exc:
            raise FdlError(f"no versions of FDL v2: {exc}") from exc
        wanted = Listed.find(versions, version)
        try:
            parse_uuid(wanted.commit)
        except ValueError as exc:
            raise FdlError("invalid commit ID") from exc
        if wanted.path not in (
            manifest_mod.manifest_name(wanted.commit),
            manifest_mod.legacy_manifest_name(wanted.commit),
        ):
            raise FdlError(f"unsupported manifest path: {wanted.path}")
        raw = self.find(wanted.path)
        if raw is None:
            raise FdlError(f"missing {wanted.path}")
        return wanted, wanted.verified(raw)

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

    def urls(self, version: str = "latest") -> dict[str, str]:
        """Resolve a release to immutable URLs, including file-only packages."""
        release, descriptor = self._resolve(version)
        result = {
            "version": str(release.number),
            "commit": release.commit,
            "manifest": self.url + release.path,
        }
        if manifest_mod.tables(descriptor):
            pinned = f"rest/{release.commit}"
            if self.find(f"{pinned}/v1/config") is None:
                raise FdlError(f"missing {pinned}/v1/config")
            result["catalog"] = self.url + pinned
        return result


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

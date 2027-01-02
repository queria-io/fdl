"""SemVer ordering and the dependency grammar shared with FDL JS."""

from __future__ import annotations

from dataclasses import dataclass
import re

from fdl import _core

_VERSION_RE = re.compile(
    r"^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def _pre_key(pre: str) -> tuple[tuple[int, int | str], ...]:
    parts: list[tuple[int, int | str]] = []
    for ident in pre.split("."):
        if ident.isdigit():
            parts.append((0, int(ident)))
        else:
            parts.append((1, ident))
    return tuple(parts)


@dataclass(frozen=True)
class Version:
    """A SemVer 2.0.0 version."""

    major: int
    minor: int
    patch: int
    pre: str = ""
    build: str = ""

    @classmethod
    def parse(cls, text: str) -> Version:
        m = _VERSION_RE.match(text.strip())
        if not m:
            raise ValueError(f"invalid semver version: {text!r}")
        pre = m.group(4) or ""
        if pre:
            for ident in pre.split("."):
                if ident.isdigit() and len(ident) > 1 and ident.startswith("0"):
                    raise ValueError(f"invalid semver prerelease: {text!r}")
        return cls(
            major=int(m.group(1)),
            minor=int(m.group(2)),
            patch=int(m.group(3)),
            pre=pre,
            build=m.group(5) or "",
        )

    def is_portable(self) -> bool:
        """Dependency versions must round-trip through JavaScript numbers."""
        return _core.portable(str(self))

    def _cmp_key(self) -> tuple[int, int, int, int, tuple[tuple[int, int | str], ...]]:
        # Absence of prerelease has higher precedence than any prerelease.
        return (
            self.major,
            self.minor,
            self.patch,
            1 if not self.pre else 0,
            _pre_key(self.pre) if self.pre else (),
        )

    def __lt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() < other._cmp_key()

    def __le__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() <= other._cmp_key()

    def __gt__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() > other._cmp_key()

    def __ge__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() >= other._cmp_key()

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, Version):
            return NotImplemented
        return self._cmp_key() == other._cmp_key()

    def __hash__(self) -> int:
        return hash(self._cmp_key())

    def __str__(self) -> str:
        s = f"{self.major}.{self.minor}.{self.patch}"
        if self.pre:
            s += f"-{self.pre}"
        if self.build:
            s += f"+{self.build}"
        return s


@dataclass(frozen=True)
class VersionReq:
    """A dependency requirement validated by the shared reader."""

    raw: str

    @classmethod
    def parse(cls, text: str) -> VersionReq:
        _core.requirement(text)
        return cls(text)

    def matches(self, version: Version) -> bool:
        return _core.matches(self.raw, str(version))

    def __str__(self) -> str:
        return self.raw

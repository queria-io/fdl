"""Semantic Versioning 2.0.0 parsing, ordering, and range matching (Rust semver compatible)."""

from __future__ import annotations

from dataclasses import dataclass
import re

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


_COMP_RE = re.compile(
    r"^(>=|<=|>|<|=|\^|~)?\s*"
    r"(\*|x|X|0|[1-9][0-9]*)"
    r"(?:\.(\*|x|X|0|[1-9][0-9]*))?"
    r"(?:\.(\*|x|X|0|[1-9][0-9]*))?"
    r"(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
    r"(?:\+([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?$"
)


def _is_wild(tok: str | None) -> bool:
    return tok in (None, "*", "x", "X")


@dataclass(frozen=True)
class _Comparator:
    op: str
    major: int | None
    minor: int | None
    patch: int | None
    pre: str

    def matches(self, v: Version) -> bool:
        if self.op == "*":
            return not v.pre
        assert self.major is not None
        if self.op == "=":
            if v.major != self.major:
                return False
            if self.minor is not None and v.minor != self.minor:
                return False
            if self.patch is not None and v.patch != self.patch:
                return False
            return v.pre == self.pre
        if self.op == ">":
            if self.minor is None:
                return v.major > self.major and not v.pre
            if self.patch is None:
                return (v.major, v.minor) > (self.major, self.minor) and not v.pre
            target = Version(self.major, self.minor, self.patch, self.pre)
            if v.pre and not (v.major == target.major and v.minor == target.minor and v.patch == target.patch and self.pre):
                return False
            return v > target
        if self.op == ">=":
            target = Version(self.major, self.minor or 0, self.patch or 0, self.pre)
            if v.pre and not (v.major == target.major and v.minor == target.minor and v.patch == target.patch and self.pre):
                return False
            return v >= target
        if self.op == "<":
            target = Version(self.major, self.minor or 0, self.patch or 0, self.pre)
            if v.pre and not (v.major == target.major and v.minor == target.minor and v.patch == target.patch and self.pre):
                return False
            return v < target
        if self.op == "<=":
            if self.minor is None:
                return v.major <= self.major and not v.pre
            if self.patch is None:
                return (v.major, v.minor) <= (self.major, self.minor) and not v.pre
            target = Version(self.major, self.minor, self.patch, self.pre)
            if v.pre and not (v.major == target.major and v.minor == target.minor and v.patch == target.patch and self.pre):
                return False
            return v <= target
        if self.op == "~":
            lower = Version(self.major, self.minor or 0, self.patch or 0, self.pre)
            if v.pre and not (v.major == lower.major and v.minor == lower.minor and v.patch == lower.patch and self.pre):
                return False
            if v < lower:
                return False
            if self.minor is None:
                return v.major == self.major
            return v.major == self.major and v.minor == self.minor
        if self.op == "^":
            lower = Version(self.major, self.minor or 0, self.patch or 0, self.pre)
            if v.pre and not (v.major == lower.major and v.minor == lower.minor and v.patch == lower.patch and self.pre):
                return False
            if v < lower:
                return False
            if self.major > 0:
                return v.major == self.major
            if self.minor is None:
                return v.major == 0
            if self.minor > 0:
                return v.major == 0 and v.minor == self.minor
            if self.patch is None:
                return v.major == 0 and v.minor == 0
            return v.major == 0 and v.minor == 0 and v.patch == self.patch
        return False


class VersionReq:
    """SemVer version requirement (comma-separated comparators, default caret)."""

    def __init__(self, comparators: list[_Comparator], raw: str) -> None:
        self.comparators = comparators
        self.raw = raw

    @classmethod
    def parse(cls, text: str) -> VersionReq:
        raw = text.strip()
        if not raw:
            raise ValueError("empty version requirement")
        parts = [p.strip() for p in raw.split(",")]
        comps: list[_Comparator] = []
        for part in parts:
            if not part:
                raise ValueError(f"invalid version requirement: {text!r}")
            m = _COMP_RE.match(part)
            if not m:
                raise ValueError(f"invalid version requirement: {text!r}")
            op = m.group(1)
            maj_s, min_s, pat_s, pre = m.group(2), m.group(3), m.group(4), m.group(5) or ""
            if _is_wild(maj_s):
                if op not in (None, "="):
                    raise ValueError(f"invalid wildcard comparator: {part!r}")
                comps.append(_Comparator("*", None, None, None, ""))
                continue
            major = int(maj_s)
            minor = None if _is_wild(min_s) else int(min_s)
            patch = None if _is_wild(pat_s) else int(pat_s)
            if op is None:
                op = "^"
            comps.append(_Comparator(op, major, minor, patch, pre))
        return cls(comps, raw)

    def matches(self, version: Version) -> bool:
        return all(c.matches(version) for c in self.comparators)

    def __str__(self) -> str:
        return self.raw

"""The author, message, and source commit recorded by `fdl commit`."""

from __future__ import annotations

from dataclasses import dataclass
import os
import subprocess
from typing import TYPE_CHECKING

from fdl.errors import FdlError

if TYPE_CHECKING:
    from fdl.project import Project


@dataclass
class Authorship:
    name: str
    email: str | None = None
    message: str | None = None
    git_head: str | None = None


def read_authorship(project: Project, message: list[str]) -> Authorship:
    """Read authorship metadata from environment variables and Git."""
    name = _env_nonempty("FDL_AUTHOR_NAME") or _git(project, ["config", "user.name"])
    if not name:
        raise FdlError("no author name: set FDL_AUTHOR_NAME or Git's user.name")
    joined = "\n\n".join(message).strip()
    return Authorship(
        name=name,
        # Manifests are public, so Git's user.email is never copied.
        email=_env_nonempty("FDL_AUTHOR_EMAIL"),
        message=joined if joined else None,
        git_head=_git(project, ["rev-parse", "--verify", "HEAD"]),
    )


def _env_nonempty(name: str) -> str | None:
    val = os.environ.get(name, "").strip()
    return val if val else None


def _git(project: Project, args: list[str]) -> str | None:
    try:
        out = subprocess.run(
            ["git", "-C", str(project.root), *args],
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
    except OSError:
        return None
    text = out.stdout.strip()
    return text if out.returncode == 0 and text else None

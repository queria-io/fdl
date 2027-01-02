"""The documents of a dataset: guides, listed files and what they link to."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
import re
import subprocess
from typing import Any

from fdl.descriptions.rules import is_valid_bcp47
from fdl.errors import FdlError
from fdl.manifest import SOURCE_PATH

_LINK_RE = re.compile(
    r'\]\(\s*<([^>\n]+)|\]\(\s*([^)\s<>]+)|\bsrc\s*=\s*["\']([^"\']+)'
)
_SCHEME_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.\-]*:")


@dataclass
class Document:
    """A file to distribute."""

    # Relative to the dataset. Links between documents resolve against it.
    path: Path
    # The schemas and tables that it was given for, and "" for the dataset.
    # Empty if it is only linked from another document.
    about: list[str] = field(default_factory=list)
    role: str | None = None
    # The documents that it links to.
    links: set[Path] = field(default_factory=set)
    # What to distribute if not the file as it is.
    body: str | None = None
    resource: dict[str, Any] | None = None
    # The guide that it translates, and the language that it is in.
    translation: tuple[Path, str] | None = None


def _translated(guide: str, file: str) -> str | None:
    """The language of `file` if it is named as a translation of `guide`:
    `README.ja.md` for `README.md`, `sales.fdl.ja.md` for `sales.fdl.md`.
    """
    if not guide.endswith("md"):
        return None
    prefix = guide[:-2]
    if not file.startswith(prefix):
        return None
    rest = file[len(prefix) :]
    if not rest.endswith(".md"):
        return None
    tag = rest[:-3]
    if not tag:
        return None
    # Languages of three letters include `old`, `new` and `tmp`, which name copies
    # that are not meant for others.
    primary = tag.split("-", 1)[0]
    if len(primary) == 2 and is_valid_bcp47(tag):
        return tag
    return None


@dataclass
class _Named:
    about: list[str] = field(default_factory=list)
    role: str | None = None


def _relative(path: Path) -> Path | None:
    if path.is_absolute() or path.drive or path.root:
        return None
    parts: list[str] = []
    for part in path.parts:
        if part == ".":
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
        elif part.startswith("."):
            return None
        else:
            parts.append(part)
    return Path(*parts) if parts else Path()


def _real_path(path: Path) -> Path | None:
    try:
        return path.resolve(strict=True)
    except OSError:
        return None


class Documents:
    """Collector and link-checker for dataset documents and guides."""

    def __init__(self) -> None:
        self.named: dict[Path, _Named] = {}
        self.pending: deque[tuple[Path, str]] = deque()
        self.guides: dict[str, str] = {}
        self.bodies: dict[Path, str] = {}

    def has_guide(self, subject: str) -> bool:
        return subject in self.guides

    def _name(
        self,
        path: Path,
        subject: str,
        role: str | None,
        origin: str,
        report: Any,
    ) -> None:
        local = _relative(path)
        if local is None:
            report.errors.append(
                f"{origin}: hidden path or outside dataset: {path}"
            )
            return
        named = self.named.setdefault(local, _Named())
        if subject not in named.about:
            named.about.append(subject)
        if named.role is None:
            named.role = role
        self.pending.append((local, origin))

    def guide(
        self,
        subject: str,
        path: Path,
        body: str | None,
        origin: str,
        report: Any,
    ) -> None:
        if subject in self.guides:
            first = self.guides[subject]
            report.errors.append(
                f"{origin}: duplicate guide for {subject} (also {first})"
            )
        else:
            self.guides[subject] = origin
        if body is not None:
            self.bodies[path] = body
        self._name(path, subject, "guide", origin, report)

    def list(
        self,
        subject: str,
        record: Any,
        origin: str,
        report: Any,
    ) -> None:
        if not isinstance(record, dict):
            return
        image = record.get("image")
        if isinstance(image, str):
            self._name(Path(image), subject, "image", f"{origin}.image", report)
        key = "resources" if subject and "resources" in record else "documents"
        if key == "resources" and "documents" in record:
            report.errors.append(f"{origin}: declare only resources")
        docs = record.get(key)
        if isinstance(docs, list):
            for i, value in enumerate(docs):
                if not isinstance(value, str):
                    continue
                path = Path(value)
                label = f"{origin}.{key}[{i}]"
                if path.name == "README.md":
                    self.guide(subject, path, None, label, report)
                else:
                    self._name(path, subject, None, label, report)

    def check(
        self,
        root: Path,
        subjects: Iterable[str],
        report: Any,
        *,
        files: Iterable[dict[str, Any]] = (),
    ) -> list[Document]:
        """Follow the links and return every file to distribute."""
        found: dict[Path, Document] = {}
        # The files beside a guide that are named as its translations.
        translations: dict[Path, tuple[Path, str]] = {}
        # Path compares without case on Windows; the order has to be the same everywhere.
        guide_paths = sorted(
            (path for path, n in self.named.items() if n.role == "guide"), key=Path.as_posix
        )
        for guide in guide_paths:
            parent = guide.parent
            gname = guide.name
            if not gname:
                continue
            target_dir = root / parent
            beside: list[str] = []
            try:
                if target_dir.is_dir():
                    beside = sorted(entry.name for entry in target_dir.iterdir())
            except OSError:
                beside = []
            for fname in beside:
                language = _translated(gname, fname)
                if language is not None:
                    tpath = parent / fname
                    self.pending.append((tpath, str(tpath)))
                    translations[tpath] = (guide, language)

        for subject in subjects:
            candidate = Path(subject.replace(".", "/")) / "README.md"
            if candidate not in self.named and (root / candidate).is_file():
                report.warnings.append(
                    f"{candidate}: unlisted README; list it in documents"
                )

        # Opaque resources may be linked by guides, but never interpret their bytes.
        used = {p.as_posix().casefold() for p in (*self.named, *translations)}
        for info in files:
            path = Path(info[SOURCE_PATH])
            key = path.as_posix().casefold()
            if key in used:
                report.errors.append(f"duplicate resource path: {path}")
                continue
            used.add(key)
            found[path] = Document(path=path, resource=info)

        while self.pending:
            path, origin = self.pending.popleft()
            if path in found:
                continue
            file = root / path
            # Datasets can share a folder of guides through a link, unlike other files. A
            # translation has to be one of the real guide too, not a link to another file.
            shared = path in self.bodies
            if not shared and path in translations:
                guide_path, _ = translations[path]
                has_guide_body = guide_path in self.bodies or (
                    guide_path in found and found[guide_path].body is not None
                )
                if has_guide_body:
                    real_guide = _real_path(root / guide_path)
                    real_file = _real_path(file)
                    if (
                        real_guide is not None
                        and real_file is not None
                        and real_guide.parent == real_file.parent
                        and _translated(real_guide.name, real_file.name) is not None
                    ):
                        shared = True

            abs_file = _real_path(file)
            if abs_file is not None and not shared:
                try:
                    rel_inside = abs_file.relative_to(root)
                except ValueError:
                    rel_inside = None
                if rel_inside is None or _relative(rel_inside) is None:
                    report.errors.append(
                        f"{origin}: {path} is hidden or outside dataset"
                    )
                    continue

            if not file.is_file():
                if path in self.named:
                    report.errors.append(f"{origin}: missing document {path}")
                elif not file.is_dir():
                    report.warnings.append(f"{origin}: broken link to {path}")
                continue

            named = self.named.pop(path, _Named())
            body = self.bodies.pop(path, None)
            trans = translations.pop(path, None)
            if named.role is not None:
                trans = None
            document = Document(
                path=path,
                about=named.about,
                role=named.role,
                links=set(),
                # The front matter was replaced by empty lines.
                body=body.lstrip() if body is not None else None,
                translation=trans,
            )
            found[path] = document

            if path.suffix.lower() != ".md":
                continue

            if body is not None:
                text = body
            else:
                try:
                    text = file.read_text(encoding="utf-8")
                except OSError as exc:
                    report.errors.append(f"{path}: {exc}")
                    continue

            fdl = ".fdl." in str(path)
            if fdl and found[path].translation is not None and text.startswith("---"):
                report.errors.append(
                    f"{path}: a translation of a guide takes no front matter"
                )

            links: set[Path] = set()
            offset = 0
            line = 1
            for m in _LINK_RE.finditer(text):
                start = m.start()
                line += text[offset:start].count("\n")
                offset = start
                raw_target = m.group(1) or m.group(2) or m.group(3) or ""
                target = re.split(r"[?#]", raw_target, maxsplit=1)[0]
                if not target or target.startswith("/") or _SCHEME_RE.match(target):
                    continue
                at = f"{path}:{line}"
                nxt = _relative(path.parent / target)
                if nxt is not None:
                    links.add(nxt)
                    self.pending.append((nxt, at))
                else:
                    report.errors.append(
                        f"{at}: hidden link or outside dataset: {target}"
                    )
            found[path].links = links

        try:
            ignored_paths = _ignored(root, list(found.keys()))
        except Exception as exc:
            report.errors.append(f"cannot tell which documents Git ignores: {exc}")
            ignored_paths = []

        for path in ignored_paths:
            # What nobody listed may not be meant for others.
            if not found[path].about and not found[path].resource:
                report.warnings.append(
                    f"{path}: ignored by Git, so it is not distributed"
                )
                found.pop(path, None)
            else:
                report.warnings.append(f"{path}: ignored by Git")

        present = set(found.keys())
        for document in found.values():
            document.links = {p for p in document.links if p in present}
            # Readers find a translation by its guide, also if `documents` lists it.
            if document.translation is not None:
                document.about.clear()

        # What only a file that is left out links to is left out too.
        pending_reach = [
            path
            for path, d in found.items()
            if d.about or d.translation is not None or d.resource
        ]
        reached: set[Path] = set()
        while pending_reach:
            p = pending_reach.pop()
            if p not in reached:
                reached.add(p)
                pending_reach.extend(found[p].links)

        # Published links identify resources by name, not by developer path.
        aliases = {p: Path(d.resource["name"]) for p, d in found.items() if d.resource}
        for doc in found.values():
            doc.links = {aliases.get(link, link) for link in doc.links}
        return [found[p] for p in sorted(found, key=Path.as_posix) if p in reached]


def _ignored(root: Path, paths: list[Path]) -> list[Path]:
    """Which of these files Git ignores. Fails if there is a repository that cannot
    be asked, since the files would be public.
    """
    # Git takes no path beyond a symbolic link, and a link to an ignored file
    # is not ignored itself, so ask for the link and for what it leads to. It
    # takes no path in a submodule either, so ask each repository for what is
    # in it, and the repository around it for its directory.
    asked: dict[Path, dict[Path, set[Path]]] = {}
    for path in paths:
        file = root / path
        parent = file.parent.resolve(strict=True)
        fname = file.name
        if not fname:
            raise FdlError("no file name")
        for real_start in (parent / fname, file.resolve(strict=True)):
            real = real_start
            while True:
                repo: Path | None = None
                for ancestor in real.parents:
                    git = ancestor / ".git"
                    if git.is_file() or (git / "HEAD").exists():
                        repo = ancestor
                        break
                if repo is None:
                    break
                inside = real.relative_to(repo)
                asked.setdefault(repo, {}).setdefault(inside, set()).add(path)
                real = repo

    found: set[Path] = set()
    for repository, repo_asked in asked.items():
        for ignored_rel in _check_ignore(repository, list(repo_asked.keys())):
            found.update(repo_asked.get(ignored_rel, ()))
    return sorted(found, key=Path.as_posix)


def _check_ignore(repository: Path, paths: list[Path]) -> list[Path]:
    if not paths:
        return []
    stdin_bytes = b"".join(str(p).encode("utf-8") + b"\0" for p in paths)
    try:
        proc = subprocess.run(
            ["git", "check-ignore", "-z", "--stdin"],
            cwd=repository,
            input=stdin_bytes,
            capture_output=True,
            check=False,
        )
    except OSError as exc:
        raise FdlError(str(exc)) from exc
    # 1 means that none is ignored.
    if proc.returncode not in (0, 1):
        raise FdlError(proc.stderr.decode("utf-8", errors="replace").strip())
    stdout = proc.stdout.decode("utf-8")
    return [Path(name) for name in stdout.split("\0") if name]

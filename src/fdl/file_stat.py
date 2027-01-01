"""Optional local observations of files hashed by a previous draft."""

from __future__ import annotations

import json
import os
from pathlib import Path
import stat
import tempfile

from fdl.project import STATE_DIR


class Observations:
    def __init__(self, root: Path):
        self.enabled = os.name == "posix" and os.getenv("FDL_TRUST_FILE_STAT") == "1"
        self.path = root / STATE_DIR / "file-stat.json"
        self.previous: dict = {}
        self.current: dict = {}
        if self.enabled:
            try:
                data = json.loads(self.path.read_bytes())
                if isinstance(data, dict):
                    self.previous = data
            except (OSError, ValueError, RecursionError):
                pass

    def stamp(self, path: Path) -> list[int] | None:
        if not self.enabled:
            return None
        try:
            s = path.lstat()
        except OSError:
            return None
        if not stat.S_ISREG(s.st_mode) or not s.st_ino:
            return None
        return [s.st_dev, s.st_ino, s.st_size, s.st_mtime_ns, s.st_ctime_ns]

    def matches(self, key: str, digest: str, stamp: list[int] | None) -> bool:
        return stamp is not None and self.previous.get(key) == [digest, stamp]

    def record(self, path: Path, key: str, digest: str, before: list[int] | None) -> bool:
        if before is not None and before == self.stamp(path):
            self.current[key] = [digest, before]
            return True
        return False

    def save(self) -> None:
        if self.current == self.previous:
            return
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=self.path.parent) as folder:
                tmp = Path(folder) / "observations"
                tmp.write_text(json.dumps(self.current), encoding="utf-8")
                os.replace(tmp, self.path)
        except OSError:
            pass  # The next draft can always read the files again.

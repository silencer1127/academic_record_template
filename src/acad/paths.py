"""Locations of a record folder's top-level folders."""

from pathlib import Path


class NotARecord(FileNotFoundError):
    """No record folder around the current folder. The command line prints only the message."""


def find_root(start: Path | None = None) -> Path:
    """Return the record folder: the nearest ancestor whose data/ holds a profile.yaml."""
    here = (start or Path.cwd()).resolve()
    for candidate in (here, *here.parents):
        if (candidate / "data" / "profile.yaml").is_file():
            return candidate
    raise NotARecord(
        f"Not inside an academic record folder (no data/profile.yaml from {here} upward); "
        "`acad init <folder>` creates one."
    )


class Paths:
    """All standard folders, resolved against the record folder."""

    def __init__(self, root: Path | None = None) -> None:
        self.root = root or find_root()
        self.data = self.root / "data"
        self.publications = self.data / "publications"
        self.talks = self.data / "talks"
        self.metrics = self.data / "metrics"
        self.files = self.root / "files"
        self.build = self.root / "build"
        self.cv = self.root / "cv"

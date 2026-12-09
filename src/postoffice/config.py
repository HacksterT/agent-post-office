"""Configuration: where the post office keeps its data."""

import os
from pathlib import Path

STORE_FILE = "postoffice.db"


class StrandedStore(Exception):
    """The live store is still in ~/PostOffice, but the data home is the checkout's."""

    def __init__(self, legacy: Path, new: Path) -> None:
        super().__init__(
            f"the store is still in {legacy}, but the data home is now {new}:"
            " move it as docs/setup.md describes,"
            f" or set POSTOFFICE_HOME={legacy}"
        )


def checkout_root(package_dir: Path) -> Path | None:
    """Return the checkout the package runs from, or None for any other install.

    A checkout is `<root>/src/postoffice` with `pyproject.toml` and `.git` (a
    folder, or a file as in a git worktree) at `<root>`. It only looks at the
    layout: nothing is created, opened or run.
    """
    if package_dir.name != "postoffice" or package_dir.parent.name != "src":
        return None
    root = package_dir.parent.parent
    git = root / ".git"
    if not (root / "pyproject.toml").is_file() or not (git.is_dir() or git.is_file()):
        return None
    return root


def legacy_home() -> Path:
    """Return `~/PostOffice`, the data home of any install that is not a checkout."""
    return Path.home() / "PostOffice"


def data_home() -> Path:
    """Return the data home: $POSTOFFICE_HOME if set, else `<checkout>/data`
    when the package runs from a checkout, else ~/PostOffice.

    Only computes the path; nothing is created.
    """
    home = os.environ.get("POSTOFFICE_HOME")
    if home:
        return Path(home)
    root = checkout_root(Path(__file__).resolve().parent)
    return root / "data" if root is not None else legacy_home()


def store_home() -> Path:
    """Return the data home for a command that opens the store.

    Raises `StrandedStore` when the default is the checkout's `data/`, which
    has no store, while ~/PostOffice still has one: a pull must not quietly
    start an empty store. Nothing is created.
    """
    home = data_home()
    if os.environ.get("POSTOFFICE_HOME"):
        return home
    legacy = legacy_home()
    if (
        home != legacy
        and not (home / STORE_FILE).is_file()
        and (legacy / STORE_FILE).is_file()
    ):
        raise StrandedStore(legacy, home)
    return home

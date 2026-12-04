"""The shim's save_to path rules and write, without a server."""

import os
import subprocess
from pathlib import Path

import pytest

from postoffice.shim import SaveError, resolve_save_to, write_file


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    top = tmp_path / "repo"
    top.mkdir()
    subprocess.run(["git", "init", "-q", str(top)], check=True)
    (top / "docs").mkdir()
    return top.resolve()


@pytest.fixture
def outside(tmp_path: Path) -> Path:
    directory = tmp_path / "outside"
    directory.mkdir()
    (directory / "target.md").write_text("outside\n")
    return directory.resolve()


def snapshot(*roots: Path) -> dict[str, bytes | None]:
    """Map every path under `roots` to its bytes (None for a directory or link)."""
    found: dict[str, bytes | None] = {}
    for root in roots:
        for path in sorted(root.rglob("*")):
            plain = path.is_file() and not path.is_symlink()
            found[str(path)] = path.read_bytes() if plain else None
    return found


def save(top: Path | None, save_to: str, data: bytes, overwrite: bool = False) -> Path:
    target = resolve_save_to(None if top is None else str(top), save_to, overwrite)
    write_file(target, data, overwrite)
    return target


def test_writes_a_new_file(repo):
    target = save(repo, "docs/received.md", b"hello\n")
    assert target == repo / "docs" / "received.md"
    assert target.read_bytes() == b"hello\n"


def test_top_level_given_through_a_symlink(repo, tmp_path):
    link = tmp_path / "repo-link"
    link.symlink_to(repo)
    assert save(link, "new.md", b"x") == repo / "new.md"


@pytest.mark.parametrize(
    "save_to",
    [
        "../outside.md",
        "docs/../../outside.md",
        "",
        ".",
        "docs",
        ".git/config",
        ".git/hooks/pre-commit",
        ".GIT/config",
        "missing/received.md",
    ],
)
def test_refused_paths_leave_the_filesystem_unchanged(repo, outside, save_to):
    before = snapshot(repo.parent)
    with pytest.raises(SaveError):
        save(repo, save_to, b"payload")
    assert snapshot(repo.parent) == before


def test_absolute_paths_are_refused(repo, outside):
    before = snapshot(repo.parent)
    for save_to in (str(outside / "new.md"), str(repo / "docs" / "new.md")):
        with pytest.raises(SaveError, match="relative"):
            save(repo, save_to, b"payload")
    assert snapshot(repo.parent) == before


def test_symlinked_file_escaping_the_repo_is_refused(repo, outside):
    (repo / "docs" / "link.md").symlink_to(outside / "target.md")
    (repo / "dangling.md").symlink_to(outside / "new.md")
    before = snapshot(repo.parent)
    for save_to in ("docs/link.md", "dangling.md"):
        for overwrite in (False, True):
            with pytest.raises(SaveError, match="outside the repo"):
                save(repo, save_to, b"payload", overwrite)
    assert snapshot(repo.parent) == before
    assert not (outside / "new.md").exists()


def test_symlinked_directory_escaping_the_repo_is_refused(repo, outside):
    (repo / "out").symlink_to(outside)
    before = snapshot(repo.parent)
    for save_to in ("out/new.md", "out/target.md"):
        with pytest.raises(SaveError, match="outside the repo"):
            save(repo, save_to, b"payload", overwrite=True)
    assert snapshot(repo.parent) == before


def test_symlink_into_git_is_refused(repo):
    (repo / "hooks").symlink_to(repo / ".git" / "hooks")
    with pytest.raises(SaveError, match=".git"):
        save(repo, "hooks/pre-commit", b"payload")
    assert not (repo / ".git" / "hooks" / "pre-commit").exists()


def test_existing_file_needs_overwrite(repo):
    existing = repo / "docs" / "existing.md"
    existing.write_bytes(b"old")
    with pytest.raises(SaveError, match="overwrite"):
        save(repo, "docs/existing.md", b"new")
    assert existing.read_bytes() == b"old"
    save(repo, "docs/existing.md", b"new", overwrite=True)
    assert existing.read_bytes() == b"new"


def test_overwrite_never_replaces_a_directory(repo):
    with pytest.raises(SaveError, match="directory"):
        save(repo, "docs", b"new", overwrite=True)
    assert (repo / "docs").is_dir()


def test_file_appearing_after_the_check_is_refused(repo):
    target = resolve_save_to(str(repo), "docs/race.md", False)
    target.write_bytes(b"raced")
    with pytest.raises(SaveError, match="exists"):
        write_file(target, b"new", False)
    assert target.read_bytes() == b"raced"


def test_symlink_appearing_after_the_check_is_not_followed(repo, outside):
    target = resolve_save_to(str(repo), "docs/race.md", True)
    os.symlink(outside / "target.md", target)
    with pytest.raises(SaveError):
        write_file(target, b"new", True)
    assert (outside / "target.md").read_bytes() == b"outside\n"


def test_outside_a_git_repo_is_an_error(tmp_path):
    with pytest.raises(SaveError, match="git repo"):
        save(None, "received.md", b"payload")
    assert not (tmp_path / "received.md").exists()

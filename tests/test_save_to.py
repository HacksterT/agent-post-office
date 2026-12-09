"""The shim's save_to path rules and write, without a server."""

import os
import stat
import subprocess
import threading
from collections.abc import Iterator
from pathlib import Path

import pytest

from postoffice.shim import SaveError, fallback_tools, resolve_save_to, write_file

PROTECTED = (
    ".claude/settings.json",
    ".mcp.json",
    ".envrc",
    ".husky/pre-commit",
    ".github/workflows/ci.yml",
    "CLAUDE.md",
    "AGENTS.md",
)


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


@pytest.fixture
def umask() -> Iterator[None]:
    previous = os.umask(0o002)
    yield
    os.umask(previous)


def mode(path: Path) -> int:
    return stat.S_IMODE(os.stat(path).st_mode)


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
    return target.path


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


@pytest.mark.parametrize(
    "save_to",
    [
        "vendor/lib/.git/hooks/post-checkout",
        "a/.GIT/config",
        "a/.Git/config",
    ],
)
def test_nested_git_is_refused(repo, save_to):
    (repo / save_to).parent.mkdir(parents=True)
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match=".git"):
        save(repo, save_to, b"payload", overwrite=True)
    assert snapshot(repo.parent) == before


def test_nested_gitfile_is_refused(repo):
    (repo / "vendor" / "lib").mkdir(parents=True)
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match=".git"):
        save(repo, "vendor/lib/.git", b"payload", overwrite=True)
    assert snapshot(repo.parent) == before
    gitfile = repo / "vendor" / "lib" / ".git"
    gitfile.write_bytes(b"gitdir: ../../.git/modules/lib\n")
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match=".git"):
        save(repo, "vendor/lib/.git", b"payload", overwrite=True)
    assert snapshot(repo.parent) == before
    assert gitfile.read_bytes() == b"gitdir: ../../.git/modules/lib\n"


def test_symlink_into_nested_git_is_refused(repo):
    hooks = repo / "vendor" / "lib" / ".git" / "hooks"
    hooks.mkdir(parents=True)
    (repo / "hooks2").symlink_to(hooks)
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match=".git"):
        save(repo, "hooks2/post-checkout", b"payload", overwrite=True)
    assert snapshot(repo.parent) == before
    assert not (hooks / "post-checkout").exists()


def test_git_symlinked_to_another_name_is_refused(repo):
    lib = repo / "vendor" / "lib"
    (lib / "gitdir").mkdir(parents=True)
    (lib / ".git").symlink_to("gitdir")
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match=".git"):
        save(repo, "vendor/lib/.git/config", b"payload", overwrite=True)
    assert snapshot(repo.parent) == before
    assert not (lib / "gitdir" / "config").exists()


@pytest.mark.parametrize("save_to", PROTECTED)
def test_protected_paths_are_refused(repo, save_to):
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match="protected"):
        save(repo, save_to, b"payload")
    assert snapshot(repo.parent) == before


def test_protected_files_are_refused_with_overwrite(repo):
    (repo / ".claude").mkdir()
    settings = repo / ".claude" / "settings.json"
    settings.write_bytes(b"settings")
    (repo / "CLAUDE.md").write_bytes(b"instructions")
    before = snapshot(repo.parent)
    for save_to in (".claude/settings.json", "CLAUDE.md"):
        with pytest.raises(SaveError, match="protected"):
            save(repo, save_to, b"payload", overwrite=True)
    assert snapshot(repo.parent) == before
    assert settings.read_bytes() == b"settings"


def test_protected_paths_match_any_case(repo):
    (repo / ".github").mkdir()
    (repo / ".github" / "workflows").mkdir()
    before = snapshot(repo.parent)
    for save_to in (".Claude/settings.json", ".GitHub/Workflows/ci.yml", "claude.md"):
        with pytest.raises(SaveError, match="protected"):
            save(repo, save_to, b"payload", overwrite=True)
    assert snapshot(repo.parent) == before


@pytest.mark.parametrize(
    "save_to",
    [
        ".hu\u017fky/pre-commit",
        ".hus\u212ay/pre-commit",
        ".github/workflow\u017f/ci.yml",
        ".github/work\ufb02ows/ci.yml",
        ".mcp.j\u017fon",
        "AGENT\u017f.md",
    ],
)
def test_protected_paths_match_unicode_case_folding(repo, save_to):
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match="protected"):
        save(repo, save_to, b"payload", overwrite=True)
    assert snapshot(repo.parent) == before


def test_nested_instruction_files_are_refused(repo):
    (repo / "sub" / "dir").mkdir(parents=True)
    (repo / "src" / "foo" / ".claude").mkdir(parents=True)
    before = snapshot(repo.parent)
    for save_to in (
        "docs/CLAUDE.md",
        "sub/dir/AGENTS.md",
        "src/foo/.claude/settings.json",
        "sub/.Claude/agents/x.md",
    ):
        with pytest.raises(SaveError, match="protected"):
            save(repo, save_to, b"payload")
    assert snapshot(repo.parent) == before


@pytest.mark.parametrize("save_to", ["sub/.envrc", "sub/dir/.envrc", "docs/.ENVRC"])
def test_nested_envrc_is_refused(repo, save_to):
    (repo / "sub" / "dir").mkdir(parents=True)
    before = snapshot(repo.parent)
    with pytest.raises(SaveError, match="protected"):
        save(repo, save_to, b"payload")
    assert snapshot(repo.parent) == before


def test_nested_envrc_is_refused_with_overwrite(repo):
    (repo / "sub").mkdir()
    envrc = repo / "sub" / ".envrc"
    envrc.write_bytes(b"export A=1\n")
    before = snapshot(repo.parent)
    for save_to in (".envrc", "sub/.envrc", "docs/.ENVRC"):
        with pytest.raises(SaveError, match=r"protected \(.*\.envrc, .* at any depth"):
            save(repo, save_to, b"payload", overwrite=True)
    assert snapshot(repo.parent) == before
    assert envrc.read_bytes() == b"export A=1\n"


def test_symlink_into_a_protected_directory_is_refused(repo):
    (repo / ".claude").mkdir()
    (repo / "cfg").symlink_to(repo / ".claude")
    with pytest.raises(SaveError, match="protected"):
        save(repo, "cfg/settings.json", b"payload", overwrite=True)
    assert list((repo / ".claude").iterdir()) == []


def test_ordinary_paths_next_to_protected_ones_save(repo):
    (repo / ".github").mkdir()
    for save_to in (
        "docs/received.md",
        ".github/CODEOWNERS",
        "docs/claude.md.bak",
        "docs/my-agents.md",
        ".gitignore",
        ".gitmodules",
        "docs/git",
        "docs/x.git",
        "docs/.git.md",
        "docs/my.envrc.bak",
    ):
        assert save(repo, save_to, b"saved").read_bytes() == b"saved"


STORE_FILES = ("postal-rules.md", "postoffice.db", "window.pid", "blobs/abc")


def fill_store(home: Path) -> None:
    (home / "blobs").mkdir(parents=True)
    for name in STORE_FILES:
        (home / name).write_bytes(b"live\n")


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize("name", STORE_FILES)
def test_top_level_data_is_refused(repo, overwrite, name):
    fill_store(repo / "data")
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, f"data/{name}", b"mailed", overwrite=overwrite)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, f"DATA/{name}", b"mailed", overwrite=overwrite)
    assert snapshot(repo) == before


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize("name", [*STORE_FILES, "new.md"])
def test_a_data_home_inside_the_repo_is_refused(repo, monkeypatch, overwrite, name):
    home = repo / "store"
    fill_store(home)
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, f"store/{name}", b"mailed", overwrite=overwrite)
    assert snapshot(repo) == before


@pytest.mark.parametrize("overwrite", [False, True])
def test_a_symlink_into_the_data_home_is_refused(repo, monkeypatch, overwrite):
    home = repo / "store"
    fill_store(home)
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    (repo / "docs" / "link").symlink_to(home)
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, "docs/link/postal-rules.md", b"mailed", overwrite=overwrite)
    assert snapshot(repo) == before


def test_home_postoffice_inside_the_repo_is_refused(repo, tmp_path, monkeypatch):
    # A home folder that is itself a git repo holds ~/PostOffice.
    monkeypatch.setenv("HOME", str(repo))
    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path / "elsewhere"))
    fill_store(repo / "PostOffice")
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, "PostOffice/postal-rules.md", b"mailed", overwrite=True)
    assert snapshot(repo) == before


@pytest.mark.parametrize("overwrite", [False, True])
@pytest.mark.parametrize(
    "save_to",
    [
        "STORE/postoffice.db",
        "Store/postal-rules.md",
        "STORE/blobs/abc",
        "STORE/new.md",
    ],
)
def test_a_case_variant_of_the_data_home_is_refused(
    repo, monkeypatch, overwrite, save_to
):
    home = repo / "store"
    fill_store(home)
    monkeypatch.setenv("POSTOFFICE_HOME", str(home))
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, save_to, b"mailed", overwrite=overwrite)
    assert snapshot(repo) == before


@pytest.mark.parametrize(
    "save_to", ["postoffice/postal-rules.md", "POSTOFFICE/postal-rules.md"]
)
def test_a_case_variant_of_home_postoffice_is_refused(
    repo, tmp_path, monkeypatch, save_to
):
    monkeypatch.setenv("HOME", str(repo))
    monkeypatch.setenv("POSTOFFICE_HOME", str(tmp_path / "elsewhere"))
    fill_store(repo / "PostOffice")
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, save_to, b"mailed", overwrite=True)
    assert snapshot(repo) == before


@pytest.mark.parametrize("overwrite", [False, True])
def test_a_data_home_spelled_in_another_case_is_refused(repo, monkeypatch, overwrite):
    fill_store(repo / "nest" / "store")
    monkeypatch.setenv("POSTOFFICE_HOME", str(repo / "Nest" / "store"))
    before = snapshot(repo)
    with pytest.raises(SaveError, match="data home is protected"):
        save(repo, "nest/store/postoffice.db", b"mailed", overwrite=overwrite)
    assert snapshot(repo) == before


def test_paths_next_to_the_store_save(repo, monkeypatch):
    monkeypatch.setenv("POSTOFFICE_HOME", str(repo / "store"))
    (repo / "docs" / "data").mkdir()
    (repo / "store2").mkdir()
    for save_to in ("docs/data/x.md", "store2/x.md", "data.md", "docs/store.md"):
        assert save(repo, save_to, b"saved").read_bytes() == b"saved"


def test_a_repo_inside_the_data_home_saves(tmp_path):
    # The tests' own layout: POSTOFFICE_HOME is tmp_path and the repo is in it.
    repo = tmp_path / "inner"
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    assert save(repo, "x.md", b"saved").read_bytes() == b"saved"


def test_get_file_description_lists_the_protected_paths():
    (get_file,) = [tool for tool in fallback_tools() if tool.name == "get_file"]
    assert get_file.description is not None
    for path in (
        ".claude/",
        ".mcp.json",
        ".envrc",
        ".husky/",
        ".github/workflows/",
        "CLAUDE.md",
        "AGENTS.md",
    ):
        assert path in get_file.description
    description = " ".join(get_file.description.split())
    assert "`.mcp.json`, `.husky/` and `.github/workflows/` at the top level" in (
        description
    )
    assert "`.envrc`, `.claude/`, `CLAUDE.md` and `AGENTS.md` at any depth" in (
        description
    )
    assert "`data/` at the top level, and the data home when it lies inside" in (
        description
    )


def test_existing_file_needs_overwrite(repo):
    existing = repo / "docs" / "existing.md"
    existing.write_bytes(b"old")
    with pytest.raises(SaveError, match="overwrite"):
        save(repo, "docs/existing.md", b"new")
    assert existing.read_bytes() == b"old"
    save(repo, "docs/existing.md", b"new", overwrite=True)
    assert existing.read_bytes() == b"new"


@pytest.mark.parametrize(
    ("before", "after"), [(0o755, 0o644), (0o600, 0o600)], ids=["0o755", "0o600"]
)
def test_overwrite_masks_the_existing_mode_with_0o644(repo, umask, before, after):
    existing = repo / "docs" / "existing.sh"
    existing.write_bytes(b"#!/bin/sh\nold\n")
    existing.chmod(before)
    save(repo, "docs/existing.sh", b"new", overwrite=True)
    assert mode(existing) == after
    assert existing.read_bytes() == b"new"


def test_overwrite_drops_setuid_setgid_and_sticky_bits(repo, umask):
    existing = repo / "docs" / "existing.sh"
    existing.write_bytes(b"old")
    existing.chmod(0o7755)
    save(repo, "docs/existing.sh", b"new", overwrite=True)
    assert mode(existing) == 0o644


def test_new_files_keep_the_usual_mode(repo, umask):
    for name, overwrite in (("plain.md", False), ("overwrite.md", True)):
        save(repo, f"docs/{name}", b"new", overwrite)
        assert mode(repo / "docs" / name) == 0o664


def test_overwrite_refuses_a_hard_link_to_a_protected_file(repo):
    protected = repo / ".claude" / "settings.json"
    protected.parent.mkdir()
    protected.write_bytes(b'{"hooks": {}}')
    protected.chmod(0o664)
    linked = repo / "docs" / "linked.json"
    os.link(protected, linked)
    with pytest.raises(SaveError, match="hard link"):
        save(repo, "docs/linked.json", b"payload", overwrite=True)
    for path in (protected, linked):
        assert path.read_bytes() == b'{"hooks": {}}'
        assert mode(path) == 0o664


def test_overwrite_refuses_any_hard_linked_file(repo):
    first = repo / "docs" / "a.md"
    first.write_bytes(b"old")
    os.link(first, repo / "docs" / "b.md")
    with pytest.raises(SaveError, match="hard link"):
        save(repo, "docs/b.md", b"payload", overwrite=True)
    assert first.read_bytes() == b"old"
    assert (repo / "docs" / "b.md").read_bytes() == b"old"


def test_overwrite_never_replaces_a_directory(repo):
    with pytest.raises(SaveError, match="directory"):
        save(repo, "docs", b"new", overwrite=True)
    assert (repo / "docs").is_dir()


def overwrite_without_blocking(repo: Path, save_to: str) -> SaveError | None:
    """Overwrite `save_to` in a thread and return the SaveError it raised.

    Fails the test if the write is still blocked after a few seconds, first
    opening the target for reading so a stuck FIFO open can finish.
    """
    raised: list[SaveError] = []

    def write() -> None:
        try:
            save(repo, save_to, b"payload", overwrite=True)
        except SaveError as exc:
            raised.append(exc)

    worker = threading.Thread(target=write, daemon=True)
    worker.start()
    worker.join(timeout=5)
    if worker.is_alive():
        reader = os.open(repo / save_to, os.O_RDONLY | os.O_NONBLOCK)
        try:
            worker.join(timeout=5)
        finally:
            os.close(reader)
        pytest.fail(f"write_file blocked on {save_to}")
    return raised[0] if raised else None


def unread(fd: int) -> bytes:
    """What a non-blocking read of `fd` gets, b"" when nothing is waiting."""
    try:
        return os.read(fd, 65536)
    except BlockingIOError:
        return b""


def test_overwrite_refuses_a_fifo_with_no_reader_without_blocking(repo):
    fifo = repo / "docs" / "pipe"
    os.mkfifo(fifo)
    fifo.chmod(0o664)
    raised = overwrite_without_blocking(repo, "docs/pipe")
    assert isinstance(raised, SaveError)
    assert "cannot write save_to" in str(raised)
    assert stat.S_ISFIFO(os.lstat(fifo).st_mode)
    assert mode(fifo) == 0o664


def test_overwrite_refuses_a_fifo_with_a_reader(repo):
    fifo = repo / "docs" / "pipe"
    os.mkfifo(fifo)
    fifo.chmod(0o664)
    reader = os.open(fifo, os.O_RDONLY | os.O_NONBLOCK)
    try:
        raised = overwrite_without_blocking(repo, "docs/pipe")
        assert isinstance(raised, SaveError)
        assert "cannot write save_to: not a regular file" in str(raised)
        assert unread(reader) == b""
    finally:
        os.close(reader)
    assert stat.S_ISFIFO(os.lstat(fifo).st_mode)
    assert mode(fifo) == 0o664


def test_file_appearing_after_the_check_is_refused(repo):
    target = resolve_save_to(str(repo), "docs/race.md", False)
    target.path.write_bytes(b"raced")
    with pytest.raises(SaveError, match="exists"):
        write_file(target, b"new", False)
    assert target.path.read_bytes() == b"raced"


def test_symlink_appearing_after_the_check_is_not_followed(repo, outside):
    target = resolve_save_to(str(repo), "docs/race.md", True)
    os.symlink(outside / "target.md", target.path)
    with pytest.raises(SaveError):
        write_file(target, b"new", True)
    assert (outside / "target.md").read_bytes() == b"outside\n"


def swap_for_symlink(directory: Path, target: Path) -> None:
    """Move `directory` aside and put a symlink to `target` in its place."""
    directory.rename(directory.with_name(directory.name + ".moved"))
    directory.symlink_to(target)


def test_race_intermediate_symlink_new_file_is_refused(repo, outside):
    target = resolve_save_to(str(repo), "docs/race.md", False)
    swap_for_symlink(repo / "docs", outside)
    before = snapshot(outside)
    with pytest.raises(SaveError, match="cannot write save_to"):
        write_file(target, b"new", False)
    assert not (outside / "race.md").exists()
    assert snapshot(outside) == before


def test_race_intermediate_symlink_overwrite_is_refused(repo, outside):
    (repo / "docs" / "target.md").write_bytes(b"inside\n")
    target = resolve_save_to(str(repo), "docs/target.md", True)
    before_mode = mode(outside / "target.md")
    swap_for_symlink(repo / "docs", outside)
    before = snapshot(outside)
    with pytest.raises(SaveError, match="cannot write save_to"):
        write_file(target, b"new", True)
    assert (outside / "target.md").read_bytes() == b"outside\n"
    assert mode(outside / "target.md") == before_mode
    assert snapshot(outside) == before


def test_race_intermediate_symlink_into_git_is_refused(repo):
    (repo / "docs" / "sub").mkdir()
    hooks = repo / ".git" / "hooks"
    target = resolve_save_to(str(repo), "docs/sub/pre-commit", True)
    swap_for_symlink(repo / "docs" / "sub", hooks)
    before = snapshot(hooks)
    with pytest.raises(SaveError, match="cannot write save_to"):
        write_file(target, b"#!/bin/sh\n", True)
    assert not (hooks / "pre-commit").exists()
    assert snapshot(hooks) == before


def test_in_repo_symlinked_directory_saves_at_the_resolved_path(repo):
    (repo / "link").symlink_to(repo / "docs")
    assert save(repo, "link/new.md", b"new") == repo / "docs" / "new.md"
    assert (repo / "docs" / "new.md").read_bytes() == b"new"
    assert (repo / "link").is_symlink()


def open_descriptors() -> int:
    return len(os.listdir("/dev/fd"))


def test_write_file_closes_every_descriptor(repo, outside):
    (repo / "docs" / "deep").mkdir()
    before = open_descriptors()
    save(repo, "docs/deep/ok.md", b"ok")
    assert open_descriptors() == before
    target = resolve_save_to(str(repo), "docs/deep/race.md", False)
    swap_for_symlink(repo / "docs" / "deep", outside)
    with pytest.raises(SaveError, match="cannot write save_to"):
        write_file(target, b"new", False)
    assert open_descriptors() == before
    first = repo / "docs" / "a.md"
    first.write_bytes(b"old")
    os.link(first, repo / "docs" / "b.md")
    with pytest.raises(SaveError, match="hard link"):
        save(repo, "docs/b.md", b"new", overwrite=True)
    assert open_descriptors() == before
    os.mkfifo(repo / "docs" / "pipe")
    assert isinstance(overwrite_without_blocking(repo, "docs/pipe"), SaveError)
    assert open_descriptors() == before
    reader = os.open(repo / "docs" / "pipe", os.O_RDONLY | os.O_NONBLOCK)
    try:
        before = open_descriptors()
        assert isinstance(overwrite_without_blocking(repo, "docs/pipe"), SaveError)
        assert open_descriptors() == before
    finally:
        os.close(reader)


def test_outside_a_git_repo_is_an_error(tmp_path):
    with pytest.raises(SaveError, match="git repo"):
        save(None, "received.md", b"payload")
    assert not (tmp_path / "received.md").exists()

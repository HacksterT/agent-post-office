import errno
import os
import re
import stat
import subprocess
import time
from pathlib import Path
from typing import Any

import pytest

from postoffice import admin, auth, cli, db, mail, shim
from postoffice import token as token_module

TOKEN_PATTERN = re.compile(r"po_[A-Za-z0-9_-]{43}")
REAL_RUN = subprocess.run


@pytest.fixture(autouse=True)
def isolated_git(tmp_path, monkeypatch):
    """Keep git away from the user's global config, excludes and parent repos."""
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", os.devnull)
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))


def run(capsys: pytest.CaptureFixture[str], *argv: str) -> tuple[int, str, str]:
    code = cli.main(list(argv))
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def query(sql: str, params: tuple[object, ...] = ()) -> list[Any]:
    conn = db.connect()
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


def credentials() -> list[Any]:
    return query("SELECT token_hash, box_id, label, revoked_at FROM credentials")


def audit_rows() -> list[Any]:
    return query("SELECT box_id, action, detail FROM audit_log ORDER BY id")


def resolve(token: str) -> str | None:
    conn = db.connect()
    try:
        return auth.resolve_caller(conn, token)
    finally:
        conn.close()


class KeychainStub:
    """Stands in for subprocess.run: records `security` calls, runs git for real."""

    def __init__(
        self, returncode: int = 0, error: OSError | None = None, hang: bool = False
    ) -> None:
        self.returncode = returncode
        self.error = error
        self.hang = hang
        self.calls: list[tuple[list[str], dict[str, Any]]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> Any:
        if args[0] == "git":
            return REAL_RUN(args, **kwargs)
        self.calls.append((list(args), kwargs))
        if self.error is not None:
            raise self.error
        if self.hang:
            # Output and stderr carry the command, so a leak of either would show.
            raise subprocess.TimeoutExpired(
                args,
                kwargs["timeout"],
                output="out " + kwargs["input"],
                stderr="err " + kwargs["input"],
            )
        return subprocess.CompletedProcess(args, self.returncode, "", "")


def keychain_token(stub: KeychainStub) -> str:
    match = re.search(r"-w (po_\S+)\n", stub.calls[0][1]["input"])
    assert match
    return match.group(1)


def git(repo: Path, *args: str) -> None:
    REAL_RUN(["git", "-C", str(repo), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    repo = tmp_path / "repo"
    repo.mkdir()
    git(repo, "init", "-q")
    (repo / ".gitignore").write_text(".env\nsecrets.env\n")
    return repo


# --- issue-token ------------------------------------------------------------


def test_issue_token_prints_token_once_and_stores_only_its_hash(tmp_path, capsys):
    code, out, err = run(capsys, "admin", "issue-token", "claude_code")
    assert code == 0
    token = out.strip()
    assert TOKEN_PATTERN.fullmatch(token)
    assert "not shown again" in err
    assert token not in err
    assert credentials() == [
        (auth.hash_token(token), "claude_code", None, None),
    ]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert token.encode() not in path.read_bytes(), path
    for row in audit_rows():
        for column in row:
            assert token not in str(column)
            assert auth.hash_token(token) not in str(column)
    assert resolve(token) == "claude_code"


def test_issue_token_with_label(capsys):
    code, out, _ = run(capsys, "admin", "issue-token", "troy", "--label", "phone")
    assert code == 0
    assert credentials() == [(auth.hash_token(out.strip()), "troy", "phone", None)]


@pytest.mark.parametrize(
    ("box", "message"),
    [
        ("no_such_box", "postoffice: unknown box: no_such_box"),
        ("Bad!", "postoffice: invalid box id: Bad!"),
        ("x" * 65, "postoffice: invalid box id: " + "x" * 65),
    ],
)
def test_issue_token_refuses_unknown_or_invalid_box(capsys, box, message):
    code, out, err = run(capsys, "admin", "issue-token", box)
    assert code == 1
    assert out == ""
    assert err.strip() == message
    assert credentials() == []
    assert audit_rows() == []


# --- --env-file -------------------------------------------------------------


def test_env_file_is_created_at_0600_without_printing_the_token(tmp_path, capsys):
    env = tmp_path / ".env"
    code, out, err = run(
        capsys, "admin", "issue-token", "claude_code", "--env-file", str(env)
    )
    assert code == 0
    assert out == f"token for claude_code written to {env.resolve()}\n"
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    content = env.read_text()
    match = re.fullmatch(r"POSTOFFICE_TOKEN_CLAUDE_CODE=(po_\S+)\n", content)
    assert match
    token = match.group(1)
    assert TOKEN_PATTERN.fullmatch(token)
    assert token not in out
    assert token not in err
    assert resolve(token) == "claude_code"


def test_env_file_replaces_only_its_line_and_tightens_mode(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\nPOSTOFFICE_TOKEN_CLAUDE_CODE=\nPOSTOFFICE_TOKEN_TROY=\n")
    env.chmod(0o644)

    code, _, _ = run(
        capsys, "admin", "issue-token", "claude_code", "--env-file", str(env)
    )
    assert code == 0
    assert stat.S_IMODE(env.stat().st_mode) == 0o600
    lines = env.read_text().splitlines()
    assert lines[0] == "OTHER=1"
    assert lines[1].startswith("POSTOFFICE_TOKEN_CLAUDE_CODE=po_")
    assert lines[2] == "POSTOFFICE_TOKEN_TROY="
    first = lines[1].split("=", 1)[1]

    code, out, err = run(
        capsys, "admin", "issue-token", "claude_code", "--env-file", str(env)
    )
    assert code == 0
    lines = env.read_text().splitlines()
    assert len(lines) == 3
    assert lines[0] == "OTHER=1"
    assert lines[2] == "POSTOFFICE_TOKEN_TROY="
    second = lines[1].split("=", 1)[1]
    assert second != first
    assert second not in out + err
    assert resolve(second) == "claude_code"
    # The first token wasn't revoked: a box may hold several live credentials.
    assert resolve(first) == "claude_code"


def test_env_file_appends_after_a_last_line_without_newline(tmp_path, capsys):
    env = tmp_path / ".env"
    env.write_text("OTHER=1")
    code, _, _ = run(
        capsys, "admin", "issue-token", "troy-phone", "--env-file", str(env)
    )
    assert code == 1  # no such box yet
    run(capsys, "admin", "add-box", "troy-phone", "--name", "Phone")
    code, _, _ = run(
        capsys, "admin", "issue-token", "troy-phone", "--env-file", str(env)
    )
    assert code == 0
    lines = env.read_text().splitlines()
    assert lines[0] == "OTHER=1"
    assert lines[1].startswith("POSTOFFICE_TOKEN_TROY_PHONE=po_")


def test_env_file_mode_is_tightened_before_the_token_is_written(
    tmp_path, capsys, monkeypatch
):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\n")
    env.chmod(0o644)
    seen = []
    real_fchmod = os.fchmod

    def fchmod(fd, mode):
        seen.append(env.read_text())
        real_fchmod(fd, mode)

    monkeypatch.setattr(os, "fchmod", fchmod)
    code, _, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", str(env))
    assert code == 0
    assert seen == ["OTHER=1\n"]
    assert stat.S_IMODE(env.stat().st_mode) == 0o600


def test_env_file_in_missing_directory_is_refused(tmp_path, capsys):
    env = tmp_path / "missing" / ".env"
    code, _, err = run(capsys, "admin", "issue-token", "troy", "--env-file", str(env))
    assert code == 1
    assert "no such directory" in err
    assert credentials() == []
    assert audit_rows() == []


def test_env_file_write_failure_revokes_the_credential(tmp_path, capsys):
    env = tmp_path / "dir.env"
    env.mkdir()
    code, out, err = run(capsys, "admin", "issue-token", "troy", "--env-file", str(env))
    assert code == 1
    assert out == ""
    assert "credential" in err and "revoked" in err
    [(token_hash, box_id, _, revoked_at)] = credentials()
    assert box_id == "troy"
    assert revoked_at is not None
    assert audit_rows() == [
        (
            None,
            "admin_issue_token",
            f"box=troy label= hash={token_hash[:8]} failed; revoked",
        ),
    ]


# --- git work tree check ----------------------------------------------------


def test_env_file_tracked_in_git_is_refused(repo, capsys):
    tracked = repo / "config.env"
    tracked.write_text("OTHER=1\n")
    git(repo, "add", "config.env")
    before = tracked.read_bytes()
    code, _, err = run(
        capsys, "admin", "issue-token", "troy", "--env-file", str(tracked)
    )
    assert code == 1
    assert "not ignored by git" in err
    assert tracked.read_bytes() == before
    assert credentials() == []
    assert audit_rows() == []


def test_env_file_tracked_despite_gitignore_is_refused(repo, capsys):
    forced = repo / "secrets.env"
    forced.write_text("OTHER=1\n")
    git(repo, "add", "-f", "secrets.env")
    before = forced.read_bytes()
    code, _, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", str(forced))
    assert code == 1
    assert forced.read_bytes() == before
    assert credentials() == []


def test_env_file_untracked_but_not_ignored_is_refused(repo, capsys):
    existing = repo / "notes.env"
    existing.write_text("OTHER=1\n")
    before = existing.read_bytes()
    missing = repo / "new.env"
    for path in (existing, missing):
        code, _, err = run(
            capsys, "admin", "issue-token", "troy", "--env-file", str(path)
        )
        assert code == 1
        assert "not ignored by git" in err
    assert existing.read_bytes() == before
    assert not missing.exists()
    assert credentials() == []


def test_env_file_ignored_in_git_succeeds(repo, capsys):
    env = repo / ".env"
    code, out, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", str(env))
    assert code == 0
    assert out == f"token for troy written to {env.resolve()}\n"
    assert env.read_text().startswith("POSTOFFICE_TOKEN_TROY=po_")


def test_env_file_relative_path_is_resolved(repo, capsys, monkeypatch):
    monkeypatch.chdir(repo)
    tracked = repo / "config.env"
    tracked.write_text("")
    git(repo, "add", "config.env")
    code, _, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", "config.env")
    assert code == 1
    assert tracked.read_text() == ""
    code, out, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", ".env")
    assert code == 0
    assert out == f"token for troy written to {(repo / '.env').resolve()}\n"


def test_env_file_symlink_to_tracked_file_is_refused(repo, tmp_path, capsys):
    tracked = repo / "config.env"
    tracked.write_text("")
    git(repo, "add", "config.env")
    link = tmp_path / "link.env"
    link.symlink_to(tracked)
    code, _, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", str(link))
    assert code == 1
    assert tracked.read_text() == ""
    assert credentials() == []


class RevParseStub:
    """Stands in for subprocess.run: records rev-parse calls, runs the rest.

    With a `stderr`, rev-parse fails with exit 128 and that message; without
    one, it runs for real.
    """

    def __init__(self, stderr: str | None = None) -> None:
        self.stderr = stderr
        self.calls: list[dict[str, Any]] = []

    def __call__(self, args: list[str], **kwargs: Any) -> Any:
        if "rev-parse" not in args:
            return REAL_RUN(args, **kwargs)
        self.calls.append(kwargs)
        if self.stderr is None:
            return REAL_RUN(args, **kwargs)
        return subprocess.CompletedProcess(args, 128, "", self.stderr)


@pytest.mark.parametrize(
    "stderr",
    [
        "fatal: detected dubious ownership in repository at '{dir}'\n",
        "",
        (
            "fatal: not a git repository (or any parent up to mount point {dir})\n"
            "Stopping at filesystem boundary (GIT_DISCOVERY_ACROSS_FILESYSTEM not set).\n"
        ),
    ],
    ids=["dubious_ownership", "empty_stderr", "mount_point"],
)
def test_env_file_refused_when_rev_parse_fails(tmp_path, capsys, monkeypatch, stderr):
    env = tmp_path / ".env"
    monkeypatch.setattr(subprocess, "run", RevParseStub(stderr.format(dir=tmp_path)))
    code, out, err = run(capsys, "admin", "issue-token", "troy", "--env-file", str(env))
    assert code == 1
    assert out == ""
    assert "git rev-parse failed" in err
    assert not env.exists()
    assert credentials() == []
    assert audit_rows() == []


def test_env_file_rev_parse_runs_in_the_c_locale(tmp_path, capsys, monkeypatch):
    monkeypatch.setenv("LC_ALL", "de_DE.UTF-8")
    stub = RevParseStub()
    monkeypatch.setattr(subprocess, "run", stub)
    env = tmp_path / ".env"
    code, _, _ = run(capsys, "admin", "issue-token", "troy", "--env-file", str(env))
    assert code == 0
    [kwargs] = stub.calls
    assert kwargs["env"]["LC_ALL"] == "C"
    assert (
        kwargs["env"]["GIT_CEILING_DIRECTORIES"]
        == os.environ["GIT_CEILING_DIRECTORIES"]
    )
    assert os.environ["LC_ALL"] == "de_DE.UTF-8"


# --- --keychain -------------------------------------------------------------


def test_keychain_gets_the_token_on_stdin_only(capsys, monkeypatch):
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    code, out, err = run(capsys, "admin", "issue-token", "claude_code", "--keychain")
    assert code == 0
    [(args, kwargs)] = stub.calls
    assert args == ["security", "-i"]
    match = re.fullmatch(
        r"add-generic-password -U -s postoffice -a claude_code -w (po_\S+)\n",
        kwargs["input"],
    )
    assert match
    token = match.group(1)
    assert kwargs["capture_output"] is True
    assert kwargs["timeout"] == admin.KEYCHAIN_WRITE_TIMEOUT_SECONDS
    assert token not in " ".join(args)
    assert token not in out
    assert token not in err
    assert resolve(token) == "claude_code"


def test_keychain_write_timeout_kills_a_hanging_security(tmp_path, monkeypatch):
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    security = bin_dir / "security"
    security.write_text("#!/bin/sh\nexec sleep 60\n")
    security.chmod(0o755)
    monkeypatch.setenv("PATH", f"{bin_dir}{os.pathsep}{os.environ['PATH']}")
    monkeypatch.setattr(admin, "KEYCHAIN_WRITE_TIMEOUT_SECONDS", 0.5)
    real_popen = subprocess.Popen
    processes: list[subprocess.Popen[Any]] = []

    def recording_popen(*args: Any, **kwargs: Any) -> subprocess.Popen[Any]:
        process = real_popen(*args, **kwargs)
        processes.append(process)
        return process

    monkeypatch.setattr(subprocess, "Popen", recording_popen)
    started = time.monotonic()
    assert admin.write_keychain("claude_code", "po_made_up") is False
    assert time.monotonic() - started < 10
    assert len(processes) == 1
    pid = processes[0].pid
    with pytest.raises(ProcessLookupError):
        os.kill(pid, 0)


@pytest.mark.parametrize(
    "stub",
    [
        KeychainStub(returncode=1),
        KeychainStub(error=FileNotFoundError("security")),
        KeychainStub(hang=True),
    ],
    ids=["non-zero", "oserror", "timeout"],
)
def test_keychain_failure_revokes_and_leaves_env_file_untouched(
    tmp_path, capsys, monkeypatch, stub
):
    env = tmp_path / ".env"
    env.write_text("OTHER=1\nPOSTOFFICE_TOKEN_CLAUDE_CODE=\n")
    env.chmod(0o644)
    before = env.read_bytes()
    monkeypatch.setattr(subprocess, "run", stub)
    code, out, err = run(
        capsys,
        "admin",
        "issue-token",
        "claude_code",
        "--keychain",
        "--env-file",
        str(env),
    )
    assert code == 1
    assert "Keychain write failed" in err
    assert env.read_bytes() == before
    assert stat.S_IMODE(env.stat().st_mode) == 0o644
    token = keychain_token(stub)
    assert token not in out + err
    [(token_hash, _, _, revoked_at)] = credentials()
    assert token_hash == auth.hash_token(token)
    assert revoked_at is not None
    assert resolve(token) is None
    [(box_id, action, detail)] = audit_rows()
    assert (box_id, action) == (None, "admin_issue_token")
    assert "revoked" in detail
    assert token not in detail and token_hash not in detail


def test_keychain_and_env_file_both_written(tmp_path, capsys, monkeypatch):
    env = tmp_path / ".env"
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    code, out, err = run(
        capsys,
        "admin",
        "issue-token",
        "claude_code",
        "--keychain",
        "--env-file",
        str(env),
    )
    assert code == 0
    token = keychain_token(stub)
    assert env.read_text() == f"POSTOFFICE_TOKEN_CLAUDE_CODE={token}\n"
    assert token not in out + err
    assert resolve(token) == "claude_code"


TROY_STILL_LIVE = (
    "postoffice: an earlier troy credential is still live; find it with"
    " postoffice admin tokens and revoke it with postoffice admin revoke"
    " <hash-prefix>\n"
)


def stub_tokens(stub: KeychainStub) -> list[str]:
    tokens = []
    for _, kwargs in stub.calls:
        match = re.search(r"-w (po_\S+)\n", kwargs["input"])
        assert match
        tokens.append(match.group(1))
    return tokens


def test_second_troy_keychain_token_warns_the_first_is_live(capsys, monkeypatch):
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    argv = ("admin", "issue-token", "troy", "--keychain")
    code, first_out, first_err = run(capsys, *argv)
    assert code == 0
    assert first_err == ""
    code, out, err = run(capsys, *argv)
    assert code == 0
    assert first_out == "token for troy stored in the Keychain (service postoffice)\n"
    assert out == first_out
    assert err == TROY_STILL_LIVE
    assert "postoffice admin revoke" in err
    first, second = stub_tokens(stub)
    assert resolve(first) == resolve(second) == "troy"
    assert not TOKEN_PATTERN.search(first_out + first_err + out + err)
    assert audit_rows() == [
        (
            None,
            "admin_issue_token",
            f"box=troy label= hash={auth.hash_token(token)[:8]}",
        )
        for token in (first, second)
    ]


def test_other_box_keychain_reissue_does_not_warn(capsys, monkeypatch):
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    argv = ("admin", "issue-token", "claude_code", "--keychain")
    assert run(capsys, *argv)[0] == 0
    code, out, err = run(capsys, *argv)
    assert code == 0
    assert out == "token for claude_code stored in the Keychain (service postoffice)\n"
    assert err == ""


def test_plain_troy_reissue_does_not_warn(capsys):
    argv = ("admin", "issue-token", "troy")
    assert run(capsys, *argv)[0] == 0
    code, out, err = run(capsys, *argv)
    assert code == 0
    assert TOKEN_PATTERN.fullmatch(out.strip())
    assert err == "postoffice: this token is not shown again; store it now\n"


def test_troy_reissue_after_revoke_does_not_warn(capsys, monkeypatch):
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    argv = ("admin", "issue-token", "troy", "--keychain")
    assert run(capsys, *argv)[0] == 0
    [first] = stub_tokens(stub)
    assert run(capsys, "admin", "revoke", auth.hash_token(first)[:8])[0] == 0
    code, _, err = run(capsys, *argv)
    assert code == 0
    assert err == ""


def test_failed_troy_keychain_reissue_prints_only_the_failure(capsys, monkeypatch):
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    argv = ("admin", "issue-token", "troy", "--keychain")
    assert run(capsys, *argv)[0] == 0
    stub.returncode = 1
    code, out, err = run(capsys, *argv)
    assert code == 1
    assert out == ""
    first, second = stub_tokens(stub)
    prefix = auth.hash_token(second)[:8]
    assert err == f"postoffice: Keychain write failed; credential {prefix} revoked\n"
    assert not TOKEN_PATTERN.search(out + err)
    assert resolve(first) == "troy"
    assert resolve(second) is None
    assert audit_rows()[-1] == (
        None,
        "admin_issue_token",
        f"box=troy label= hash={prefix} failed; revoked",
    )


# --- --token-file -----------------------------------------------------------


@pytest.fixture
def token_folder(user_home: Path) -> Path:
    return user_home / ".config" / "postoffice"


def file_token(path: Path) -> str:
    match = re.fullmatch(r"(po_\S+)\n", path.read_text())
    assert match
    return match.group(1)


def test_token_file_is_written_at_0600_in_a_new_0700_folder(
    token_folder, capsys, monkeypatch
):
    assert not token_folder.parent.exists()
    code, out, err = run(capsys, "admin", "issue-token", "claude_code", "--token-file")
    assert code == 0
    path = token_folder / "claude_code.token"
    assert stat.S_IMODE(token_folder.stat().st_mode) == 0o700
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert os.listdir(token_folder) == ["claude_code.token"]
    token = file_token(path)
    assert TOKEN_PATTERN.fullmatch(token)
    assert credentials() == [(auth.hash_token(token), "claude_code", None, None)]
    assert out == f"token for claude_code written to {path}\n"
    assert err == ""
    assert token not in out + err
    assert audit_rows() == [
        (
            None,
            "admin_issue_token",
            f"box=claude_code label= hash={auth.hash_token(token)[:8]}",
        )
    ]
    monkeypatch.setattr(subprocess, "run", KeychainStub(returncode=44))
    monkeypatch.delenv("POSTOFFICE_TOKEN", raising=False)
    monkeypatch.delenv("POSTOFFICE_BOX", raising=False)
    assert token_module.load_token() == token


def test_token_file_keychain_and_env_file_all_get_the_token(
    tmp_path, token_folder, capsys, monkeypatch
):
    env = tmp_path / ".env"
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    code, out, err = run(
        capsys,
        "admin",
        "issue-token",
        "claude_code",
        "--keychain",
        "--env-file",
        str(env),
        "--token-file",
    )
    assert code == 0
    token = keychain_token(stub)
    path = token_folder / "claude_code.token"
    assert env.read_text() == f"POSTOFFICE_TOKEN_CLAUDE_CODE={token}\n"
    assert file_token(path) == token
    assert out == (
        "token for claude_code stored in the Keychain (service postoffice)\n"
        f"token for claude_code written to {env.resolve()}\n"
        f"token for claude_code written to {path}\n"
    )
    assert token not in out + err
    assert resolve(token) == "claude_code"


def replace_fails(monkeypatch: pytest.MonkeyPatch, folder: Path) -> str:
    def replace(src: Any, dst: Any) -> None:
        raise PermissionError(13, "Permission denied")

    monkeypatch.setattr(os, "replace", replace)
    return "Permission denied"


def target_is_a_directory(monkeypatch: pytest.MonkeyPatch, folder: Path) -> str:
    (folder / "claude_code.token").mkdir(parents=True)
    return os.strerror(errno.EISDIR)


@pytest.mark.parametrize("break_write", [replace_fails, target_is_a_directory])
def test_token_file_write_failure_revokes_the_credential(
    token_folder, capsys, monkeypatch, break_write
):
    strerror = break_write(monkeypatch, token_folder)
    before = sorted(os.listdir(token_folder)) if token_folder.exists() else []
    code, out, err = run(capsys, "admin", "issue-token", "claude_code", "--token-file")
    assert code == 1
    assert out == ""
    [(token_hash, box_id, _, revoked_at)] = credentials()
    assert box_id == "claude_code"
    assert revoked_at is not None
    path = token_folder / "claude_code.token"
    assert err == (
        f"postoffice: cannot write {path}: {strerror};"
        f" credential {token_hash[:8]} revoked\n"
    )
    assert not TOKEN_PATTERN.search(out + err)
    assert sorted(os.listdir(token_folder)) == before
    assert audit_rows() == [
        (
            None,
            "admin_issue_token",
            f"box=claude_code label= hash={token_hash[:8]} failed; revoked",
        ),
    ]


def test_replacing_a_token_file_keeps_the_old_credential_live(token_folder, capsys):
    argv = ("admin", "issue-token", "claude_code", "--token-file")
    code, _, first_err = run(capsys, *argv)
    assert code == 0
    path = token_folder / "claude_code.token"
    first = file_token(path)
    code, out, second_err = run(capsys, *argv)
    assert code == 0
    second = file_token(path)
    assert second != first
    assert out == f"token for claude_code written to {path}\n"
    assert first_err == ""
    assert "postoffice admin tokens" in second_err
    assert "postoffice admin revoke" in second_err
    assert first not in second_err and second not in second_err
    assert resolve(first) == resolve(second) == "claude_code"
    assert os.listdir(token_folder) == ["claude_code.token"]


def test_troy_keychain_and_token_file_reissue_prints_both_notices(
    token_folder, capsys, monkeypatch
):
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    argv = ("admin", "issue-token", "troy", "--keychain", "--token-file")
    code, _, first_err = run(capsys, *argv)
    assert code == 0
    assert first_err == ""
    code, out, err = run(capsys, *argv)
    assert code == 0
    path = token_folder / "troy.token"
    assert out == (
        "token for troy stored in the Keychain (service postoffice)\n"
        f"token for troy written to {path}\n"
    )
    assert err == (
        f"postoffice: {path} held an earlier token, which is still live;"
        " find it with postoffice admin tokens and revoke it with"
        " postoffice admin revoke <hash-prefix>\n" + TROY_STILL_LIVE
    )
    assert not TOKEN_PATTERN.search(out + err)


@pytest.mark.parametrize("mode", [0o755, 0o750, 0o777, 0o701])
def test_token_file_tightens_a_loose_folder_to_0700(token_folder, capsys, mode):
    token_folder.mkdir(parents=True)
    token_folder.chmod(mode)
    code, _, _ = run(capsys, "admin", "issue-token", "claude_code", "--token-file")
    assert code == 0
    assert stat.S_IMODE(token_folder.stat().st_mode) == 0o700
    assert token_module.load_file_token("claude_code") == file_token(
        token_folder / "claude_code.token"
    )


def folder_is_a_symlink(monkeypatch: pytest.MonkeyPatch, folder: Path) -> Path:
    real = folder.parent / "real"
    real.mkdir(parents=True, mode=0o700)
    folder.symlink_to(real)
    return real


def folder_is_a_file(monkeypatch: pytest.MonkeyPatch, folder: Path) -> Path:
    folder.parent.mkdir(parents=True)
    folder.write_text("not a folder\n")
    return folder


def folder_has_another_owner(monkeypatch: pytest.MonkeyPatch, folder: Path) -> Path:
    folder.mkdir(parents=True, mode=0o755)
    folder.chmod(0o755)
    uid = os.getuid()
    monkeypatch.setattr(os, "getuid", lambda: uid + 1)
    return folder


@pytest.mark.parametrize(
    "make_folder", [folder_is_a_symlink, folder_is_a_file, folder_has_another_owner]
)
def test_token_file_refuses_a_folder_that_is_not_yours(
    token_folder, capsys, monkeypatch, make_folder
):
    kept = make_folder(monkeypatch, token_folder)
    before = (kept.lstat().st_mode, os.listdir(token_folder.parent))
    code, out, err = run(capsys, "admin", "issue-token", "claude_code", "--token-file")
    assert code == 1
    assert out == ""
    assert err == f"postoffice: {token_folder} is not a directory owned by you\n"
    assert credentials() == []
    assert audit_rows() == []
    assert (kept.lstat().st_mode, os.listdir(token_folder.parent)) == before
    if kept.is_dir():
        assert os.listdir(kept) == []


def home_is_unknown(monkeypatch: pytest.MonkeyPatch) -> None:
    def home() -> Path:
        raise RuntimeError("Could not determine home directory.")

    monkeypatch.setattr(Path, "home", home)


def test_token_file_refuses_when_the_home_folder_cannot_be_found(
    user_home, capsys, monkeypatch
):
    home_is_unknown(monkeypatch)
    code, out, err = run(capsys, "admin", "issue-token", "claude_code", "--token-file")
    assert code == 1
    assert out == ""
    assert err == "postoffice: cannot find your home folder for ~/.config/postoffice\n"
    assert "Could not determine home directory" not in err
    assert credentials() == []
    assert audit_rows() == []
    assert os.listdir(user_home) == []


def test_issue_token_without_token_file_never_looks_up_the_home_folder(
    capsys, monkeypatch
):
    home_is_unknown(monkeypatch)
    code, _, _ = run(capsys, "admin", "issue-token", "claude_code")
    assert code == 0
    [(token_hash, box_id, _, revoked_at)] = credentials()
    assert (box_id, revoked_at) == ("claude_code", None)
    assert audit_rows() == [
        (None, "admin_issue_token", f"box=claude_code label= hash={token_hash[:8]}")
    ]


def test_token_file_help_names_the_path_and_mode(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["admin", "issue-token", "--help"])
    assert exit_info.value.code == 0
    out = " ".join(capsys.readouterr().out.split())
    assert "--token-file" in out
    assert (
        "write ~/.config/postoffice/<box>.token at 0600, for a box whose agent"
        " can't use the Keychain"
    ) in out


# --- revoke -----------------------------------------------------------------


def insert_credential(
    token_hash: str, box_id: str = "troy", label: str | None = None
) -> None:
    conn = db.connect()
    with conn:
        conn.execute(
            "INSERT INTO credentials (token_hash, box_id, label, created_at)"
            " VALUES (?, ?, ?, ?)",
            (token_hash, box_id, label, db.utc_now()),
        )
    conn.close()


@pytest.mark.parametrize(
    "prefix",
    ["abcdef1", "abcdefgz", "99999999", "abcdef12"],
    ids=["too-short", "not-hex", "no-match", "ambiguous"],
)
def test_revoke_refusals_revoke_nothing(capsys, prefix):
    insert_credential("abcdef12" + "0" * 56)
    insert_credential("abcdef12" + "1" * 56)
    before = credentials()
    code, out, err = run(capsys, "admin", "revoke", prefix)
    assert code == 1
    assert out == ""
    assert err.startswith("postoffice: ")
    assert credentials() == before
    assert audit_rows() == []


@pytest.mark.parametrize(
    ("argument", "message"),
    [
        (
            "po_Q7kZ2mXv9TfR4bLw8NcY1hJd6GpS3aUe5VoK0iEq_Hn",
            "postoffice: hash prefix must be hex",
        ),
        ("abc", "postoffice: hash prefix must be at least 8 characters"),
    ],
    ids=["pasted-token", "too-short"],
)
def test_revoke_refusal_does_not_echo_the_argument(capsys, argument, message):
    assert argument == "abc" or TOKEN_PATTERN.fullmatch(argument)
    insert_credential("abcdef12" + "0" * 56)
    before = credentials()
    code, out, err = run(capsys, "admin", "revoke", argument)
    assert code == 1
    assert out == ""
    assert err.startswith(message)
    for form in (argument, argument.lower()):
        assert form not in out
        assert form not in err
    assert credentials() == before
    assert audit_rows() == []


def test_revoke_already_revoked_is_refused(capsys):
    _, out, _ = run(capsys, "admin", "issue-token", "troy")
    prefix = auth.hash_token(out.strip())[:8]
    assert run(capsys, "admin", "revoke", prefix)[0] == 0
    before = credentials()
    code, _, err = run(capsys, "admin", "revoke", prefix)
    assert code == 1
    assert "already revoked" in err
    assert credentials() == before


def test_revoke_unique_prefix_revokes_exactly_one(capsys):
    _, out, _ = run(capsys, "admin", "issue-token", "troy")
    token = out.strip()
    _, out, _ = run(capsys, "admin", "issue-token", "troy")
    other = out.strip()
    prefix = auth.hash_token(token)[:8]
    code, out, _ = run(capsys, "admin", "revoke", prefix.upper())
    assert code == 0
    assert out == f"revoked credential {prefix} of box troy\n"
    assert resolve(token) is None
    assert resolve(other) == "troy"
    assert len([row for row in credentials() if row[3] is not None]) == 1


# --- tokens -----------------------------------------------------------------


def test_tokens_lists_prefixes_never_hashes_or_tokens(capsys):
    _, out, _ = run(capsys, "admin", "issue-token", "claude_code", "--label", "stdio")
    live = out.strip()
    _, out, _ = run(capsys, "admin", "issue-token", "troy", "--label", "phone")
    revoked = out.strip()
    run(capsys, "admin", "revoke", auth.hash_token(revoked)[:8])

    code, out, _ = run(capsys, "admin", "tokens")
    assert code == 0
    lines = out.splitlines()
    assert len(lines) == 2
    date = r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{3}Z"
    assert re.fullmatch(
        rf"claude_code\tstdio\t{auth.hash_token(live)[:8]}\t{date}\tlive", lines[0]
    )
    assert re.fullmatch(
        rf"troy\tphone\t{auth.hash_token(revoked)[:8]}\t{date}\trevoked {date}",
        lines[1],
    )
    for token in (live, revoked):
        assert token not in out
        assert auth.hash_token(token) not in out
        assert auth.hash_token(token)[:9] not in out


# --- add-box ----------------------------------------------------------------


def test_add_box_then_issue_token(capsys):
    code, _, _ = run(capsys, "admin", "add-box", "hermes", "--name", "Hermes")
    assert code == 0
    assert query("SELECT * FROM boxes WHERE box_id = 'hermes'") == [
        ("hermes", "Hermes", None, "none", None, 1, "internal")
    ]
    code, out, _ = run(capsys, "admin", "issue-token", "hermes")
    assert code == 0
    assert resolve(out.strip()) == "hermes"


@pytest.mark.parametrize(
    ("box", "message"),
    [
        ("claude_code", "box already exists: claude_code"),
        ("Hermes", "invalid box id: Hermes"),
    ],
)
def test_add_box_refusals(capsys, box, message):
    before = query("SELECT * FROM boxes ORDER BY box_id")
    code, _, err = run(capsys, "admin", "add-box", box, "--name", "X")
    assert code == 1
    assert err.strip() == f"postoffice: {message}"
    assert query("SELECT * FROM boxes ORDER BY box_id") == before
    assert audit_rows() == []


# --- add-repo and repos -----------------------------------------------------


def test_add_repo_and_list(capsys):
    code, _, _ = run(
        capsys,
        "admin",
        "add-repo",
        "example",
        "--path",
        "/tmp/example-repo",
        "--description",
        "Demo",
    )
    assert code == 0
    run(
        capsys,
        "admin",
        "add-repo",
        "other",
        "--path",
        "/tmp/other-repo/./",
        "--remote",
        "https://example.com/other.git",
    )
    code, out, _ = run(capsys, "admin", "repos")
    assert code == 0
    assert out.splitlines() == [
        "example\t/tmp/example-repo\t\tDemo\tactive",
        "other\t/tmp/other-repo\thttps://example.com/other.git\t\tactive",
    ]
    run(capsys, "admin", "deactivate-repo", "other")
    code, out, _ = run(capsys, "admin", "repos")
    assert code == 0
    assert out.splitlines() == [
        "example\t/tmp/example-repo\t\tDemo\tactive",
        "other\t/tmp/other-repo\thttps://example.com/other.git\t\tinactive",
    ]
    assert audit_rows()[-1] == (None, "admin_repos", "count=2")


def resolves_to(remote: str) -> str | None:
    conn = db.connect()
    try:
        return mail.resolve_repo(conn, None, remote)
    finally:
        conn.close()


def test_add_repo_strips_userinfo_from_remote(capsys):
    code, out, err = run(
        capsys,
        "admin",
        "add-repo",
        "r",
        "--path",
        "/abs",
        "--remote",
        "https://user:secret@example.invalid/o/r.git",
    )
    assert code == 0
    for text in (out, err, *(detail or "" for _, _, detail in audit_rows())):
        assert "user" not in text
        assert "secret" not in text
    assert query("SELECT remote FROM repos WHERE repo_id = 'r'") == [
        ("https://example.invalid/o/r.git",)
    ]
    code, out, _ = run(capsys, "admin", "repos")
    assert code == 0
    assert out.splitlines() == ["r\t/abs\thttps://example.invalid/o/r.git\t\tactive"]
    assert "user" not in out
    assert "secret" not in out
    assert resolves_to("https://example.invalid/o/r.git") == "r"


@pytest.mark.parametrize(
    ("remote", "headers"),
    [
        ("https://example.invalid/o/r.git", ["https://example.invalid/o/r.git"]),
        (
            "git@example.invalid:o/r.git",
            ["https://example.invalid/o/r.git", "git@example.invalid:o/r.git"],
        ),
    ],
)
def test_add_repo_keeps_remote_without_userinfo(capsys, remote, headers):
    code, _, _ = run(
        capsys, "admin", "add-repo", "r", "--path", "/abs", "--remote", remote
    )
    assert code == 0
    assert query("SELECT remote FROM repos WHERE repo_id = 'r'") == [(remote,)]
    code, out, _ = run(capsys, "admin", "repos")
    assert code == 0
    assert out.splitlines() == [f"r\t/abs\t{remote}\t\tactive"]
    for header in headers:
        assert resolves_to(header) == "r"


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (
            ["fresh", "--path", "example-repo"],
            "repo path must be absolute: example-repo",
        ),
        (["example", "--path", "/tmp/elsewhere"], "repo already exists: example"),
        (["fresh", "--path", "/tmp/example-repo"], "already registered as example"),
        (["fresh", "--path", "/tmp/example-repo/"], "already registered as example"),
        (["Bad!", "--path", "/tmp/elsewhere"], "invalid repo id: Bad!"),
    ],
)
def test_add_repo_refusals_leave_repos_unchanged(capsys, argv, message):
    run(capsys, "admin", "add-repo", "example", "--path", "/tmp/example-repo")
    before = query("SELECT * FROM repos")
    audit_before = audit_rows()
    code, _, err = run(capsys, "admin", "add-repo", *argv)
    assert code == 1
    assert message in err
    assert query("SELECT * FROM repos") == before
    assert audit_rows() == audit_before


# --- deactivate-repo and reactivate-repo -------------------------------------


def test_deactivate_and_reactivate_repo(capsys):
    run(capsys, "admin", "add-repo", "example", "--path", "/tmp/example-repo")
    code, out, err = run(capsys, "admin", "deactivate-repo", "example")
    assert (code, out, err) == (0, "deactivated repo example\n", "")
    assert query("SELECT active FROM repos WHERE repo_id = 'example'") == [(0,)]
    assert audit_rows()[-1] == (None, "admin_deactivate_repo", "repo=example")
    count = len(audit_rows())

    code, out, err = run(capsys, "admin", "reactivate-repo", "example")
    assert (code, out, err) == (0, "reactivated repo example\n", "")
    assert query("SELECT active FROM repos WHERE repo_id = 'example'") == [(1,)]
    rows = audit_rows()
    assert len(rows) == count + 1
    assert rows[-1] == (None, "admin_reactivate_repo", "repo=example")


@pytest.mark.parametrize(
    ("setup", "argv", "message"),
    [
        ([], ["deactivate-repo", "nope"], "no such repo: nope"),
        ([], ["reactivate-repo", "nope"], "no such repo: nope"),
        (
            [["deactivate-repo", "example"]],
            ["deactivate-repo", "example"],
            "repo example is already inactive",
        ),
        ([], ["reactivate-repo", "example"], "repo example is already active"),
    ],
)
def test_repo_activation_refusals_change_nothing(capsys, setup, argv, message):
    run(capsys, "admin", "add-repo", "example", "--path", "/tmp/example-repo")
    for step in setup:
        run(capsys, "admin", *step)
    before = query("SELECT * FROM repos")
    audit_before = audit_rows()
    code, out, err = run(capsys, "admin", *argv)
    assert (code, out) == (1, "")
    assert err == f"postoffice: {message}\n"
    assert query("SELECT * FROM repos") == before
    assert audit_rows() == audit_before


@pytest.mark.parametrize(
    ("argv", "message"),
    [
        (
            ["example", "--path", "/tmp/new"],
            (
                "repo example exists but is inactive; reactivate it with"
                " postoffice admin reactivate-repo example"
            ),
        ),
        (
            ["fresh", "--path", "/tmp/example-repo/"],
            (
                "path /tmp/example-repo is registered to inactive repo example;"
                " reactivate it with postoffice admin reactivate-repo example"
            ),
        ),
    ],
)
def test_add_repo_refuses_an_inactive_repos_id_or_path(capsys, argv, message):
    run(capsys, "admin", "add-repo", "example", "--path", "/tmp/example-repo")
    run(capsys, "admin", "deactivate-repo", "example")
    before = query("SELECT * FROM repos")
    audit_before = audit_rows()
    code, _, err = run(capsys, "admin", "add-repo", *argv)
    assert code == 1
    assert err == f"postoffice: {message}\n"
    assert query("SELECT * FROM repos") == before
    assert audit_rows() == audit_before


@pytest.fixture
def git_calls(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []
    real_git = shim.git

    def spy(*args: str, cwd: str | None = None) -> str | None:
        calls.append(args)
        return real_git(*args, cwd=cwd)

    monkeypatch.setattr("postoffice.shim.git", spy)
    return calls


@pytest.fixture
def eleven(user_home: Path) -> Path:
    path = user_home / "Projects" / "Eleven-To-Three"
    path.mkdir(parents=True)
    git(path, "init", "-q")
    git(path, "remote", "add", "origin", "https://user:secret@example.invalid/o/e.git")
    return path


def test_add_repo_without_an_id_derives_it_and_the_remote(capsys, eleven, git_calls):
    code, out, err = run(capsys, "admin", "add-repo", "--path", f"{eleven}/")
    assert (code, out, err) == (0, f"added repo eleven-to-three at {eleven}\n", "")
    assert query("SELECT repo_id, path, remote, description, active FROM repos") == [
        ("eleven-to-three", str(eleven), "https://example.invalid/o/e.git", None, 1)
    ]
    assert audit_rows() == [(None, "admin_add_repo", "repo=eleven-to-three")]
    assert git_calls == [("-C", f"{eleven}/", "remote", "get-url", "origin")]


def test_add_repo_without_an_id_or_origin_has_no_remote(capsys, tmp_path, git_calls):
    path = tmp_path / "Plain_Folder"
    path.mkdir()
    code, out, _ = run(capsys, "admin", "add-repo", "--path", str(path))
    assert (code, out) == (0, f"added repo plain_folder at {path}\n")
    assert query("SELECT repo_id, remote FROM repos") == [("plain_folder", None)]
    assert len(git_calls) == 1


def test_add_repo_without_an_id_takes_remote_without_git(capsys, eleven, git_calls):
    code, out, _ = run(
        capsys,
        "admin",
        "add-repo",
        "--path",
        str(eleven),
        "--remote",
        "https://u:p@example.invalid/o/other.git",
    )
    assert (code, out) == (0, f"added repo eleven-to-three at {eleven}\n")
    assert query("SELECT remote FROM repos") == [
        ("https://example.invalid/o/other.git",)
    ]
    assert git_calls == []


def test_add_repo_with_an_id_is_unchanged_and_never_runs_git(capsys, eleven, git_calls):
    code, out, err = run(
        capsys, "admin", "add-repo", "example", "--path", f"{eleven}/./"
    )
    assert (code, out, err) == (0, f"added repo example at {eleven}\n", "")
    assert query("SELECT repo_id, path, remote, description, active FROM repos") == [
        ("example", str(eleven), None, None, 1)
    ]
    assert audit_rows() == [(None, "admin_add_repo", "repo=example")]
    code, out, err = run(capsys, "admin", "add-box", "hermes", "--name", "Hermes")
    assert (code, out, err) == (0, "added box hermes\n", "")
    code, out, err = run(capsys, "admin", "repos")
    assert (code, out, err) == (0, f"example\t{eleven}\t\t\tactive\n", "")
    assert audit_rows()[1:] == [
        (None, "admin_add_box", "box=hermes"),
        (None, "admin_repos", "count=1"),
    ]
    assert git_calls == []


@pytest.mark.parametrize(
    ("path", "message"),
    [
        ("Projects/x", "repo path must be absolute: Projects/x"),
        ("/tmp/---", "the folder name does not give a valid repo id"),
        ("/tmp/___", "the folder name does not give a valid repo id"),
        ("/", "the folder name does not give a valid repo id"),
        (f"/tmp/{'a' * 65}", "the folder name does not give a valid repo id"),
    ],
)
def test_add_repo_without_an_id_refuses(capsys, git_calls, path, message):
    code, out, err = run(capsys, "admin", "add-repo", "--path", path)
    assert (code, out, err) == (1, "", f"postoffice: {message}\n")
    assert query("SELECT * FROM repos") == []
    assert audit_rows() == []
    assert git_calls == []


@pytest.mark.parametrize(
    ("folder", "repo_id"),
    [
        ("Eleven-To-Three", "eleven-to-three"),
        ("My Repo.v2", "my-repo-v2"),
        ("-_x", "x"),
        ("_x_", "x_"),
        ("9lives", "9lives"),
    ],
)
def test_derive_repo_id(folder, repo_id):
    assert admin.derive_repo_id(folder) == repo_id


def test_admin_refused_is_the_shared_admin_error():
    assert cli.Refused is admin.Refused


# --- deactivate-box, reactivate-box and boxes --------------------------------


def box_active(box_id: str) -> list[Any]:
    return query("SELECT active FROM boxes WHERE box_id = ?", (box_id,))


def test_deactivate_and_reactivate_box(capsys):
    code, out, err = run(capsys, "admin", "deactivate-box", "claude_desktop")
    assert (code, out, err) == (0, "deactivated box claude_desktop\n", "")
    assert box_active("claude_desktop") == [(0,)]
    assert audit_rows() == [(None, "admin_deactivate_box", "box=claude_desktop")]

    code, out, err = run(capsys, "admin", "reactivate-box", "claude_desktop")
    assert (code, out, err) == (0, "reactivated box claude_desktop\n", "")
    assert box_active("claude_desktop") == [(1,)]
    assert audit_rows() == [
        (None, "admin_deactivate_box", "box=claude_desktop"),
        (None, "admin_reactivate_box", "box=claude_desktop"),
    ]


def test_deactivate_troy_warns_that_the_window_cannot_send(capsys):
    code, out, err = run(capsys, "admin", "deactivate-box", "troy")
    assert (code, err) == (0, "")
    assert out.splitlines() == [
        "deactivated box troy",
        (
            "warning: the post office window can't send as troy until you run"
            " postoffice admin reactivate-box troy"
        ),
    ]
    assert box_active("troy") == [(0,)]


@pytest.mark.parametrize(
    ("setup", "argv", "message"),
    [
        ([], ["deactivate-box", "nope"], "no such box: nope"),
        ([], ["reactivate-box", "nope"], "no such box: nope"),
        (
            [["deactivate-box", "claude_desktop"]],
            ["deactivate-box", "claude_desktop"],
            "box claude_desktop is already inactive",
        ),
        ([], ["reactivate-box", "troy"], "box troy is already active"),
    ],
)
def test_box_activation_refusals_change_nothing(capsys, setup, argv, message):
    for step in setup:
        run(capsys, "admin", *step)
    before = query("SELECT * FROM boxes ORDER BY box_id")
    audit_before = audit_rows()
    code, out, err = run(capsys, "admin", *argv)
    assert (code, out) == (1, "")
    assert err == f"postoffice: {message}\n"
    assert query("SELECT * FROM boxes ORDER BY box_id") == before
    assert audit_rows() == audit_before


def test_boxes_lists_status_and_live_credentials(capsys):
    run(capsys, "admin", "issue-token", "troy")
    _, out, _ = run(capsys, "admin", "issue-token", "troy")
    run(capsys, "admin", "revoke", auth.hash_token(out.strip())[:8])
    run(capsys, "admin", "deactivate-box", "claude_desktop")
    run(capsys, "admin", "set-door", "claude_desktop", "tunnel")

    code, out, err = run(capsys, "admin", "boxes")
    assert (code, err) == (0, "")
    assert out.splitlines() == [
        "claude_code\tClaude Code\tactive\t0\tinternal",
        "claude_desktop\tClaude Desktop\tinactive\t0\ttunnel",
        "troy\tTroy\tactive\t1\tinternal",
    ]
    assert audit_rows()[-1] == (None, "admin_boxes", "count=3")


# --- set-door, allow-recipient and disallow-recipient ------------------------


def doors() -> list[Any]:
    return query("SELECT box_id, door FROM boxes ORDER BY box_id")


def allowed() -> list[Any]:
    return query(
        "SELECT box_id, recipient_box FROM allowed_recipients"
        " ORDER BY box_id, recipient_box"
    )


def test_set_door_moves_a_box_and_back(capsys):
    code, out, err = run(capsys, "admin", "set-door", "claude_desktop", "tunnel")
    assert (code, out, err) == (0, "box claude_desktop now has door tunnel\n", "")
    assert doors() == [
        ("claude_code", "internal"),
        ("claude_desktop", "tunnel"),
        ("troy", "internal"),
    ]
    assert audit_rows() == [
        (None, "admin_set_door", "box=claude_desktop door=tunnel"),
    ]
    code, out, err = run(capsys, "admin", "set-door", "claude_desktop", "internal")
    assert (code, out, err) == (0, "box claude_desktop now has door internal\n", "")
    assert ("claude_desktop", "internal") in doors()
    assert audit_rows()[-1] == (
        None,
        "admin_set_door",
        "box=claude_desktop door=internal",
    )


def test_set_door_keeps_the_box_credentials(capsys):
    _, out, _ = run(capsys, "admin", "issue-token", "claude_desktop")
    run(capsys, "admin", "set-door", "claude_desktop", "tunnel")
    assert resolve(out.strip()) == "claude_desktop"
    assert query("SELECT revoked_at FROM credentials") == [(None,)]


def test_allow_and_disallow_recipient(capsys):
    code, out, err = run(
        capsys, "admin", "allow-recipient", "claude_desktop", "claude_code"
    )
    assert (code, err) == (0, "")
    assert out == "claude_code is now an allowed recipient of claude_desktop\n"
    run(capsys, "admin", "allow-recipient", "claude_desktop", "troy")
    assert allowed() == [
        ("claude_desktop", "claude_code"),
        ("claude_desktop", "troy"),
    ]
    code, out, err = run(
        capsys, "admin", "disallow-recipient", "claude_desktop", "claude_code"
    )
    assert (code, err) == (0, "")
    assert out == "claude_code is no longer an allowed recipient of claude_desktop\n"
    assert allowed() == [("claude_desktop", "troy")]
    assert audit_rows() == [
        (
            None,
            "admin_allow_recipient",
            "box=claude_desktop recipient=claude_code",
        ),
        (None, "admin_allow_recipient", "box=claude_desktop recipient=troy"),
        (
            None,
            "admin_disallow_recipient",
            "box=claude_desktop recipient=claude_code",
        ),
    ]


def test_allow_list_ignores_activity_and_door(capsys):
    run(capsys, "admin", "deactivate-box", "claude_desktop")
    run(capsys, "admin", "deactivate-box", "claude_code")
    before = len(audit_rows())
    code, _, _ = run(
        capsys, "admin", "allow-recipient", "claude_desktop", "claude_code"
    )
    assert code == 0
    code, _, _ = run(capsys, "admin", "set-door", "claude_desktop", "tunnel")
    assert code == 0
    code, _, _ = run(
        capsys, "admin", "disallow-recipient", "claude_desktop", "claude_code"
    )
    assert code == 0
    assert len(audit_rows()) == before + 3


@pytest.mark.parametrize(
    ("setup", "argv", "message"),
    [
        ([], ["set-door", "ghost", "tunnel"], "no such box: ghost"),
        ([], ["allow-recipient", "ghost", "troy"], "no such box: ghost"),
        ([], ["allow-recipient", "claude_desktop", "ghost"], "no such box: ghost"),
        ([], ["disallow-recipient", "ghost", "troy"], "no such box: ghost"),
        (
            [],
            ["disallow-recipient", "claude_desktop", "ghost"],
            "no such box: ghost",
        ),
        (
            [],
            ["set-door", "troy", "tunnel"],
            (
                "troy stays on the internal door: the window sends as troy"
                " through the local server"
            ),
        ),
        (
            [],
            ["set-door", "claude_desktop", "internal"],
            "box claude_desktop already has door internal",
        ),
        (
            [["set-door", "claude_desktop", "tunnel"]],
            ["set-door", "claude_desktop", "tunnel"],
            "box claude_desktop already has door tunnel",
        ),
        (
            [["allow-recipient", "claude_desktop", "troy"]],
            ["allow-recipient", "claude_desktop", "troy"],
            "troy is already an allowed recipient of claude_desktop",
        ),
        (
            [],
            ["disallow-recipient", "claude_desktop", "troy"],
            "troy is not an allowed recipient of claude_desktop",
        ),
    ],
)
def test_door_and_recipient_refusals_change_nothing(capsys, setup, argv, message):
    for step in setup:
        assert run(capsys, "admin", *step)[0] == 0
    before = (doors(), allowed(), audit_rows())
    code, out, err = run(capsys, "admin", *argv)
    assert (code, out, err) == (1, "", f"postoffice: {message}\n")
    assert (doors(), allowed(), audit_rows()) == before


def test_set_door_refuses_an_unknown_door_in_admin():
    conn = db.connect()
    try:
        with pytest.raises(admin.Refused, match="^door must be internal or tunnel$"):
            admin.set_door(conn, "claude_desktop", "sideways")
    finally:
        conn.close()


def test_set_door_sideways_is_a_usage_error(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["admin", "set-door", "claude_desktop", "sideways"])
    assert exit_info.value.code == 2
    assert ("claude_desktop", "internal") in doors()
    assert audit_rows() == []


# --- audit rows -------------------------------------------------------------


ADD_EXAMPLE = ["add-repo", "example", "--path", "/tmp/example-repo"]


@pytest.mark.parametrize(
    ("setup", "argv", "action"),
    [
        ([], ["issue-token", "troy"], "admin_issue_token"),
        ([], ["tokens"], "admin_tokens"),
        ([], ["add-box", "hermes", "--name", "Hermes"], "admin_add_box"),
        ([], ADD_EXAMPLE, "admin_add_repo"),
        ([], ["repos"], "admin_repos"),
        ([ADD_EXAMPLE], ["deactivate-repo", "example"], "admin_deactivate_repo"),
        (
            [ADD_EXAMPLE, ["deactivate-repo", "example"]],
            ["reactivate-repo", "example"],
            "admin_reactivate_repo",
        ),
        ([], ["boxes"], "admin_boxes"),
        ([], ["deactivate-box", "troy"], "admin_deactivate_box"),
        (
            [["deactivate-box", "troy"]],
            ["reactivate-box", "troy"],
            "admin_reactivate_box",
        ),
        ([], ["set-door", "claude_desktop", "tunnel"], "admin_set_door"),
        (
            [],
            ["allow-recipient", "claude_desktop", "troy"],
            "admin_allow_recipient",
        ),
        (
            [["allow-recipient", "claude_desktop", "troy"]],
            ["disallow-recipient", "claude_desktop", "troy"],
            "admin_disallow_recipient",
        ),
    ],
)
def test_each_successful_command_writes_one_audit_row(capsys, setup, argv, action):
    for step in setup:
        assert run(capsys, "admin", *step)[0] == 0
    before = audit_rows()
    code, _, _ = run(capsys, "admin", *argv)
    assert code == 0
    after = audit_rows()
    assert len(after) == len(before) + 1
    box_id, recorded, _ = after[-1]
    assert (box_id, recorded) == (None, action)


def test_revoke_writes_one_audit_row(capsys):
    _, out, _ = run(capsys, "admin", "issue-token", "troy")
    token = out.strip()
    before = audit_rows()
    code, _, _ = run(capsys, "admin", "revoke", auth.hash_token(token)[:8])
    assert code == 0
    after = audit_rows()
    assert len(after) == len(before) + 1
    assert after[-1] == (
        None,
        "admin_revoke",
        f"box=troy hash={auth.hash_token(token)[:8]}",
    )


def test_issue_token_audit_detail_holds_no_token_material(capsys):
    _, out, _ = run(capsys, "admin", "issue-token", "troy", "--label", "phone")
    token = out.strip()
    assert audit_rows() == [
        (
            None,
            "admin_issue_token",
            f"box=troy label=phone hash={auth.hash_token(token)[:8]}",
        )
    ]


# --- argparse ---------------------------------------------------------------


def test_admin_help_lists_the_fourteen_commands(capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["admin", "--help"])
    assert exit_info.value.code == 0
    out = capsys.readouterr().out
    for command in (
        "issue-token",
        "revoke",
        "tokens",
        "add-box",
        "add-repo",
        "repos",
        "deactivate-repo",
        "reactivate-repo",
        "boxes",
        "deactivate-box",
        "reactivate-box",
        "set-door",
        "allow-recipient",
        "disallow-recipient",
    ):
        assert command in out


@pytest.mark.parametrize(
    "argv",
    [["admin"], ["admin", "bogus"], ["admin", "add-box", "hermes"], ["bogus"]],
)
def test_usage_errors_exit_2(capsys, argv):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(argv)
    assert exit_info.value.code == 2
    assert audit_rows() == []

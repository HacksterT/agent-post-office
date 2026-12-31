"""Box tokens: `$POSTOFFICE_TOKEN`, else the macOS Keychain, else a token file.

`load_token` serves the shim, the hook and `postoffice mail`. It takes, in
order, a non-empty `$POSTOFFICE_TOKEN`; the Keychain item of `box_id()`;
and, only when both gave nothing, `~/.config/postoffice/<box>.token`, for a
box whose agent runs headless and can't use the login Keychain. `$POSTOFFICE_BOX`
must name the box: there is no default, so a client that omits it cannot
open another agent's mailbox. The file counts only when it and
its folder are private to the current user (`load_file_token`). It is
weaker than the Keychain: any process running as the user can read it.
`load_keychain_token` reads one named box's Keychain item and ignores the env
vars and the file, for the window's `troy`.
A token is never read from a `.env` file, never logged or printed, and never
put into an exception or message, nor is the Keychain command's stderr, the
token file's content or its path.
A Keychain command that runs longer than `KEYCHAIN_TIMEOUT_SECONDS` gives
None. A token file over `TOKEN_FILE_MAX_BYTES` gives None, and no more than
that many bytes of it are ever read.
"""

import os
import stat
import subprocess
from pathlib import Path

from postoffice import ids

KEYCHAIN_TIMEOUT_SECONDS = 0.5
TOKEN_FILE_MAX_BYTES = 4096


def box_id() -> str:
    """Return the box of the Keychain item: `$POSTOFFICE_BOX`, or empty if unset."""
    return os.environ.get("POSTOFFICE_BOX") or ""


def token_dir() -> Path:
    """Return the token file folder, `~/.config/postoffice`."""
    return Path.home() / ".config" / "postoffice"


def load_token() -> str | None:
    """Return the token, or None when there is none.

    `$POSTOFFICE_TOKEN` wins when set and non-empty. Otherwise the Keychain
    item for `box_id()` is read with `load_keychain_token`, and when that
    gives nothing, the token file with `load_file_token`.
    """
    token = os.environ.get("POSTOFFICE_TOKEN")
    if token:
        return token
    box = box_id()
    if not box:
        return None
    return load_keychain_token(box) or load_file_token(box)


def load_keychain_token(box: str) -> str | None:
    """Return the Keychain token of `box` (service postoffice), or None.

    The item is read with `security`. A failed or unrunnable command, one
    that runs longer than `KEYCHAIN_TIMEOUT_SECONDS`, empty output or output
    that isn't UTF-8 gives None.
    """
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", "postoffice"]
            + ["-a", box, "-w"],
            capture_output=True,
            check=False,
            timeout=KEYCHAIN_TIMEOUT_SECONDS,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0:
        return None
    try:
        output: str = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return output.removesuffix("\n") or None


def load_file_token(box: str) -> str | None:
    """Return the token in `token_dir()/<box>.token`, or None.

    Nothing is opened unless `box` is a valid box id. The folder is opened
    without following a symlink and must be owned by the user and not
    writable by group or other. The file is opened relative to it, without
    following a symlink and without blocking, and must be a regular file
    owned by the user with no group or other bits. Both checks are made with
    `fstat` on the descriptor that is read. A file whose `fstat` size is over
    `TOKEN_FILE_MAX_BYTES` gives None without being read, and the reads stop
    at that many bytes in total, so a file that grew since is never read past
    it. The token is the first line of strict UTF-8 text, without its `\\n`
    or `\\r\\n`; an empty one, any failed check and any OSError give None.
    """
    if not ids.valid_name(box):
        return None
    try:
        folder = token_dir()
        dir_fd = os.open(folder, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            info = os.fstat(dir_fd)
            if info.st_uid != os.getuid() or info.st_mode & 0o022:
                return None
            fd = os.open(
                f"{box}.token",
                os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                dir_fd=dir_fd,
            )
            try:
                info = os.fstat(fd)
                if (
                    not stat.S_ISREG(info.st_mode)
                    or info.st_uid != os.getuid()
                    or info.st_mode & 0o077
                    or info.st_size > TOKEN_FILE_MAX_BYTES
                ):
                    return None
                chunks = []
                size = 0
                while size < TOKEN_FILE_MAX_BYTES and (
                    chunk := os.read(fd, TOKEN_FILE_MAX_BYTES - size)
                ):
                    chunks.append(chunk)
                    size += len(chunk)
            finally:
                os.close(fd)
        finally:
            os.close(dir_fd)
    except (OSError, RuntimeError):
        return None
    try:
        text = b"".join(chunks).decode("utf-8")
    except UnicodeDecodeError:
        return None
    return text.split("\n", 1)[0].removesuffix("\r") or None

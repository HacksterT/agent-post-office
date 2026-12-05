"""Box tokens: the shim's `$POSTOFFICE_TOKEN`, else the macOS Keychain.

`load_token` serves the shim and the hook; `load_keychain_token` reads one
named box's Keychain item and ignores the env vars, for the window's `troy`.
A token is never read from a `.env` file, never logged or printed, and never
put into an exception or message, nor is the Keychain command's stderr.
"""

import os
import subprocess

DEFAULT_BOX = "claude_code"


def box_id() -> str:
    """Return the box of the Keychain item: `$POSTOFFICE_BOX`, else claude_code."""
    return os.environ.get("POSTOFFICE_BOX") or DEFAULT_BOX


def load_token() -> str | None:
    """Return the token, or None when there is none.

    `$POSTOFFICE_TOKEN` wins when set and non-empty. Otherwise the Keychain
    item for `box_id()` is read with `load_keychain_token`.
    """
    token = os.environ.get("POSTOFFICE_TOKEN")
    if token:
        return token
    return load_keychain_token(box_id())


def load_keychain_token(box: str) -> str | None:
    """Return the Keychain token of `box` (service postoffice), or None.

    The item is read with `security`. A failed or unrunnable command, empty
    output or output that isn't UTF-8 gives None.
    """
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", "postoffice"]
            + ["-a", box, "-w"],
            capture_output=True,
            check=False,
        )
    except OSError:
        return None
    if result.returncode != 0:
        return None
    try:
        output: str = result.stdout.decode("utf-8")
    except UnicodeDecodeError:
        return None
    return output.removesuffix("\n") or None

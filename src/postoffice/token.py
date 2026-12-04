"""The shim's box token: `$POSTOFFICE_TOKEN`, else the macOS Keychain.

The token is never read from a `.env` file, never logged or printed, and never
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
    item (service postoffice, account `box_id()`) is read with `security`.
    A failed or unrunnable command, empty output or output that isn't UTF-8
    gives None.
    """
    token = os.environ.get("POSTOFFICE_TOKEN")
    if token:
        return token
    try:
        result = subprocess.run(
            ["security", "find-generic-password", "-s", "postoffice"]
            + ["-a", box_id(), "-w"],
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

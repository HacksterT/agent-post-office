"""The window's token API: listing, issuing and revoking credentials."""

import logging
import stat
import subprocess
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from starlette.testclient import TestClient

from postoffice import auth, db, shim, token
from tests.helpers import audit_rows, issue
from tests.test_admin_cli import (
    KeychainStub,
    credentials,
    file_token,
    folder_is_a_symlink,
    insert_credential,
    keychain_token,
    replace_fails,
    resolve,
    stub_tokens,
    target_is_a_directory,
)
from tests.test_window import snapshot
from tests.test_window_admin import Spy, cli_run, post
from tests.test_window_send import admitted, assert_no_leak

ADMIT = "Open the link postoffice window printed."
NO_DESTINATION = "Choose the Keychain, the token file, or both."
TROY_KEYCHAIN_ONLY = "troy's token goes in the Keychain only."
FILE_REPLACED = (
    "The token file held an earlier token, which is still live."
    " Find it in the token list and revoke it."
)
KEYCHAIN_FAILED = {
    "error": "The Keychain write failed. The new credential was revoked."
}
TOKEN_FILE_FAILED = {
    "error": "The token file write failed. The new credential was revoked."
}
TROY_REVOKED = (
    "The window can't send as troy until you issue a new troy token to the Keychain."
)
TROY_EARLIER_LIVE = (
    "An earlier troy credential is still live. Find it in the token list and revoke it."
)
PASTED = "po_Q7kZ2mXv9TfR4bLw8NcY1hJd6GpS3aUe5VoK0iEq_Hn"


@pytest.fixture(autouse=True)
def no_keychain(monkeypatch: pytest.MonkeyPatch) -> None:
    """`/api/session` asks the Keychain for troy's token; never ask the real one."""
    monkeypatch.setattr(token, "load_keychain_token", lambda box_id: None)


@pytest.fixture(autouse=True)
def security(monkeypatch: pytest.MonkeyPatch) -> KeychainStub:
    """Every `security` call goes to a stub that records it; none reach the Keychain."""
    stub = KeychainStub()
    monkeypatch.setattr(subprocess, "run", stub)
    return stub


@pytest.fixture
def client(postoffice_home: Path) -> Iterator[TestClient]:
    db.connect(postoffice_home).close()
    with admitted(postoffice_home, shim.DEFAULT_URL) as admitted_client:
        yield admitted_client


@pytest.fixture
def connects(monkeypatch: pytest.MonkeyPatch) -> Spy:
    spy = Spy(db.connect)
    monkeypatch.setattr("postoffice.db.connect", spy)
    return spy


@pytest.fixture
def token_folder(user_home: Path) -> Path:
    return user_home / ".config" / "postoffice"


def issue_token(client: TestClient, **body: Any) -> Any:
    return post(client, "/api/admin/tokens", body)


def revoke(client: TestClient, prefix: str) -> Any:
    return post(client, f"/api/admin/tokens/{prefix}/revoke")


# --- issuing ------------------------------------------------------------------


@pytest.mark.parametrize(
    "chosen", [["keychain"], ["token_file"], ["keychain", "token_file"]]
)
def test_issue_writes_only_the_chosen_destinations(
    client, security, token_folder, chosen
):
    response = issue_token(
        client, box_id="claude_code", **{name: True for name in chosen}
    )
    assert response.status_code == 200
    path = token_folder / "claude_code.token"
    values = []
    if "keychain" in chosen:
        [(args, _)] = security.calls
        assert args == ["security", "-i"]
        values.append(keychain_token(security))
    else:
        assert security.calls == []
    if "token_file" in chosen:
        assert stat.S_IMODE(token_folder.stat().st_mode) == 0o700
        assert stat.S_IMODE(path.stat().st_mode) == 0o600
        values.append(file_token(path))
    else:
        assert not token_folder.exists()
    value = values[0]
    assert values == [value] * len(chosen)
    assert response.json() == {
        "box_id": "claude_code",
        "hash_prefix": auth.hash_token(value)[:8],
        "destinations": chosen,
        "replaced_file": False,
    }
    assert resolve(value) == "claude_code"
    assert credentials() == [(auth.hash_token(value), "claude_code", None, None)]


def test_issue_with_a_label_stores_it(client):
    response = issue_token(client, box_id="claude_code", label="stdio", keychain=True)
    assert response.status_code == 200
    [(_, box_id, label, revoked_at)] = credentials()
    assert (box_id, label, revoked_at) == ("claude_code", "stdio", None)


def test_replacing_a_token_file_warns_and_keeps_the_first_live(client, token_folder):
    path = token_folder / "claude_code.token"
    first = issue_token(client, box_id="claude_code", token_file=True)
    assert first.status_code == 200
    assert first.json()["replaced_file"] is False
    assert "warning" not in first.json()
    first_value = file_token(path)
    second = issue_token(client, box_id="claude_code", token_file=True)
    assert second.status_code == 200
    second_value = file_token(path)
    assert second.json() == {
        "box_id": "claude_code",
        "hash_prefix": auth.hash_token(second_value)[:8],
        "destinations": ["token_file"],
        "replaced_file": True,
        "warning": FILE_REPLACED,
    }
    assert resolve(first_value) == resolve(second_value) == "claude_code"


def test_troy_may_have_a_keychain_token(client, security):
    response = issue_token(client, box_id="troy", keychain=True)
    assert response.status_code == 200
    assert response.json()["destinations"] == ["keychain"]
    assert resolve(keychain_token(security)) == "troy"


def test_a_second_troy_keychain_token_warns_the_first_is_live(client, security):
    first = issue_token(client, box_id="troy", keychain=True)
    assert first.status_code == 200
    second = issue_token(client, box_id="troy", keychain=True)
    assert second.status_code == 200
    first_value, second_value = stub_tokens(security)
    assert first.json() == {
        "box_id": "troy",
        "hash_prefix": auth.hash_token(first_value)[:8],
        "destinations": ["keychain"],
        "replaced_file": False,
    }
    assert second.json() == {
        "box_id": "troy",
        "hash_prefix": auth.hash_token(second_value)[:8],
        "destinations": ["keychain"],
        "replaced_file": False,
        "warning": TROY_EARLIER_LIVE,
    }
    assert resolve(first_value) == resolve(second_value) == "troy"
    for value in (first_value, second_value):
        assert value not in TROY_EARLIER_LIVE
        assert value not in first.text + second.text
    assert audit_rows() == [
        (
            None,
            "admin_issue_token",
            f"box=troy label= hash={auth.hash_token(value)[:8]} via=window",
        )
        for value in (first_value, second_value)
    ]


def test_a_troy_keychain_token_after_a_revoke_does_not_warn(client, security):
    assert issue_token(client, box_id="troy", keychain=True).status_code == 200
    [first_value] = stub_tokens(security)
    assert revoke(client, auth.hash_token(first_value)[:8]).status_code == 200
    response = issue_token(client, box_id="troy", keychain=True)
    assert response.status_code == 200
    second_value = stub_tokens(security)[1]
    assert response.json() == {
        "box_id": "troy",
        "hash_prefix": auth.hash_token(second_value)[:8],
        "destinations": ["keychain"],
        "replaced_file": False,
    }


def test_a_second_keychain_token_for_another_box_does_not_warn(client):
    assert issue_token(client, box_id="claude_code", keychain=True).status_code == 200
    response = issue_token(client, box_id="claude_code", keychain=True)
    assert response.status_code == 200
    assert "warning" not in response.json()


def test_a_failed_troy_keychain_write_does_not_warn(client, security):
    assert issue_token(client, box_id="troy", keychain=True).status_code == 200
    security.returncode = 1
    response = issue_token(client, box_id="troy", keychain=True)
    assert response.status_code == 500
    assert response.json() == KEYCHAIN_FAILED
    first_value, second_value = stub_tokens(security)
    assert first_value not in response.text and second_value not in response.text
    assert resolve(first_value) == "troy"
    assert resolve(second_value) is None
    prefix = auth.hash_token(second_value)[:8]
    assert audit_rows()[-1] == (
        None,
        "admin_issue_token",
        f"box=troy label= hash={prefix} failed; revoked via=window",
    )


# --- refusals before anything is touched ----------------------------------------


EARLY_REFUSALS = {
    "no-destination": ({"box_id": "claude_code"}, NO_DESTINATION),
    "both-false": (
        {"box_id": "claude_code", "keychain": False, "token_file": False},
        NO_DESTINATION,
    ),
    "troy-both": (
        {"box_id": "troy", "keychain": True, "token_file": True},
        TROY_KEYCHAIN_ONLY,
    ),
    "troy-file": ({"box_id": "troy", "token_file": True}, TROY_KEYCHAIN_ONLY),
    "no-box": ({"keychain": True}, "box_id must be a string."),
    "box-number": ({"box_id": 1, "keychain": True}, "box_id must be a string."),
    "box-null": ({"box_id": None, "keychain": True}, "box_id must be a string."),
    "label-number": (
        {"box_id": "claude_code", "label": 1, "keychain": True},
        "label must be a string or null.",
    ),
    "keychain-string": (
        {"box_id": "claude_code", "keychain": "true"},
        "keychain must be true or false.",
    ),
    "keychain-number": (
        {"box_id": "claude_code", "keychain": 1},
        "keychain must be true or false.",
    ),
    "keychain-null": (
        {"box_id": "claude_code", "keychain": None, "token_file": True},
        "keychain must be true or false.",
    ),
    "token-file-string": (
        {"box_id": "claude_code", "keychain": True, "token_file": "yes"},
        "token_file must be true or false.",
    ),
    "token-file-null": (
        {"box_id": "claude_code", "keychain": True, "token_file": None},
        "token_file must be true or false.",
    ),
}


@pytest.mark.parametrize("case", EARLY_REFUSALS.values(), ids=EARLY_REFUSALS.keys())
def test_issue_refusals_touch_nothing(
    client, postoffice_home, user_home, connects, security, case
):
    body, message = case
    before = snapshot(postoffice_home)
    connects.calls.clear()
    response = post(client, "/api/admin/tokens", body)
    assert response.status_code == 400
    assert response.json() == {"error": message}
    assert connects.calls == []
    assert security.calls == []
    assert not (user_home / ".config").exists()
    assert snapshot(postoffice_home) == before


@pytest.mark.parametrize(
    ("box_id", "message"),
    [("no_such_box", "unknown box: no_such_box"), ("Bad!", "invalid box id: Bad!")],
)
def test_issue_for_a_box_that_is_not_there_is_refused(
    client, capsys, security, box_id, message
):
    before = audit_rows()
    response = issue_token(client, box_id=box_id, keychain=True, token_file=True)
    assert response.status_code == 400
    assert response.json() == {"error": message}
    assert credentials() == []
    assert audit_rows() == before
    assert security.calls == []
    code, _, err = cli_run(capsys, "issue-token", box_id, "--keychain")
    assert (code, err) == (1, f"postoffice: {message}\n")


def test_issue_refuses_a_token_folder_that_is_a_symlink(
    client, monkeypatch, security, token_folder
):
    real = folder_is_a_symlink(monkeypatch, token_folder)
    before = audit_rows()
    response = issue_token(client, box_id="claude_code", keychain=True, token_file=True)
    assert response.status_code == 400
    assert response.json() == {
        "error": f"{token_folder} is not a directory owned by you"
    }
    assert credentials() == []
    assert audit_rows() == before
    assert security.calls == []
    assert list(real.iterdir()) == []


# --- a destination that fails -----------------------------------------------------


@pytest.mark.parametrize(
    "fail",
    [{"returncode": 1}, {"error": FileNotFoundError("security")}, {"hang": True}],
    ids=["non-zero", "oserror", "timeout"],
)
def test_a_failed_keychain_write_revokes_and_commits(
    client, security, token_folder, fail
):
    for name, value in fail.items():
        setattr(security, name, value)
    response = issue_token(client, box_id="claude_code", keychain=True, token_file=True)
    assert response.status_code == 500
    assert response.json() == KEYCHAIN_FAILED
    value = keychain_token(security)
    assert value not in response.text
    [(token_hash, box_id, _, revoked_at)] = credentials()
    assert (token_hash, box_id) == (auth.hash_token(value), "claude_code")
    assert revoked_at is not None
    assert resolve(value) is None
    assert not (token_folder / "claude_code.token").exists()
    assert audit_rows()[-1] == (
        None,
        "admin_issue_token",
        f"box=claude_code label= hash={token_hash[:8]} failed; revoked via=window",
    )


@pytest.mark.parametrize("break_write", [replace_fails, target_is_a_directory])
def test_a_failed_token_file_write_revokes_and_commits(
    client, monkeypatch, token_folder, break_write
):
    strerror = break_write(monkeypatch, token_folder)
    response = issue_token(client, box_id="claude_code", token_file=True)
    assert response.status_code == 500
    assert response.json() == TOKEN_FILE_FAILED
    assert strerror not in response.text
    assert str(token_folder) not in response.text
    [(token_hash, _, _, revoked_at)] = credentials()
    assert revoked_at is not None
    assert audit_rows()[-1] == (
        None,
        "admin_issue_token",
        f"box=claude_code label= hash={token_hash[:8]} failed; revoked via=window",
    )


# --- the token is never returned --------------------------------------------------


def test_the_token_is_never_returned(client, security, token_folder, caplog, capsys):
    caplog.set_level(logging.DEBUG)
    issued = issue_token(
        client, box_id="claude_code", label="stdio", keychain=True, token_file=True
    )
    assert issued.status_code == 200
    value = keychain_token(security)
    assert file_token(token_folder / "claude_code.token") == value
    listed = client.get("/api/admin/tokens")
    assert listed.status_code == 200
    details = [detail for _, _, detail in audit_rows()]
    for secret in (value, auth.hash_token(value)):
        for response in (issued, listed):
            assert secret not in response.text
            assert secret not in str(response.headers)
        for detail in details:
            assert secret not in (detail or "")
    assert_no_leak(value, issued, caplog, capsys)
    assert auth.hash_token(value) not in caplog.text


# --- listing ----------------------------------------------------------------------


def test_list_gives_every_credential_and_writes_one_row(
    client, capsys, postoffice_home, connects
):
    code, out, _ = cli_run(capsys, "issue-token", "claude_code", "--label", "stdio")
    assert code == 0
    live = out.strip()
    code, out, _ = cli_run(capsys, "issue-token", "troy")
    revoked = out.strip()
    assert cli_run(capsys, "revoke", auth.hash_token(revoked)[:8])[0] == 0
    before = audit_rows()
    connects.calls.clear()
    response = client.get("/api/admin/tokens")
    assert response.status_code == 200
    assert connects.calls == [(postoffice_home,)]
    rows = response.json()
    assert [row["box_id"] for row in rows] == ["claude_code", "troy"]
    assert [set(row) for row in rows] == [
        {"box_id", "label", "hash_prefix", "created_at", "revoked_at"}
    ] * 2
    assert rows[0]["label"] == "stdio"
    assert rows[1]["label"] is None
    assert rows[0]["hash_prefix"] == auth.hash_token(live)[:8]
    assert rows[1]["hash_prefix"] == auth.hash_token(revoked)[:8]
    assert rows[0]["created_at"] <= rows[1]["created_at"]
    assert rows[0]["revoked_at"] is None
    assert isinstance(rows[1]["revoked_at"], str)
    assert audit_rows() == [*before, (None, "admin_tokens", "count=2 via=window")]


def test_list_needs_the_cookie(client):
    client.cookies.clear()
    response = client.get("/api/admin/tokens")
    assert response.status_code == 401
    assert response.text == ADMIT


# --- revoking ---------------------------------------------------------------------


def test_revoke_by_an_upper_case_prefix(client):
    value = issue("claude_code")
    other = issue("claude_code")
    prefix = auth.hash_token(value)[:8]
    before = audit_rows()
    response = revoke(client, prefix.upper())
    assert response.status_code == 200
    assert response.json() == {"box_id": "claude_code", "hash_prefix": prefix}
    assert resolve(value) is None
    assert resolve(other) == "claude_code"
    assert audit_rows() == [
        *before,
        (None, "admin_revoke", f"box=claude_code hash={prefix} via=window"),
    ]


def test_revoking_troy_warns_that_the_window_cannot_send(client):
    value = issue("troy")
    prefix = auth.hash_token(value)[:8]
    response = revoke(client, prefix)
    assert response.status_code == 200
    assert response.json() == {
        "box_id": "troy",
        "hash_prefix": prefix,
        "warning": TROY_REVOKED,
    }
    assert resolve(value) is None


@pytest.mark.parametrize(
    "prefix",
    ["abcdef1", "abcdefgz", "99999999", "abcdef12", "abc", PASTED],
    ids=["too-short", "not-hex", "no-match", "ambiguous", "abc", "pasted-token"],
)
def test_revoke_refusals_change_nothing(client, capsys, prefix):
    insert_credential("abcdef12" + "0" * 56)
    insert_credential("abcdef12" + "1" * 56)
    before = (credentials(), audit_rows())
    response = revoke(client, prefix)
    code, _, err = cli_run(capsys, "revoke", prefix)
    assert code == 1
    assert response.status_code == 400
    assert response.json() == {"error": err.removeprefix("postoffice: ").rstrip("\n")}
    assert (credentials(), audit_rows()) == before
    if prefix in ("abc", PASTED):
        for form in (prefix, prefix.lower()):
            assert form not in response.text


def test_revoking_a_revoked_credential_is_refused(client, capsys):
    value = issue("troy")
    prefix = auth.hash_token(value)[:8]
    assert cli_run(capsys, "revoke", prefix)[0] == 0
    before = (credentials(), audit_rows())
    response = revoke(client, prefix)
    assert response.status_code == 400
    assert response.json() == {"error": f"credential {prefix} is already revoked"}
    assert (credentials(), audit_rows()) == before


# --- audit parity with the CLI ----------------------------------------------------


def last_detail() -> str:
    detail: str = audit_rows()[-1][2]
    return detail


def keychain_prefix(stub: KeychainStub) -> str:
    return auth.hash_token(keychain_token(stub))[:8]


def issue_both(
    capsys: pytest.CaptureFixture[str], client: TestClient, stub: KeychainStub
) -> tuple[str, str]:
    """Issue to the Keychain from the CLI, then from the window.

    Return each one's audit detail with its own hash prefix replaced by `P`.
    """
    stub.calls.clear()
    cli_run(capsys, "issue-token", "claude_code", "--label", "x", "--keychain")
    cli = last_detail().replace(keychain_prefix(stub), "P")
    stub.calls.clear()
    issue_token(client, box_id="claude_code", label="x", keychain=True)
    window = last_detail().replace(keychain_prefix(stub), "P")
    return cli, window


def test_each_token_action_matches_the_cli_with_via_window(client, capsys, security):
    cli_detail, window_detail = issue_both(capsys, client, security)
    assert cli_detail == "box=claude_code label=x hash=P"
    assert window_detail == f"{cli_detail} via=window"

    security.returncode = 1
    cli_detail, window_detail = issue_both(capsys, client, security)
    assert cli_detail == "box=claude_code label=x hash=P failed; revoked"
    assert window_detail == f"{cli_detail} via=window"
    security.returncode = 0

    first = auth.hash_token(issue("claude_code"))[:8]
    second = auth.hash_token(issue("claude_code"))[:8]
    assert cli_run(capsys, "revoke", first)[0] == 0
    cli_row = audit_rows()[-1]
    assert revoke(client, second).status_code == 200
    window_row = audit_rows()[-1]
    assert cli_row == (None, "admin_revoke", f"box=claude_code hash={first}")
    assert window_row == (
        *cli_row[:2],
        f"{cli_row[2].replace(first, second)} via=window",
    )

    assert cli_run(capsys, "tokens")[0] == 0
    cli_row = audit_rows()[-1]
    assert client.get("/api/admin/tokens").status_code == 200
    window_row = audit_rows()[-1]
    assert cli_row == (None, "admin_tokens", "count=6")
    assert window_row == (None, "admin_tokens", "count=6 via=window")

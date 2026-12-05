"""put_file and get_file end to end through the MCP client."""

import base64
import hashlib
import os
from pathlib import Path
from typing import Any

import httpx
import pytest

from postoffice import blobs, ids, mail, server
from tests.helpers import audit_entries, call, issue, mcp_session, text_of

TOKEN = "gh" + "p_" + "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zAbcde"
PEM = "-----" + "BEGIN RSA PRIVATE KEY" + "-----"
NOTES = "# Notes\n\nCafé *markdown* for the handoff.\n"
FILE_KEYS = {
    "untrusted_content",
    "notice",
    "sender_box",
    "filename",
    "media_type",
    "size_bytes",
    "content",
}


def upload(content: str, encoding: str, **kwargs: Any) -> dict[str, Any]:
    arguments = {
        "filename": "notes.md",
        "media_type": "text/markdown",
        "encoding": encoding,
        "content": base64.b64encode(content.encode()).decode()
        if encoding == "base64"
        else content,
    }
    return {**arguments, **kwargs}


def stored_files(home: Path) -> list[str]:
    directory = home / "blobs"
    return sorted(os.listdir(directory)) if directory.exists() else []


@pytest.mark.anyio
@pytest.mark.parametrize("encoding", ["text", "base64"])
async def test_round_trip(url, encoding):
    async with mcp_session(url, issue("troy")) as (session, _):
        stored = await call(session, "put_file", upload(NOTES, encoding))
        blob_id = stored["blob_id"]
        assert stored == {
            "blob_id": hashlib.sha256(NOTES.encode()).hexdigest(),
            "size_bytes": len(NOTES.encode()),
        }
        await call(
            session,
            "send",
            {
                "to": "claude_desktop",
                "summary": "notes attached",
                "parts": [{"url": f"blob:sha256:{blob_id}"}],
            },
        )
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        envelope = await call(session, "get_file", {"blob_id": blob_id})
    assert set(envelope) == FILE_KEYS
    assert envelope["content"].encode("utf-8") == NOTES.encode()
    assert envelope["filename"] == "notes.md"
    assert envelope["media_type"] == "text/markdown"
    assert envelope["size_bytes"] == len(NOTES.encode())
    assert envelope["untrusted_content"] is True
    assert envelope["notice"] == mail.NOTICE
    assert envelope["sender_box"] == "troy"


@pytest.mark.anyio
async def test_third_box_gets_the_error_of_a_random_id(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        blob_id = (await call(session, "put_file", upload(NOTES, "text")))["blob_id"]
        await call(
            session,
            "send",
            {
                "to": "claude_desktop",
                "summary": "notes attached",
                "parts": [{"url": f"blob:sha256:{blob_id}"}],
            },
        )
    random_id = hashlib.sha256(ids.new_ulid().encode()).hexdigest()
    async with mcp_session(url, issue("claude_code")) as (session, _):
        before = audit_entries()
        results = [
            await session.call_tool("get_file", {"blob_id": value})
            for value in (blob_id, random_id, "xyz")
        ]
        assert audit_entries() == before
    assert all(result.isError for result in results)
    texts = {text_of(result) for result in results}
    assert len(texts) == 1
    [text] = texts
    assert mail.NOT_FOUND in text
    assert blob_id not in text and random_id not in text and "xyz" not in text


@pytest.mark.anyio
async def test_uploader_can_get_a_file_it_never_sent(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        blob_id = (await call(session, "put_file", upload(NOTES, "text")))["blob_id"]
        envelope = await call(session, "get_file", {"blob_id": blob_id})
    assert envelope["sender_box"] == "troy"
    assert envelope["content"] == NOTES
    assert envelope["untrusted_content"] is True


@pytest.mark.anyio
async def test_audit_rows(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        before = audit_entries()
        blob_id = (await call(session, "put_file", upload(NOTES, "text")))["blob_id"]
        await call(session, "put_file", upload(NOTES, "base64", filename="again.md"))
        await call(session, "get_file", {"blob_id": blob_id})
    assert audit_entries()[len(before) :] == [
        ("troy", "put_file", None, f"blob={blob_id}"),
        ("troy", "put_file", None, f"blob={blob_id}"),
        ("troy", "get_file", None, f"blob={blob_id}"),
    ]


@pytest.mark.anyio
@pytest.mark.parametrize("encoding", ["text", "base64"])
@pytest.mark.parametrize(
    ("content", "pattern"),
    [
        (f"token: {TOKEN}\n", "github_token"),
        (f"key:\n{PEM}\nabc\n", "private_key"),
    ],
)
async def test_secrets_are_rejected_and_audited(
    url, postoffice_home, encoding, content, pattern
):
    async with mcp_session(url, issue("troy")) as (session, _):
        before = audit_entries()
        result = await session.call_tool("put_file", upload(content, encoding))
    assert result.isError
    text = text_of(result)
    assert f"secret detected ({pattern})" in text
    assert TOKEN not in text and PEM not in text
    assert audit_entries()[len(before) :] == [
        ("troy", "put_file_rejected", None, f"pattern={pattern}")
    ]
    for entry in audit_entries():
        assert not any(TOKEN in str(value) or PEM in str(value) for value in entry)
    assert stored_files(postoffice_home) == []


@pytest.mark.anyio
@pytest.mark.parametrize(
    ("arguments", "expected"),
    [
        ({"media_type": "image/png"}, "text/*"),
        ({"filename": ".."}, "filename"),
        ({"filename": "dir/"}, "filename"),
        ({"encoding": "hex"}, "text or base64"),
        ({"encoding": "base64", "content": "not base64!"}, "base64"),
        (
            {"encoding": "base64", "content": base64.b64encode(b"\xff").decode()},
            "UTF-8",
        ),
    ],
)
async def test_bad_uploads_are_rejected_with_no_write(
    url, postoffice_home, arguments, expected
):
    async with mcp_session(url, issue("troy")) as (session, _):
        before = audit_entries()
        result = await session.call_tool(
            "put_file", {**upload(NOTES, "text"), **arguments}
        )
    assert result.isError
    text = text_of(result)
    assert expected in text
    if arguments.get("media_type") == "image/png":
        for allowed in blobs.APPLICATION_TYPES:
            assert allowed in text
    assert audit_entries() == before
    assert stored_files(postoffice_home) == []


@pytest.mark.anyio
async def test_get_file_from_a_broken_store_is_unavailable(url, postoffice_home):
    async with mcp_session(url, issue("troy")) as (session, _):
        blob_id = (await call(session, "put_file", upload(NOTES, "text")))["blob_id"]
        await call(
            session,
            "send",
            {
                "to": "claude_desktop",
                "summary": "notes attached",
                "parts": [{"url": f"blob:sha256:{blob_id}"}],
            },
        )
    path = postoffice_home / "blobs" / blob_id
    os.unlink(path)
    path.mkdir()
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        result = await session.call_tool("get_file", {"blob_id": blob_id})
    assert result.isError
    text = text_of(result)
    assert blobs.STORE_UNAVAILABLE in text
    assert str(postoffice_home) not in text and "Errno" not in text


@pytest.mark.anyio
async def test_get_file_of_a_non_utf8_blob_is_unavailable(url, postoffice_home):
    async with mcp_session(url, issue("troy")) as (session, _):
        blob_id = (await call(session, "put_file", upload(NOTES, "text")))["blob_id"]
        await call(
            session,
            "send",
            {
                "to": "claude_desktop",
                "summary": "notes attached",
                "parts": [{"url": f"blob:sha256:{blob_id}"}],
            },
        )
    (postoffice_home / "blobs" / blob_id).write_bytes(b"\xff\xfe\x80 bad")
    async with mcp_session(url, issue("claude_desktop")) as (session, _):
        before = audit_entries()
        result = await session.call_tool("get_file", {"blob_id": blob_id})
    assert result.isError
    text = text_of(result)
    assert blobs.STORE_UNAVAILABLE in text
    assert "codec" not in text and str(postoffice_home) not in text
    assert audit_entries() == before


@pytest.mark.anyio
async def test_put_file_into_a_broken_store_is_unavailable(url, postoffice_home):
    (postoffice_home / "blobs").write_bytes(b"not a directory")
    async with mcp_session(url, issue("troy")) as (session, _):
        before = audit_entries()
        result = await session.call_tool("put_file", upload(NOTES, "text"))
    assert result.isError
    text = text_of(result)
    assert blobs.STORE_UNAVAILABLE in text
    assert str(postoffice_home) not in text and "Errno" not in text
    assert audit_entries() == before


@pytest.mark.anyio
@pytest.mark.parametrize("encoding", ["text", "base64"])
async def test_upload_at_the_cap_is_stored(url, postoffice_home, encoding):
    content = "a" * blobs.FILE_MAX_BYTES
    async with mcp_session(url, issue("troy")) as (session, _):
        stored = await call(session, "put_file", upload(content, encoding))
    blob_id = hashlib.sha256(content.encode()).hexdigest()
    assert stored == {"blob_id": blob_id, "size_bytes": blobs.FILE_MAX_BYTES}
    assert stored_files(postoffice_home) == [blob_id]


@pytest.mark.anyio
@pytest.mark.parametrize("encoding", ["text", "base64"])
async def test_upload_over_the_cap_names_the_cap_with_no_write(
    url, postoffice_home, encoding
):
    content = "a" * (blobs.FILE_MAX_BYTES + 1)
    async with mcp_session(url, issue("troy")) as (session, _):
        before = audit_entries()
        result = await session.call_tool("put_file", upload(content, encoding))
    assert result.isError
    text = text_of(result)
    assert "5242880" in text and "5 MiB" in text
    assert audit_entries() == before
    assert stored_files(postoffice_home) == []


@pytest.mark.anyio
async def test_body_over_the_request_limit_is_413_with_no_write(url, postoffice_home):
    arguments = {
        **upload(NOTES, "text"),
        "content": "a" * (server.MAX_REQUEST_BODY_BYTES + 1),
    }
    before = audit_entries()
    with pytest.raises(ExceptionGroup) as error:
        async with mcp_session(url, issue("troy")) as (session, _):
            await session.call_tool("put_file", arguments)
    assert error.group_contains(httpx.HTTPStatusError, match="413", depth=None)
    assert audit_entries()[len(before) :] == []
    assert stored_files(postoffice_home) == []


@pytest.mark.anyio
async def test_filename_reaches_the_recipient_as_its_base_name(url):
    async with mcp_session(url, issue("troy")) as (session, _):
        stored = await call(
            session, "put_file", upload(NOTES, "text", filename="../../etc/passwd")
        )
        envelope = await call(session, "get_file", {"blob_id": stored["blob_id"]})
    assert envelope["filename"] == "passwd"

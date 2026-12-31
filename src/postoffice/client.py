"""`postoffice mail ...`: a one-shot command-line mail client for shell-only agents.

Each subcommand loads the box token itself (`token.load_token`), detects the
repo of `$POSTOFFICE_REPO_DIR` or the working directory with the shim's rules
(`shim.detect_process_repo`), opens one Streamable
HTTP MCP session, makes exactly one tool call and exits. There is no loop,
retry or polling. The `troy` box is refused before anything else: only the
post office window sends as `troy`. A troy token supplied any other way is
refused too: the server names the token's box in the `X-Postoffice-Box`
header of its `initialize` response, and a header naming `troy`, or naming
no valid box (an older server), exits 2 before any tool call. A result is printed as one JSON object on one line of
stdout: the tool's structured result with exit 0, or a tool error or local
refusal with exit 1. A connection failure prints one fixed
`postoffice mail: ...` line on stderr and exits 2; it never names the token,
the URL or an exception. The URL is the configured one, `$POSTOFFICE_URL`
or the default; the agent does not choose it, and a `--server` naming any
other URL is refused before anything else but the troy check. The token goes
only to a server on this machine: a URL whose host is not a loopback host is
refused before the token is loaded. The session (connect, initialize and
the call) runs under one deadline: `SEND_DEADLINE_SECONDS` for `send`, so a
held send's screening can finish, and `DEADLINE_SECONDS` for every other
command. Mail content is printed as JSON data only: nothing it contains is
run, opened, fetched or followed, and the only file written is a
`--save-to` target.
"""

import argparse
import json
import logging
import os
import sys
from pathlib import Path
from typing import Any

import anyio
import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client
from mcp.types import CallToolResult

from postoffice import shim, token

DEADLINE_SECONDS = 10.0
# A held send is screened before `send` returns: the postmaster's 60-second
# model call plus margin.
SEND_DEADLINE_SECONDS = 75.0
LOOPBACK_HOSTS = shim.LOOPBACK_HOSTS
loopback = shim.loopback
TOOLS = {
    "whoami": "whoami",
    "boxes": "list_boxes",
    "repos": "list_repos",
    "check": "check_box",
    "read": "read",
    "ack": "ack",
    "send": "send",
    "get-file": "get_file",
    "thread": "get_thread",
}


class Failed(Exception):
    """A connection failure; the message is the fixed text after `postoffice mail: `."""


class Refused(Exception):
    """A local refusal; the message is printed as `{"error": <message>}`."""


def read_body(path: str) -> str:
    """Return the `send` body from the file at `path`, or stdin for `-`."""
    try:
        data = sys.stdin.buffer.read() if path == "-" else Path(path).read_bytes()
    except OSError as exc:
        raise Refused(f"cannot read --file {path}: {exc.strerror}") from exc
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise Refused(f"--file {path} is not UTF-8 text") from exc


def tool_arguments(args: argparse.Namespace) -> dict[str, Any]:
    """Return the tool arguments for the subcommand; options only when given."""
    command: str = args.command
    if command == "check":
        options = {
            "repo": args.repo,
            "include_read": args.include_read or None,
            "limit": args.limit,
            "owed": args.owed or None,
        }
        return {key: value for key, value in options.items() if value is not None}
    if command in ("read", "ack"):
        arguments: dict[str, Any] = {"message_id": args.message_id}
        if command == "ack" and args.note is not None:
            arguments["note"] = args.note
        return arguments
    if command == "send":
        arguments = {
            "to": args.to,
            "summary": args.summary,
            "parts": [{"text": read_body(args.file)}],
        }
        options = {
            "kind": args.kind,
            "repo": args.repo,
            "thread_id": args.thread,
            "in_reply_to": args.in_reply_to,
            "response_expected": args.response_expected or None,
        }
        arguments.update(
            {key: value for key, value in options.items() if value is not None}
        )
        return arguments
    if command == "get-file":
        return {"blob_id": args.blob_id}
    if command == "thread":
        arguments = {"thread_id": args.thread_id}
        if args.last is not None:
            arguments["last_n"] = args.last
        return arguments
    return {}


async def call_tool(
    url: str, headers: dict[str, str], name: str, arguments: dict[str, Any]
) -> CallToolResult:
    """Make the one tool call under its deadline; a failure raises Failed.

    So does an initialize response whose `X-Postoffice-Box` names `troy` or
    no valid box (`shim.named_box`): then no tool is called.
    """
    deadline = SEND_DEADLINE_SECONDS if name == "send" else DEADLINE_SECONDS
    timeout = httpx.Timeout(deadline)
    responses: list[httpx.Response] = []
    named: shim.Named | None = None
    result: CallToolResult | None = None

    async def record(response: httpx.Response) -> None:
        responses.append(response)

    try:
        with anyio.fail_after(deadline):
            async with (
                shim.http_client(headers=headers, timeout=timeout) as http,
                streamable_http_client(url, http_client=http) as (read, write, _),
                ClientSession(read, write) as session,
            ):
                http.event_hooks["response"].append(record)
                await session.initialize()
                # The first response answers initialize and names the token's
                # box; the call is made only for an accepted one.
                named = shim.named_box(responses[0].headers)
                if named is shim.Named.ACCEPTED:
                    result = await session.call_tool(name, arguments)
    except TimeoutError as exc:
        if result is not None:
            return result
        if named in (None, shim.Named.ACCEPTED):
            raise Failed("server did not answer in time") from exc
    # Transport failures arrive as exception groups whose text may name the
    # URL; none of it is printed.
    except Exception as exc:
        # A failure closing the session after the call still reports the
        # result: the call has happened.
        if result is not None:
            return result
        if named in (None, shim.Named.ACCEPTED):
            if 401 in (response.status_code for response in responses):
                raise Failed("token refused") from exc
            raise Failed("server not reachable") from exc
    if result is None:
        if named is shim.Named.TROY:
            raise Failed(
                "refusing the troy box: only the post office window sends as troy"
            )
        raise Failed("refusing the server: it did not name the token's box")
    return result


def error_output(result: CallToolResult) -> dict[str, Any]:
    """Return the JSON printed for a tool error result."""
    if isinstance(result.structuredContent, dict):
        return result.structuredContent
    text = " ".join(block.text for block in result.content if block.type == "text")
    return {"error": text}


def structured(result: CallToolResult) -> dict[str, Any]:
    """Return a successful result's structured content."""
    if not isinstance(result.structuredContent, dict):
        raise Refused("the server returned no structured result")
    return result.structuredContent


def run(args: argparse.Namespace) -> tuple[int, dict[str, Any]]:
    """Run one subcommand; return its exit code and stdout object, or raise."""
    # Only the post office window sends as troy.
    if token.box_id() == "troy":
        raise Failed("refusing the troy box: only the post office window sends as troy")
    name = TOOLS[args.command]
    url = os.environ.get("POSTOFFICE_URL") or shim.DEFAULT_URL
    # The agent does not choose the URL: --server must name the configured
    # one, and the token never goes off this machine.
    if args.server is not None and shim.strip_userinfo(
        args.server
    ) != shim.strip_userinfo(url):
        raise Failed("refusing --server: it is not the configured server URL")
    if not loopback(url):
        raise Failed("refusing to send the token to a server off this machine")
    top, repo_headers = shim.detect_process_repo()
    save_to: str | None = getattr(args, "save_to", None)
    overwrite: bool = getattr(args, "overwrite", False)
    try:
        target = None
        if save_to is not None:
            target = shim.resolve_save_to(top, save_to, overwrite)
        arguments = tool_arguments(args)
        token_value = token.load_token()
        if token_value is None:
            box = token.box_id()
            hint = (
                f"postoffice admin issue-token {box} --keychain"
                if box
                else "set POSTOFFICE_BOX"
            )
            raise Failed(f"no token (set POSTOFFICE_TOKEN, or run: {hint})")
        headers = {"Authorization": f"Bearer {token_value}", **repo_headers}
        result = anyio.run(
            call_tool, shim.strip_userinfo(url), headers, name, arguments
        )
        if result.isError:
            return 1, error_output(result)
        output = structured(result)
        if name != "get_file":
            return 0, output
        try:
            data = shim.content_of(result).encode("utf-8")
        except shim.Unreachable as exc:
            raise Refused("the server returned no file content") from exc
        if target is None:
            if len(data) > shim.INLINE_MAX_BYTES:
                raise Refused(
                    f"file is {len(data)} bytes, over the {shim.INLINE_MAX_BYTES}-byte"
                    " inline limit: run get-file again with --save-to to write it"
                    " into the repo"
                )
            return 0, output
        shim.write_file(target, data, overwrite)
        return 0, {"saved_to": target.relative.as_posix(), "size_bytes": len(data)}
    except shim.SaveError as refused:
        return 1, {"error": str(refused)}
    except Refused as refused:
        return 1, {"error": str(refused)}


def main(args: argparse.Namespace) -> int:
    """Run `postoffice mail <command>`; print its output and return the exit code."""
    # The MCP client logs transport errors with tracebacks; none may reach
    # stderr.
    logging.disable(logging.CRITICAL)
    try:
        code, output = run(args)
    except Failed as failure:
        print(f"postoffice mail: {failure}", file=sys.stderr)
        return 2
    # ensure_ascii (the default) prints control characters and escape
    # sequences in mail content only as JSON escapes.
    print(json.dumps(output))
    return code

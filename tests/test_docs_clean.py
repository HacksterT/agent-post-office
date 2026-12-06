"""The setup guide and the gate checklist hold no secrets, usernames or hosts."""

import re
from pathlib import Path

import pytest

from postoffice import scan

ROOT = Path(__file__).resolve().parent.parent
DOCS = [
    ROOT / "docs" / "setup.md",
    ROOT / "docs" / "postal-rules.example.md",
    ROOT / "scripts" / "phase1-gate.md",
]
LOCAL_HOSTS = {"127.0.0.1", "localhost"}
URL = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*://([^/\s:\"'`<>)]*)")
HOME_DIR = re.compile(r"/(?:Users|home)/(.)")
IPV4 = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")
# A dotted name ending in a common top-level domain, or a private-network
# suffix, reads as a hostname. File names (setup.md, settings.json) don't.
HOSTNAME = re.compile(
    r"\b[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
    r"\.(?:com|org|net|io|ai|dev|app|gov|edu|mil|co|us|uk|cloud|internal|lan|local|home|arpa)\b",
    re.IGNORECASE,
)


@pytest.mark.parametrize("path", DOCS, ids=lambda path: path.name)
def test_doc_is_clean(path):
    text = path.read_text()
    assert scan.find_secret(text) is None
    assert {match.group(1) for match in HOME_DIR.finditer(text)} <= {"<"}
    assert {match.group(1) for match in URL.finditer(text)} <= LOCAL_HOSTS
    assert set(IPV4.findall(text)) <= LOCAL_HOSTS
    assert HOSTNAME.findall(text) == []


def test_checks_catch_what_they_guard():
    """The patterns above flag a real home path, an outside URL and a host."""
    assert [m.group(1) for m in HOME_DIR.finditer("/home/someone/x")] == ["s"]
    assert [m.group(1) for m in URL.finditer("see https://example.org/x")] == [
        "example.org"
    ]
    assert HOSTNAME.findall("ssh mini.tailnet.ts.net") != []
    assert HOSTNAME.findall("docs/setup.md and settings.json") == []

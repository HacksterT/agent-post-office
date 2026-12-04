import hashlib
import json

import pytest

from postoffice import ids, scan

# Every fake secret is assembled at runtime from a split prefix and filler, so
# the repository holds no literal a secret scanner would flag.
FILLER = "Ab3dE5gH7jK9mN1pQ2rS4tU6vW8xY0zA"


def body(length: int, alphabet: str = FILLER) -> str:
    return (alphabet * (length // len(alphabet) + 1))[:length]


def pem(kind: str, suffix: str = "") -> str:
    label = f"{kind} PRIVATE KEY" if kind else "PRIVATE KEY"
    return "-----" + "BEGIN " + label + suffix + "-----"


def as_parts_json(text: str) -> str:
    """Serialise one text part the way `mail.send` does."""
    return json.dumps([{"text": text}], ensure_ascii=False, separators=(",", ":"))


FAKES = {
    "private_key": [
        pem("RSA"),
        pem("EC"),
        pem("OPENSSH"),
        pem(""),
        pem("PGP", " BLOCK"),
    ],
    "aws_access_key_id": [
        "AK" + "IA" + body(16, "QWERTYUPASDFGHJK2345"),
        "AS" + "IA" + body(16, "ZXCVBNM234567QWE"),
    ],
    "github_token": [
        "gh" + "p_" + body(36),
        "gh" + "o_" + body(36),
        "gh" + "s_" + body(36),
        "github" + "_pat_" + body(82, FILLER + "_"),
    ],
    "anthropic_api_key": ["sk-" + "ant-" + "api03-" + body(90, FILLER + "-_")],
    "api_key": ["sk-" + body(48), "sk-" + "proj-" + body(60, FILLER + "-_")],
    "slack_token": ["xo" + "xb-" + "1234567890-" + body(24)],
    "google_api_key": ["AI" + "za" + body(35, FILLER + "-_")],
    "jwt": ["ey" + "J" + body(20) + ".ey" + "J" + body(30) + "." + body(43)],
    "postoffice_token": ["po" + "_" + body(43, FILLER + "-_")],
}


@pytest.mark.parametrize(
    ("name", "fake"),
    [(name, fake) for name, fakes in FAKES.items() for fake in fakes],
)
def test_every_pattern_hits(name, fake):
    assert scan.find_secret(fake) == name
    assert scan.find_secret(f"here it is: {fake} (keep it safe)") == name
    serialised = json.dumps([{"text": "line one\n" + fake}], ensure_ascii=False)
    assert scan.find_secret(serialised) == name


# Control characters json.dumps writes as an escape that ends in a word
# character, so a plain word-boundary check would miss a token right after one.
CONTROLS = [("\b", "\\b"), ("\f", "\\f"), ("\x00", "\\u0000")]


@pytest.mark.parametrize(("control", "escape"), CONTROLS, ids=["bs", "ff", "nul"])
@pytest.mark.parametrize(
    ("name", "fake"),
    [(name, fake) for name, fakes in FAKES.items() for fake in fakes],
)
def test_every_pattern_hits_after_a_control_escape(name, fake, control, escape):
    text = as_parts_json("see" + control + fake)
    assert escape + fake in text
    assert scan.find_secret(text) == name


def test_patterns_cover_the_required_names():
    assert set(FAKES) <= {name for name, _ in scan.PATTERNS}


def test_anthropic_key_is_named_before_generic_sk_key():
    names = [name for name, _ in scan.PATTERNS]
    assert names.index("anthropic_api_key") < names.index("api_key")


@pytest.mark.parametrize(
    "text",
    [
        "Please review the draft and send me your notes by Friday.",
        "The risk-assessment for task-based scheduling is in docs/design.md.",
        hashlib.sha1(b"commit").hexdigest(),
        hashlib.sha256(b"blob").hexdigest(),
        "blob:sha256:" + hashlib.sha256(b"blob").hexdigest(),
        ids.new_ulid(),
        "repo_" + body(43, "abcdefghij_"),
        "po" + "_" + body(20),
        "gh" + "p_" + body(10),
        "",
    ],
)
def test_clean_text_returns_none(text):
    assert scan.find_secret(text) is None


@pytest.mark.parametrize(("control", "escape"), CONTROLS, ids=["bs", "ff", "nul"])
@pytest.mark.parametrize(
    "clean",
    [
        hashlib.sha1(b"commit").hexdigest(),
        hashlib.sha256(b"blob").hexdigest(),
        ids.new_ulid(),
    ],
)
def test_clean_text_after_a_control_escape_returns_none(clean, control, escape):
    text = as_parts_json("see" + control + clean)
    assert escape + clean in text
    assert scan.find_secret(text) is None


def test_result_never_holds_the_match():
    fake = "gh" + "p_" + body(36)
    result = scan.find_secret(fake)
    assert result is not None
    assert fake not in result

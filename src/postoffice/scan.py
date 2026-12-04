"""Secret-pattern scanning for mail and files: plain text in, a pattern name out.

find_secret never returns or logs the matched text, only the name of the
pattern it hit, so callers can report and audit a rejection safely.
"""

import re

# A token starts at the beginning of a word, or right after a JSON escape
# that ends in a word character (\b, \f, \n, \r, \t or \uXXXX), since `send`
# scans the serialised parts. Python's re needs fixed-width lookbehinds.
_START = r"(?:(?<![A-Za-z0-9_-])|(?<=\\[bfnrt])|(?<=\\u[0-9a-fA-F]{4}))"
# A fixed-length token is not followed by more token characters.
_END = r"(?![A-Za-z0-9_-])"

# Checked in order: the first hit names the pattern. sk-ant- comes before the
# generic sk- pattern.
PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = tuple(
    (name, re.compile(pattern))
    for name, pattern in (
        ("private_key", r"-----BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY(?: BLOCK)?-----"),
        ("aws_access_key_id", _START + r"(?:AKIA|ASIA)[A-Z0-9]{16}" + _END),
        (
            "github_token",
            _START + r"(?:gh[ops]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{60,})",
        ),
        ("anthropic_api_key", _START + r"sk-ant-[A-Za-z0-9_-]{32,}"),
        ("api_key", _START + r"sk-[A-Za-z0-9_-]{32,}"),
        ("slack_token", _START + r"xox[abprs]-[A-Za-z0-9-]{10,}"),
        ("google_api_key", _START + r"AIza[A-Za-z0-9_-]{35}" + _END),
        (
            "jwt",
            _START + r"eyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}",
        ),
        ("postoffice_token", _START + r"po_[A-Za-z0-9_-]{43}" + _END),
    )
)


def find_secret(text: str) -> str | None:
    """Return the name of the first secret pattern found in `text`, or None."""
    for name, pattern in PATTERNS:
        if pattern.search(text) is not None:
            return name
    return None

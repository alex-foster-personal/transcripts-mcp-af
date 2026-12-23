"""Pattern-based masking of token-shaped strings."""

from __future__ import annotations

import re

REDACTED = "[REDACTED]"

# A pattern with a capture group keeps group 1 (the name of the thing) and masks the rest.
SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?(?:-----END [A-Z ]*PRIVATE KEY-----|\Z)", re.DOTALL),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),
    re.compile(r"\bsk-(?:proj|svcacct)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\b(?:sk|xai)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"(?:ghp|gho|ghu|ghs|ghr|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"xox[abposr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"tskey-[A-Za-z0-9-]{10,}"),
    re.compile(r"dp\.(?:st|pt|sa|ct)\.[A-Za-z0-9_.-]{20,}"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/-]{16,}=*"),
    re.compile(r"eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"),
    re.compile(r"([a-z][a-z0-9+.-]{1,20}://)[^\s/:@'\"]+:[^\s/@'\"]+(?=@)"),
    re.compile(r"(?i)\b([A-Z0-9_]*(?:TOKEN|SECRET|PASSWORD|API_KEY|AUTHKEY)[A-Z0-9_]*=)[^\s\[]\S*"),
    re.compile(r'(?i)((?:TOKEN|SECRET|PASSWORD|API_?KEY|AUTHKEY)"\s*:\s*")(?:[^"\\]|\\.)+'),
    # The same pair inside a JSON string, where each quote carries backslashes.
    re.compile(r'(?i)((?:TOKEN|SECRET|PASSWORD|API_?KEY|AUTHKEY)\\+"\s*:\s*\\+")[^"\\]+'),
)


def _mask(match: re.Match[str]) -> str:
    return (match.group(1) if match.re.groups else "") + REDACTED


def redact(text: str) -> str:
    for pattern in SECRET_PATTERNS:
        text = pattern.sub(_mask, text)
    return text

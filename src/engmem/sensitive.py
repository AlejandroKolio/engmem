import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Finding:
    field: str | None
    line: int | None
    category: str

    @property
    def message(self) -> str:
        if self.field is None:
            return self.category
        return f"sensitive input ({self.category} in {self.field}, line {self.line})"

    @property
    def refusal(self) -> str:
        if self.field is None:
            return f"{self.message}. Retry when the check is available."
        return f"{self.message}. Replace the value with <placeholder> and retry."

    @property
    def warning(self) -> str:
        return f"{self.message}, logging skipped."


_UNAVAILABLE = Finding(None, None, "sensitive input check unavailable")
_CATEGORIES = {
    "pem": "private key",
    "github": "GitHub token",
    "slack": "Slack token",
    "aws": "AWS access key ID",
    "uri": "URI password",
    "bearer": "Bearer credential",
    "assignment": "credential assignment",
}
_MARKER = re.compile(
    r"(?P<pem>-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED) )?PRIVATE KEY-----)"
    r"|(?P<github>\b(?:gh[pousr]_[a-zA-Z0-9]{36}|github_pat_[a-zA-Z0-9_]{82})\b)"
    r"|(?P<slack>\bxoxb-\d{10,13}-\d{10,13}-[a-zA-Z0-9]{24}\b)"
    r"|(?P<aws>\b(?:AKIA|ASIA)[A-Z0-9]{16}\b)"
)
_CONTEXT = re.compile(
    r"\b[a-zA-Z][a-zA-Z0-9+.-]{0,31}://[^:/@?#\s]*:(?P<uri>[^/@?#\s]+)@"
    r"|(?P<bearer>(?i:\bbearer)\s+)"
    r"|(?P<assignment>(?i:(?:\b|_)(?:(?:pg)?password|passwd|(?:client)?secret"
    r"|secret[_-]?(?:access[_-]?)?key|(?:access|refresh|auth)?token|api[ _-]?key))"
    r"""['"]?\s*(?:=(?!=)|:(?![:/]))\s*)"""
)
_VALUE = re.compile(
    r"""'[^']*'|"[^"]*"|`[^`]*`|\$?\{\{[^{}]+\}\}"""
    r"""|<[^<>\s]+>(?=\.(?:\s|$))|[^\s,;&'"`]+"""
)
_BEARER_PROSE = {"authentication", "credentials", "token", "tokens"}
_PLACEHOLDER = re.compile(
    r"\$\{[^{}]+\}|\$\w+|\$?\{\{[^{}]+\}\}|<[^<>]+>"
    r"|\[?redacted\]?|masked|null|x{3,}|[*•.…]+",
    re.IGNORECASE,
)


def _detect(line: str) -> str | None:
    marker = _MARKER.search(line)
    for match in _CONTEXT.finditer(line):
        if marker and marker.start() <= match.start():
            break
        kind = match.lastgroup
        if kind == "uri":
            value = match["uri"]
        else:
            if line.startswith("#", match.end()) and not match[0].endswith("="):
                continue
            literal = _VALUE.match(line, match.end())
            if not literal:
                continue
            value = literal[0]
            if value[0] in "'\"`":
                value = value[1:-1].strip()
            if kind == "bearer" and value.rstrip(".!?:)").lower() in _BEARER_PROSE:
                continue
        if value and not _PLACEHOLDER.fullmatch(value):
            return _CATEGORIES[kind]
    return _CATEGORIES[marker.lastgroup] if marker else None


def check(**fields: str | None) -> Finding | None:
    try:
        for field, text in fields.items():
            if text is None:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                if category := _detect(line):
                    return Finding(field, number, category)
    except Exception:
        return _UNAVAILABLE
    return None

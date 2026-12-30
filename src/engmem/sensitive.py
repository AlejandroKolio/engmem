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
    "api": "API key",
    "gitlab": "GitLab token",
    "npm": "npm token",
    "jwt": "JSON Web Token",
    "uri": "URI password",
    "bearer": "Bearer credential",
    "assignment": "credential assignment",
}
_MARKER = re.compile(
    r"(?P<pem>-----BEGIN (?:(?:RSA|EC|DSA|OPENSSH|ENCRYPTED) )?PRIVATE KEY-----)"
    r"|(?P<github>\b(?:gh[pousr]_[a-zA-Z0-9]{36}|github_pat_[a-zA-Z0-9_]{82})\b)"
    r"|(?P<slack>\bxoxb-\d{10,13}-\d{10,13}-[a-zA-Z0-9]{24}\b"
    r"|(?<![\w-])(?:xox[aeprs]|xapp)-(?=[a-zA-Z-]{0,20}\d)(?![\w-]{0,40}x{8})[a-zA-Z0-9-]{24,})"
    r"|(?P<aws>\b(?:AKIA|ASIA)[A-Z0-9]{16}\b)"
    r"|(?P<api>(?<![\w-])(?:sk-(?:proj|svcacct|admin|ant)-|sk-(?=[a-zA-Z0-9]{48}\b)|[sr]k_live_)"
    r"(?=[\w-]{0,80}\d)(?=[\w-]{0,80}[a-z])(?=[\w-]{0,80}[A-Z])[\w-]{20,}"
    r"|(?<![\w-])AIza[\w-]{35}(?![\w-]))"
    r"|(?P<gitlab>(?<![\w-])glpat-(?=[\w-]{0,40}\d)[\w-]{20,})"
    r"|(?P<npm>\bnpm_[a-zA-Z0-9]{36}\b)"
    r"|(?P<jwt>(?<![\w-])eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,})"
)
# a bare `pass` is a test result; it names a password only next to an account or a service
_ACCOUNT = (
    r"(?:db|database|mysql|mariadb|postgres|pg|mongo|redis|rabbitmq|smtp|mail|email|ftp|sftp|ssh"
    r"|ldap|admin|root|user|proxy)"
)
_CONTEXT = re.compile(
    r"\b[a-zA-Z][a-zA-Z0-9+.-]{0,31}://[^:/@?#\s]*:(?P<uri>[^/@?#\s]+)@"
    r"|(?P<bearer>(?i:\bbearer)\s+)"
    r"|(?P<assignment>(?:(?i:(?:\b|_)(?:(?:pg)?password|passwd|(?:client)?secret"
    r"|secret[_-]?(?:access[_-]?)?key|(?:access|refresh|auth)?token|api[ _-]?key"
    rf"|{_ACCOUNT}[_-]?(?:pass|pwd)))"
    r"|(?<=[a-z0-9])(?:Password|Passwd|Secret(?:(?:Access)?Key)?|ApiKey"
    r"|(?<!Page)(?<!page)(?<!ation)Token))"
    r"""['"]?\s*(?::=|=(?!=)|:(?![:/]))\s*)"""
)
_VALUE = re.compile(
    r"""'[^']*'|"[^"]*"|`[^`]*`|\$?\{\{[^{}]+\}\}"""
    r"""|<[^<>\s]+>(?=\.(?:\s|$))|[^\s,;&'"`]+"""
)
_BEARER_PROSE = {"authentication", "credentials", "token", "tokens"}
_PLACEHOLDER = re.compile(
    r"\$\{[^{}]+\}|\$\w+|\$?\{\{[^{}]+\}\}|<[^<>]+>"
    r"|\[?redacted\]?|masked|null|x{3,}|[*•.…]+"
    r"|\$env:\w+|%[a-z_]\w*%|%s|\{[a-z_][\w.]*\}|\?|:[a-z_]\w*"
    r"|\$\((?!\s*(?:echo|printf)\b)[^()]*\)",
    re.IGNORECASE,
)
_END = r"""(?=[\s,;)\]}'"`&?]|\.(?:\s|$)|$)"""
_NAMES = (
    r"(?:str|string|bytes|bytearray|int|integer|long|float|double|number|bool|boolean|char|text"
    r"|varchar|uuid|any|object|void|unknown|never|secretstr|optional|required|none|null|undefined)"
)
_TYPE = re.compile(
    rf"(?:{_NAMES}(?:\[\]|\(\d+\))?"
    r"|(?:optional|option|list|mapped|promise|final|classvar)[\[<][\w .,|\[\]]{1,80}[\]>])"
    rf"(?:\s*\|\s*{_NAMES})*(?:(?P<default>\s*=\s*)|{_END})",
    re.IGNORECASE,
)
_CALL_ARGS = r"[a-zA-Z_][\w.]*(?:\s*,\s*[a-zA-Z_][\w.]*)*"
_REFERENCE = re.compile(
    r"(?:(?i:none|nil|null|undefined|true|false)"
    r"|(?:os\.environ|process\.env|import\.meta\.env|System\.(?:getenv|getProperty)"
    r"|os\.[gG]etenv|getenv|env|ENV)"
    r"""(?:\.\w+(?![\w(])|\[['"]?\w+['"]?\]|(?:\.get)?\(['"]?[\w.-]+['"]?\))"""
    r"|(?:self|this|cls|config|cfg|settings|args|opts|options|props|secrets|var|local|request|req"
    r"|ctx|context|params|credentials)(?:\??\.[a-zA-Z_]\w*)+(?:\(\))?"
    rf"|(?:await\s+|new\s+)?[a-zA-Z_][\w.]*\((?:{_CALL_ARGS})?\)"
    r"|[a-zA-Z_][\w.]*\[\w+(?:\s*[+-]\s*\w+)?\]"
    r"|\$\((?!\s*(?:echo|printf)\b)[^()]*\)"
    r"|!(?:Ref|GetAtt|ImportValue|env|secret|vault)\b"
    r"|(?:(?:[a-z]\w*_)?(?:password|passwd|secret|token|api_key|key)|[a-z]\w*_pass"
    r"|[a-z][a-zA-Z0-9]*(?:Password|Pass|Secret|Token|Key))(?=\s*[,)}]))"
    rf"{_END}(?!\s*(?:\|\||\?\?|or\b|\+)\s*['\"])"
)
_KEY_PREFIX = re.compile(r"""\s*(?:-\s+)?(?:export\s+)?['"]?[\w.-]*""")
_BLOCK = re.compile(r"[|>][+-]?\d?[+-]?\s*(?:#.*)?")
_BARE = re.compile(r"[^\s:#-][^\s:]*")
_BLOCK_LINES = 50


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _is_literal(value: str) -> bool:
    return bool(value) and not _PLACEHOLDER.fullmatch(value)


def _block_is_literal(indent: int, following: list[str]) -> bool:
    for line in following:
        if not line.strip():
            continue
        if _indent(line) <= indent:
            return False
        if _is_literal(line.strip()):
            return True
    return False


def _next_line_is_literal(line: str, bare_allowed: bool) -> bool:
    text = line.strip().rstrip(",;)")
    if text[:1] in ("'", '"', "`"):
        return _is_literal(text.strip(text[0]).strip())
    if not bare_allowed or not _BARE.fullmatch(text):
        return False
    return _is_literal(text) and not _TYPE.match(text) and not _REFERENCE.match(text)


def _assigned_literal(line: str, match: re.Match, following: list[str]) -> bool:
    """Whether a literal is assigned on this line, or on the lines its syntax continues to."""
    start = match.end()
    if ":" in match[0] and ":=" not in match[0] and (kind := _TYPE.match(line, start)):
        if kind["default"] is None:
            return False
        start = kind.end()
    if _REFERENCE.match(line, start):
        return False
    after = following[0] if following else ""
    rest = line[start:].strip()
    if not rest:
        if not _KEY_PREFIX.fullmatch(line, 0, match.start()):
            return False
        return _next_line_is_literal(after, bare_allowed=_indent(after) > _indent(line))
    if _BLOCK.fullmatch(rest):
        return _block_is_literal(_indent(line), following)
    if rest in ("\\", "(", "["):
        return _next_line_is_literal(after, bare_allowed=rest == "\\")
    if rest == "{":
        return False
    if rest[:3] in ('"""', "'''"):
        return _is_literal((rest[3:].split(rest[:3])[0] or after).strip())
    literal = _VALUE.match(line, start)
    if literal:
        value = literal[0]
        return _is_literal(value[1:-1].strip() if value[0] in "'\"`" else value)
    quote = rest[0]
    if quote not in "'\"`" or line.count(quote, 0, start) % 2:
        return False
    return _is_literal((rest[1:] or after).strip())


def _detect(line: str, following: list[str]) -> str | None:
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
            if kind == "assignment":
                if _assigned_literal(line, match, following):
                    return _CATEGORIES[kind]
                continue
            literal = _VALUE.match(line, match.end())
            if not literal:
                continue
            value = literal[0]
            if value[0] in "'\"`":
                value = value[1:-1].strip()
            if value.rstrip(".!?:)").lower() in _BEARER_PROSE:
                continue
        if _is_literal(value):
            return _CATEGORIES[kind]
    return _CATEGORIES[marker.lastgroup] if marker else None


def check(**fields: str | None) -> Finding | None:
    try:
        for field, text in fields.items():
            if text is None:
                continue
            lines = text.splitlines()
            for number, line in enumerate(lines, 1):
                if category := _detect(line, lines[number:number + _BLOCK_LINES]):
                    return Finding(field, number, category)
    except Exception:
        return _UNAVAILABLE
    return None

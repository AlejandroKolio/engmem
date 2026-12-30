"""B17: common token formats, compound field names, values on the next line, and ordinary code."""

import time

import pytest

from engmem import sensitive

BODY = "Ab3dE5gH7jK9mN1pQ3rS5tU7"
JWT = ".".join(("eyJ" + "hbGciOiJIUzI1NiJ9", "eyJ" + "zdWIiOiIxMjM0NTYifQ", "c2lnbmF0dXJlLXZhbHVl"))

BLOCKED = [
    ("sk-" + "proj-" + BODY, "API key", BODY),
    ("sk-" + "ant-api03-" + BODY, "API key", BODY),
    ("key is " + "sk-" + "svcacct-" + BODY + ".", "API key", BODY),
    ("sk_" + "live_" + BODY, "API key", BODY),
    ("AI" + "za" + "Sy7" * 11 + "Qw", "API key", "Sy7Sy7"),
    ("glp" + "at-" + BODY, "GitLab token", BODY),
    ("npm" + "_" + "Ab3" * 12, "npm token", "Ab3Ab3"),
    ("xox" + "p-" + "1" * 11 + "-" + "2" * 11 + "-" + BODY, "Slack token", BODY),
    ("xap" + "p-1-A0123-" + BODY, "Slack token", BODY),
    (f"cookie {JWT}", "JSON Web Token", "c2lnbmF0"),
    ("jwtSecret=Canary731", "credential assignment", "Canary731"),
    ("dbPassword: Canary731", "credential assignment", "Canary731"),
    ('"botToken": "Canary731"', "credential assignment", "Canary731"),
    ("stripeApiKey = 'Canary731'", "credential assignment", "Canary731"),
    ("appSecretKey=Canary731", "credential assignment", "Canary731"),
    ("DB_PASS=Example731", "credential assignment", "Example731"),
    ("export MYSQL_PASS='Example731'", "credential assignment", "Example731"),
    ("dbPass: Example731", "credential assignment", "Example731"),
    ("smtp-pass: Example731", "credential assignment", "Example731"),
    ("APP_DB_PWD=Example731", "credential assignment", "Example731"),
    ("DB_PASS:\n  Example731", "credential assignment", "Example731"),
    ("password := \"Canary731\"", "credential assignment", "Canary731"),
    ("password: str = 'Canary731'", "credential assignment", "Canary731"),
    ("token = os.getenv('TOKEN') or 'Canary731'", "credential assignment", "Canary731"),
    ("secret: process.env.SECRET || 'Canary731'", "credential assignment", "Canary731"),
    ("password = os.environ.get('PW', 'Canary731')", "credential assignment", "Canary731"),
    ("password: 'string'", "credential assignment", None),
    ("password: |\n  Canary731", "credential assignment", "Canary731"),
    ("password: >-  # folded\n\n  Canary731 words", "credential assignment", "Canary731"),
    ("secret: |\n  <placeholder>\n  Canary731", "credential assignment", "Canary731"),
    ("password:\n  Canary731", "credential assignment", "Canary731"),
    ('"password":\n  "Canary731",', "credential assignment", "Canary731"),
    ("- token:\n    Canary731", "credential assignment", "Canary731"),
    ("password = \"\"\"\nCanary731\n\"\"\"", "credential assignment", "Canary731"),
    ("password = \"\"\"Canary731\nmore\"\"\"", "credential assignment", "Canary731"),
    ("password: \"Canary731\n  tail\"", "credential assignment", "Canary731"),
    ("export TOKEN=\\\nCanary731", "credential assignment", "Canary731"),
    ("password = (\n    'Canary731'\n)", "credential assignment", "Canary731"),
]

ORDINARY = [
    "password: str", "password: string;", "jwtSecret: string", "def login(user: str, password: str) -> None:",
    "token: Optional[str] = None", "token: str | None = None", "accessToken: Promise<string>",
    "val apiKey: String,", "password: SecretStr", "secret: bytes", "password: varchar(255)",
    "token: boolean", "password = None", "token = undefined;",
    "password = os.environ['DB_PASSWORD']", "token = os.getenv(\"TOKEN\")",
    "password: process.env.DB_PASSWORD,", "apiKey = System.getenv(\"API_KEY\");",
    "password = self.password", "token = settings.api_token", "password = var.db_password",
    "token = get_token()", "token = await fetchToken(client)", "connect(user=user, password=password)",
    "connect(password=db_password, port=1)", "{ token: authToken }",
    "TOKEN=$(vault read -field=token app)", 'TOKEN="$(vault read app)"', "password: $env:DB_PASSWORD",
    "password=%DB_PASSWORD%", 'f"Bearer {token}"', "https://user:{password}@host",
    "WHERE password = ?", "WHERE token = :token", "password: !Ref DbPassword",
    '"token=" + token', "def read(self) -> Token:\n    \"\"\"Next token.\"\"\"", "nextToken = tokens[idx + 1]",
    "DB_PASS=$DB_PASSWORD", "DB_PASS=${DB_PASS}",
    "dbPass: process.env.DB_PASS,", "db_pass = os.environ['DB_PASS']", "connect(password=db_pass)",
    "db_pass: str", "DB_PASS=<placeholder>", "PASS: test_login", "PASS: 12", "RESULT: PASS",
    "test_pass=12", "first_pass = 1", "TESTS_PASS: 5232", "| db | PASS |", "PASS=3 FAIL=0",
    "pass: true", "compass: north", "PWD=/home/dev", "db_passed: 4", "nextPageToken=abc", "cancellationToken: ct", "maxTokens=4096",
    "sk-" + "proj-migration-2026-planning-notes", "sk-" + "ant-" + "x" * 24, "scikit sk-learn 1.5",
    "eyJ alone", "xox" + "p-notes", "The JWT secret is rotated monthly.",
    "password: |\n  <placeholder>", "password: |\nnext: 1", "password:\n  <placeholder>",
    "password:\n  type: string", "password:\n  - required", "secret:\n  string", "password:\nuser: bob",
    "Rotate the token:\n  yes", "token = (\n    get_token()\n)", "secret: {\n  name: db", "TOKEN=\\\n$OTHER",
    'password = """\n<placeholder>\n"""',
]


@pytest.mark.parametrize(("text", "category", "value"), BLOCKED)
def test_a_credential_is_refused_without_repeating_it(text, category, value):
    finding = sensitive.check(document="Note\n" + text)
    assert finding == sensitive.Finding("document", 2, category)
    if value:
        for shown in (repr(finding), finding.refusal, finding.warning):
            assert value not in shown


@pytest.mark.parametrize("text", ORDINARY)
def test_types_references_and_placeholders_are_ordinary(text):
    assert sensitive.check(document=text) is None


def test_both_lists_meet_the_agreed_minimum():
    assert len(BLOCKED) >= 20 and len(ORDINARY) >= 20


@pytest.mark.parametrize("text", [
    "sk-" + "ant-" * 60_000, "eyJ" + "-eyJ" * 60_000, "xox" + "p-xoxp" * 40_000,
    "token=" + "a." * 100_000, "token=f(" + "a," * 100_000, "token: Optional[" + "[" * 200_000,
    "token: " + "str | " * 40_000, "token=" * 40_000,
    "\n".join(" " * n + "token: |" for n in range(1500)), "password: \"" * 20_000,
], ids=range(10))
def test_hostile_input_is_scanned_in_reasonable_time(text):
    started = time.perf_counter()
    sensitive.check(document=text)
    assert time.perf_counter() - started < 5

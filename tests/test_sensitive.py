import pytest

from engmem import sensitive


@pytest.mark.parametrize("kind", ["", "RSA ", "EC ", "DSA ", "OPENSSH ", "ENCRYPTED "])
def test_private_key_openings_in_code_blocks(kind):
    marker = "-----BEGIN " + kind + "PRIVATE KEY-----"
    assert sensitive.check(document=f"Note\r\n```pem\r\n{marker}\r\n```") == sensitive.Finding(
        "document", 3, "private key"
    )


@pytest.mark.parametrize(("token", "category"), [
    ("ghp_" + "Ab3" * 12, "GitHub token"),
    ("https://ghp_" + "Ab3" * 12 + ":<placeholder>@host", "GitHub token"),
    ("github_pat_" + "B" * 22 + "_" + "z" * 59, "GitHub token"),
    ("xoxb-" + "1" * 11 + "-" + "2" * 13 + "-" + "A" * 24, "Slack token"),
    ("AKIA" + "B2" * 8, "AWS access key ID"),
    ("ASIA" + "Z3" * 8, "AWS access key ID"),
    ("Authorization: bearer abcDEF", "Bearer credential"),
    ("Bearer eyJ0eXAiOi.test.signature", "Bearer credential"),
    ("postgresql://dev:sample!@db/test", "URI password"),
    ("redis://:a%2Fb:c@db", "URI password"),
    ("export DB_PASSWORD='fake value'", "credential assignment"),
    ("AWS_SECRET_ACCESS_KEY=sample-123", "credential assignment"),
    ('{"apiKey": "sample value"}', "credential assignment"),
    ("'client-secret': 'sample value'", "credential assignment"),
    ("access_token: sample-123", "credential assignment"),
    ("PGPASSWORD=short", "credential assignment"),
    ('{"accessToken":"fake"}', "credential assignment"),
    ('{"clientSecret":"fake"}', "credential assignment"),
    ("API_KEY=foo", "credential assignment"),
    ("token = 'x'", "credential assignment"),
    ("token: `Canary731`", "credential assignment"),
    ("password=Canary731.", "credential assignment"),
    ("password=<placeholder>.Canary731", "credential assignment"),
    ("password=`<placeholder>.`", "credential assignment"),
    ("https://api.test/path?token=<placeholder>&password=LanternProbe731", "credential assignment"),
    ("password=hunter2", "credential assignment"),
    ("secret: example!", "credential assignment"),
])
def test_first_finding_has_only_safe_metadata(token, category):
    finding = sensitive.check(session=None, version="clean", document=f"\n{token}\nsecret=second")
    assert finding == sensitive.Finding("document", 2, category)
    for result in (repr(finding), finding.refusal, finding.warning):
        assert token not in result and "second" not in result


@pytest.mark.parametrize("prefix", ["", "export "])
def test_hash_adjacent_to_equals_is_part_of_the_shell_value(prefix):
    assert sensitive.check(document=prefix + "DB_PASSWORD=#Probe731") == sensitive.Finding(
        "document", 1, "credential assignment"
    )
    assert sensitive.check(document=prefix + "DB_PASSWORD= # comment") is None


def test_messages_and_input_order():
    finding = sensitive.check(query="token=<placeholder> password=canary123", repo="secret=later")
    assert finding == sensitive.Finding("query", 1, "credential assignment")
    for result in (finding.refusal, finding.warning):
        assert "query" in result and "line 1" in result
        assert "canary123" not in result and "later" not in result
    assert "<placeholder>" in finding.refusal
    assert "logging skipped" in finding.warning


@pytest.mark.parametrize("text", [
    "00000000-1111-2222-3333-444444444444", "1a9b" * 10, "ac2f" * 16,
    "2026-12-27-search@abcdef123456", "-----BEGIN PUBLIC KEY-----",
    "-----END RSA PRIVATE KEY-----", "ghp_" + "a" * 8, "AKIA" + "Z" * 10,
    "xoxb-12345", "github_pat_" + "Z" * 20,
    "Rotate the password and refresh the API token.",
    "Use password=<placeholder>.", "token: `<placeholder>`.", "`password=<placeholder>`.",
    "Use a Bearer token.", "Bearer credentials in headers", "token=${{ secrets.TOKEN }}",
    "Bearer authentication", "Bearer tokens", "token_count=128", "notasecret=hello",
    "token == 'old'", "password: ", 'TOKEN=""', "API_KEY=  # set later", "secret: null",
    "https://api.test/?token=<placeholder>&q=foo",
    "password=$DB_PASSWORD", "token=${TOKEN}", "api-key: {{ secrets.KEY }}",
    '{"secret": "<placeholder>"}', "API_TOKEN='[REDACTED]'", "SECRET=redacted",
    "token=xxxxxxxx", "token=••••••", "secret='***'", "Bearer ${TOKEN}",
    "Authorization: Bearer <TOKEN>", "Bearer [REDACTED]", "Bearer ********",
    "https://user@example.com", "https://user:@host", "redis://user:${PASSWORD}@host",
    "https://user:*****@example.com", "https://user:<password>@host",
])
def test_safe_inputs(text):
    assert sensitive.check(document=text) is None


def test_long_near_misses_do_not_hide_late_findings():
    near_miss = "a" * 100_000 + "://user:" + "b" * 100_000 + " API_KEY" + " " * 100_000
    assert sensitive.check(query=near_miss) is None
    assert sensitive.check(query=near_miss + "\nsecret=sample") == sensitive.Finding(
        "query", 2, "credential assignment"
    )


@pytest.mark.parametrize("opening", ["<", "{{"])
def test_nested_delimiters_are_not_a_template(opening):
    value = opening * 20_000 + "literal" + (">" if opening == "<" else "}}")
    assert sensitive.check(query="token=" + value) == sensitive.Finding(
        "query", 1, "credential assignment"
    )


def test_engine_exception_returns_one_generic_finding(monkeypatch):
    def fail(line, following):
        raise RuntimeError(line)

    monkeypatch.setattr(sensitive, "_detect", fail)
    finding = sensitive.check(query="canary123")
    assert finding is sensitive.check(document="other")
    assert finding.line is None and finding.field is None
    for result in (repr(finding), finding.refusal, finding.warning):
        assert "unavailable" in result and "canary123" not in result

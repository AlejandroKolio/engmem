import json

import pytest

from engmem import confined, sensitive
from engmem.cli import main
from engmem.scoring import Scope
from engmem.telemetry import QUERY_RECORD_MAX
from support import rpc
from support.docs import write_file
from test_repo_scope import _doc
from test_semantic import encoded, indexes, vector
from test_strict_repo import ALPHA, BETA, note

MARKER = "LanternProbe731"
PRIVATE = f"password={MARKER}"
DOC = "2701-found"
OTHER = "2702-unrelated"


@pytest.fixture
def records(store):
    path = note(store, DOC)
    note(store, OTHER, BETA)
    return path


@pytest.fixture
def no_logging(monkeypatch, store):
    def unexpected(*args, **kwargs):
        pytest.fail("attempted to append a journal row")

    monkeypatch.setattr(confined, "append_line", unexpected)
    yield
    assert not (store / "telemetry.jsonl").exists()
    assert not (store / "cost.jsonl").exists()


def cli(store, capsys, *args, error=False):
    code = main([*args, "--store", str(store)])
    out, err = capsys.readouterr()
    assert code == (2 if error else 0)
    assert MARKER not in out + err
    return out


def warning(text):
    assert "warning: sensitive input" in text and "logging skipped" in text
    assert MARKER not in text


@pytest.mark.parametrize("options", [[], ["--exact"], ["--role", "decisions"]])
def test_query_checked_before_truncation_and_versions_retained(
    store, records, capsys, options, no_logging
):
    query = "Settings" + " " * QUERY_RECORD_MAX + PRIVATE
    text = cli(store, capsys, "search", query, "--strict-repo", "--repo", ALPHA, *options)
    warning(text)
    assert OTHER not in text and f"scope: strict repo {ALPHA}" in text
    if "--exact" in options:
        assert DOC not in text and "none found" in text
        assert not (store / "versions").exists()
        return
    assert DOC in text
    retained, = (store / "versions" / DOC).glob("*.md")
    assert retained.read_bytes() == records.read_bytes()


@pytest.mark.parametrize("options", [[], ["--strict-repo"]])
def test_private_scope_miss_stays_scoped(store, records, capsys, options, no_logging):
    text = cli(store, capsys, "search", "Settings", "--repo", PRIVATE, *options)
    warning(text)
    assert "0 linked document(s)" in text and DOC not in text and OTHER not in text
    assert ("scope: strict repo" if options else "scope: repo") in text


@pytest.mark.parametrize("read_only", [False, True])
@pytest.mark.parametrize("tool, arguments", [
    ("search", {"query": f"Settings {PRIVATE}"}),
    ("search_by_role", {"query": "Settings", "role": "decisions", "exact": True,
                        "session_id": PRIVATE}),
    ("search", {"query": "Settings", "repos": [PRIVATE]}),
    ("search", {"query": f"Settings {PRIVATE}", "repos": [PRIVATE]}),
])
def test_private_mcp_search_then_clean_call_in_one_server(
    store, records, capsys, tool, arguments, read_only
):
    private = rpc.tools_call_msg(1, name=f"engmem_{tool}", arguments={
        "repo": ALPHA, "strict_repo": True, **arguments,
    })
    clean_query = "Settings   résumé"
    clean = rpc.tools_call_msg(2, arguments={"query": clean_query, "session_id": "draft"})
    code, replies, raw = rpc.run(store, private, clean, read_only=read_only)
    out, err = capsys.readouterr()
    assert code == 0 and MARKER not in raw + out + err
    result, recovery = (reply["result"] for reply in replies)
    assert not result.get("isError") and not recovery.get("isError")
    text = rpc.text(result)
    warning(text)
    assert "scope: strict repo" in text and DOC in text and OTHER not in text
    assert ("cite as" in text) == (not read_only)
    assert "logging skipped" not in rpc.text(recovery)
    row, = rpc.telemetry_lines(store)
    assert row["query"] == clean_query and row["session_id"] == "draft"
    cost = store / "cost.jsonl"
    if read_only:
        assert not cost.exists() and not (store / "versions").exists()
    else:
        delivery = json.loads(cost.read_bytes())
        assert delivery["bytes"] == len(rpc.text(recovery).encode())
        assert delivery["session_id"] == "draft"


@pytest.mark.parametrize("reference", [DOC, PRIVATE, f"{DOC}@{PRIVATE}"])
@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_private_read_or_unresolvable_reference(
    store, records, capsys, channel, reference, no_logging
):
    missing = reference != DOC
    if channel == "cli":
        session = [] if missing else ["--session", PRIVATE]
        text = cli(store, capsys, "read", reference, *session, error=missing)
    else:
        args = {"id": reference, "session_id": None if missing else PRIVATE}
        result, error = rpc.call(store, name="engmem_read", arguments=args)
        assert error == missing
        text = rpc.text(result)
        out, err = capsys.readouterr()
        assert MARKER not in out + err
    warning(text)
    if not missing:
        assert "Settings." in text and f"{DOC}@" in text


@pytest.mark.parametrize("query, repo", [(PRIVATE, ALPHA), ("Settings", PRIVATE)])
def test_semantic_preserves_query_and_scope(store, records, capsys, monkeypatch, query, repo, no_logging):
    class Encoder:
        def __init__(self, directory):
            pass

        def query(self, text):
            assert text == query
            return vector(1.0)

        def passages(self, text):
            yield vector(0.7)

    monkeypatch.setattr("engmem.semantic.Encoder", Encoder)
    text = cli(store, capsys, "search", query, "--semantic", "model", "--strict-repo", "--repo", repo)
    warning(text)
    assert "scope: strict repo" in text and OTHER not in text
    if repo == ALPHA:
        assert f"{DOC}  0.7000" in text
        index, = indexes()
        assert MARKER.encode() not in index.read_bytes()
    else:
        assert "none found" in text and DOC not in text


def test_unavailable_check_keeps_local_scope_and_read(store, records, capsys, monkeypatch, no_logging):
    def unavailable(line):
        raise RuntimeError(MARKER)

    monkeypatch.setattr(sensitive, "_detect", unavailable)
    text = cli(store, capsys, "search", "Settings", "--repo", ALPHA, "--strict-repo")
    assert DOC in text and OTHER not in text and "scope: strict repo" in text
    for result in (text, cli(store, capsys, "read", DOC)):
        warning(result)
        assert "check unavailable" in result and DOC in result


@pytest.mark.parametrize("channel", ["cli", "mcp", "semantic"])
def test_case_variant_checked_before_scope_deduplication(
    store, records, capsys, channel, encoded, no_logging
):
    token = "ghp_" + "Z" * 36
    first = token.upper()
    names = (first, token, ALPHA)
    scope = Scope(repos=names)
    original = Scope(repos=(first, ALPHA))
    assert scope == original and hash(scope) == hash(original) and repr(scope) == repr(original)
    if channel == "mcp":
        result, error = rpc.call(store, name="engmem_search", arguments={
            "query": "Settings", "repo": first, "repos": [token, ALPHA], "strict_repo": True,
        })
        assert not error
        text = rpc.text(result)
    else:
        query = ["скрытый запрос", "--semantic", "model"] if channel == "semantic" else ["Settings"]
        text = cli(store, capsys, "search", *query, "--strict-repo",
                   "--repo", first, "--repo", token, "--repo", ALPHA)
    warning(text)
    assert "scope: strict repos" in text and DOC in text and OTHER not in text
    assert token not in text and first not in text


@pytest.mark.parametrize("role", [None, "decisions"])
@pytest.mark.parametrize("unavailable", [False, True])
def test_private_match_diagnostics_never_echo_query_tokens(
    store, capsys, monkeypatch, no_logging, role, unavailable
):
    doc = _doc(DOC, "## Decision Log\n\nLantern.\n", title="Lantern", repos=None)
    write_file(store / "sessions", f"{DOC}.md", doc)
    marker = "LanternProbe"
    query = f"password={marker}"
    if unavailable:
        def fail(line):
            raise RuntimeError(marker)

        monkeypatch.setattr(sensitive, "_detect", fail)
    options = ["--role", role] if role else []
    text = cli(store, capsys, "search", query, *options)
    name = "engmem_search_by_role" if role else "engmem_search"
    args = {"query": query, "role": role} if role else {"query": query}
    result, error = rpc.call(store, name=name, arguments=args)
    assert not error
    for response in (text, rpc.text(result)):
        warning(response)
        assert DOC in response and "[weak candidate]" in response
        assert marker.casefold() not in response.casefold()
        assert "matched:" not in response
        assert ("check unavailable" in response) == unavailable


def test_private_search_omits_matched_field_tokens_even_for_reliable_hits(
    records, store, capsys, no_logging
):
    text = cli(store, capsys, "search", "Settings", "--exact", "--session", PRIVATE)
    warning(text)
    assert DOC in text and "[weak candidate]" not in text
    assert "matched:" not in text

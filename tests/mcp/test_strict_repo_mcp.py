import pytest

from support import rpc
from test_strict_repo import ALPHA, BETA, note

TOOLS = ["engmem_search", "engmem_search_by_role"]


def call(n, name, **options):
    args = {"query": "Settings", **options}
    if name == TOOLS[1]:
        args["role"] = "decisions"
    return rpc.tools_call_msg(n, name=name, arguments=args)


@pytest.mark.parametrize("ro", [False, True])
def test_strict_schema(tmp_path, ro):
    listing = {"id": 1, "jsonrpc": "2.0", "method": "tools/list"}
    _, frames, _ = rpc.run(tmp_path, listing, read_only=ro)
    schemas = {t["name"]: t["inputSchema"] for t in frames[0]["result"]["tools"]}
    for name in TOOLS:
        prop = schemas[name]["properties"]["strict_repo"]
        assert prop["type"] == "boolean" and prop["default"] is False
        assert "strict_repo" not in schemas[name]["required"]


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("ro", [False, True])
def test_refuse_before_loading(tmp_path, name, ro):
    invalid = [
        {}, {"unscoped": True}, {"all_repos": True}, {"repos": []}, {"repo": " "},
        {"repos": [ALPHA, " "]}, {"repos": [1]}, {"repo": None, "repos": None},
        {"repo": ALPHA, "all_repos": True}, {"repos": [BETA], "unscoped": True},
    ]
    bad = [dict(strict_repo=True, **opts) for opts in invalid]
    bad += [dict(repo=ALPHA, strict_repo=v) for v in (None, 0, 1, "true", [], {})]
    requests = [call(i, name, **args) for i, args in enumerate(bad, 1)]
    _, frames, _ = rpc.run(tmp_path, *requests, read_only=ro)
    assert len(frames) == len(bad)
    assert all(f["error"]["code"] == -32602 for f in frames)
    assert all("whole store" not in f["error"]["message"] for f in frames)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("ro", [False, True])
def test_per_call_scope(tmp_path, name, ro, capsys):
    note(tmp_path, "2701-shared", f"{ALPHA}, {BETA}")
    note(tmp_path, "2702-new", BETA, word="BetaOnly", entities="[]")
    args = [
        {"repo": ALPHA, "strict_repo": True}, {"repo": ALPHA},
        {"repo": ALPHA, "strict_repo": False},
        {"repo": ALPHA, "repos": [ALPHA.upper(), BETA], "strict_repo": True},
        {"repos": [ALPHA], "strict_repo": True, "repo": None, "unscoped": None, "all_repos": None},
    ]
    messages = [call(i, name, **opts) for i, opts in enumerate(args, 1)]
    _, frames, _ = rpc.run(tmp_path, *messages, read_only=ro)
    texts = [rpc.text(frame["result"]) for frame in frames]
    assert texts[0] == texts[4] and BETA not in texts[0]
    assert "scope: strict repo svc-alpha " in texts[0] and "2701-shared" in texts[0]
    assert texts[1] == texts[2] and BETA in texts[1]
    assert "scope: strict repos svc-alpha, svc-beta " in texts[3]
    assert capsys.readouterr().err.count("2702-new.md") == 3
    assert len(rpc.telemetry_lines(tmp_path)) == 5
    assert (tmp_path / "versions").exists() == (not ro)


@pytest.mark.parametrize("opts", [{"repo": " "}, {"repos": []}, {"repos": [" "]}])
def test_whole_store_hint_only_for_ordinary_search(tmp_path, opts):
    strict = call(1, TOOLS[0], strict_repo=True, **opts)
    ordinary = call(2, TOOLS[0], **opts)
    _, frames, _ = rpc.run(tmp_path, strict, ordinary)
    messages = [frame["error"]["message"] for frame in frames]
    assert "whole store" not in messages[0]
    assert messages[1] == messages[0] + " — omit it to search the whole store"


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("ro", [False, True])
def test_stray_warning_filtered_before_stderr_and_result(tmp_path, name, ro, monkeypatch, capsys):
    note(tmp_path, "2701-local")
    issue = f"{tmp_path}/{BETA}: cannot list directory"
    monkeypatch.setattr("engmem.mcp_server.stray_documents", lambda store: ([], [issue]))
    strict = call(1, name, repo=ALPHA, strict_repo=True)
    _, frames, raw = rpc.run(tmp_path, strict, read_only=ro)
    stderr = capsys.readouterr().err
    assert BETA not in raw + stderr
    assert "incomplete stray file scan" in stderr
    assert "incomplete stray file scan" in rpc.result_text(frames)
    _, frames, _ = rpc.run(tmp_path, call(2, name, repo=ALPHA), read_only=ro)
    assert issue in rpc.result_text(frames)
    assert issue in capsys.readouterr().err


@pytest.mark.parametrize("name", TOOLS)
@pytest.mark.parametrize("ro", [False, True])
def test_stray_oserror_redacted_only_in_strict_search(tmp_path, name, ro, monkeypatch, capsys):
    note(tmp_path, "2701-local")

    def fail_scan(store):
        raise OSError(f"cannot scan {store}/{BETA}")

    monkeypatch.setattr("engmem.mcp_server.stray_documents", fail_scan)
    strict = call(1, name, repo=ALPHA, strict_repo=True)
    ordinary = call(2, name, repo=ALPHA)
    _, frames, _ = rpc.run(tmp_path, strict, ordinary, read_only=ro)
    assert all(frame["result"]["isError"] for frame in frames)
    assert rpc.result_text(frames) == "error: could not scan for stray markdown files"
    assert BETA not in capsys.readouterr().err
    assert rpc.text(frames[1]["result"]) == (
        f"error: could not scan {tmp_path} for stray markdown files: cannot scan {tmp_path}/{BETA}"
    )

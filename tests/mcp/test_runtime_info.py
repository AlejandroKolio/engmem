import io
import json
import re
import shutil
from contextlib import closing
from pathlib import Path

import pytest

from engmem import __version__, cli, doctor, mcp_server
from support import rpc

TOOL = "engmem_runtime_info"
NONCE = "codex_L3-9c812e"


def request(nonce=NONCE):
    return rpc.tools_call_msg(1, name=TOOL, arguments={"nonce": nonce})


def runtime_info(store):
    _, replies, _ = rpc.run(store, request())
    assert "result" in replies[0], replies
    return json.loads(rpc.result_text(replies))


def test_live_identity_matches_capture_and_does_not_touch_the_store(tmp_path, capsys, monkeypatch):
    store = tmp_path / "private directory"
    assert cli.main(["capture", "show", "--store", str(store)]) == 0
    key = capsys.readouterr().out.split("store-key: ")[1].splitlines()[0]
    monkeypatch.setattr(mcp_server, "load_store", lambda *_: pytest.fail("read documents"))
    result = runtime_info(store)
    assert result == {
        "nonce": NONCE,
        "version": __version__,
        "build": doctor._build_id(),
        "store_key": key,
    }
    assert re.fullmatch("[0-9a-f]{16}", result["build"])
    assert not store.exists()


def test_server_captures_build_before_the_first_frame_and_keeps_it_between_requests(tmp_path, monkeypatch):
    from engmem import identity

    monkeypatch.setattr(identity, "build_id", lambda: "a" * 16)
    out = io.StringIO()

    def frames():
        monkeypatch.setattr(identity, "build_id", lambda: "c" * 16)
        yield json.dumps(request("one"))
        yield json.dumps(request("two"))

    assert mcp_server.serve(tmp_path, stdin=frames(), stdout=out) == 0
    replies = [json.loads(rpc.text(json.loads(line)["result"])) for line in out.getvalue().splitlines()]
    assert [(r["nonce"], r["build"]) for r in replies] == [("one", "a" * 16), ("two", "a" * 16)]
    assert runtime_info(tmp_path)["build"] == "c" * 16


@pytest.mark.parametrize("arguments", [
    None, {}, [], {"nonce": None}, {"nonce": 1}, {"nonce": ""}, {"nonce": "x\n"},
    {"nonce": "a" * 65}, {"nonce": "-flag"}, {"nonce": "secret/path"}, {"nonce": NONCE, "store": "other"},
])
def test_bad_request_is_rejected_without_echoing_arguments(tmp_path, arguments):
    msg = rpc.tools_call_msg(1, name=TOOL, arguments=arguments)
    _, replies, raw = rpc.run(tmp_path, msg)
    assert replies[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert "nonce" in replies[0]["error"]["message"]
    assert "secret/path" not in raw


def test_read_only_bridge_never_discloses_identity(tmp_path):
    _, replies, raw = rpc.run(tmp_path, request(), read_only=True)
    assert replies[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert "--read-only" in raw
    assert "store_key" not in raw


def verify(store, text, capsys, monkeypatch, nonce=NONCE):
    monkeypatch.setattr("sys.stdin", io.StringIO(text))
    code = cli.main(["doctor", "--check-runtime", nonce, "--store", str(store)])
    return code, capsys.readouterr().out


def test_doctor_rejects_another_request_to_the_same_server(tmp_path, capsys, monkeypatch):
    store = tmp_path / "test store"
    with closing(rpc.McpClient(store)) as client:
        text = rpc.text(client.tool_call(TOOL, {"nonce": NONCE}))
        other = rpc.text(client.tool_call(TOOL, {"nonce": "another-request"}))
    code, output = verify(store, other, capsys, monkeypatch)
    assert code == 1 and "nonce" in output
    code, output = verify(store, text, capsys, monkeypatch)
    assert code == 0 and "ok: mcp runtime" in output
    assert doctor._build_id() in output and __version__ in output
    assert not store.exists()


def test_different_store_is_detected_without_disclosing_paths(tmp_path, capsys, monkeypatch):
    a, b = tmp_path / "first-private-store", tmp_path / "second-private-store"
    text = json.dumps(runtime_info(a))
    code, output = verify(b, text, capsys, monkeypatch)
    assert code == 1 and "store" in output
    assert str(tmp_path) not in output and not a.exists() and not b.exists()


@pytest.mark.parametrize(("field", "value"), [
    ("build", "0000000000000000"), ("version", "0.0.1"), ("nonce", "stale"),
    ("store_key", None), ("build", None),
])
def test_mismatch_and_unavailable_identity_never_pass(tmp_path, capsys, monkeypatch, field, value):
    info = runtime_info(tmp_path)
    info[field] = value
    code, output = verify(tmp_path, json.dumps(info), capsys, monkeypatch)
    assert code == 1 and field in output and "ok:" not in output


def test_missing_build_on_both_sides_is_unverified(tmp_path, capsys, monkeypatch):
    from engmem import identity

    monkeypatch.setattr(identity, "build_id", lambda: None)
    monkeypatch.setattr(doctor, "_build_id", lambda: None)
    info = runtime_info(tmp_path)
    assert info["build"] is None
    code, output = verify(tmp_path, json.dumps(info), capsys, monkeypatch)
    assert code == 1 and "unverified" in output


@pytest.mark.parametrize("text", ["", "unknown tool", "{}", "[]", "null", "x" * 4097, "[" * 1500])
def test_invalid_or_legacy_response_never_verifies(tmp_path, capsys, monkeypatch, text):
    code, output = verify(tmp_path, text, capsys, monkeypatch)
    assert code != 0 and "unverified" in output


def test_invalid_nonce_is_rejected_even_if_echoed(tmp_path, capsys, monkeypatch):
    info = dict(runtime_info(tmp_path), nonce="bad/path")
    code, output = verify(tmp_path, json.dumps(info), capsys, monkeypatch, nonce=info["nonce"])
    assert code != 0 and "nonce" in output


def test_duplicate_fields_cannot_override_a_mismatch(tmp_path, capsys, monkeypatch):
    text = json.dumps(runtime_info(tmp_path))
    code, output = verify(tmp_path, '{"nonce":"stale",' + text[1:], capsys, monkeypatch)
    assert code == 2 and "unverified" in output


@pytest.mark.parametrize("option", [["--agent", "codex"], ["--integrity"], ["--local"]])
def test_verification_does_not_run_other_checks(tmp_path, capsys, option):
    assert cli.main(["doctor", "--check-runtime", NONCE, "--store", str(tmp_path), *option]) == 2
    assert "cannot be combined" in capsys.readouterr().out


def test_two_live_servers_with_same_version_and_store_across_an_upgrade(tmp_path, capsys, monkeypatch):
    store = tmp_path / "store"
    package = tmp_path / "engmem"
    shutil.copytree(Path(mcp_server.__file__).parent, package, ignore=shutil.ignore_patterns("__pycache__"))
    monkeypatch.setenv("PYTHONPATH", str(tmp_path))
    with closing(rpc.McpClient(store)) as original:
        original.call("initialize", {"protocolVersion": rpc.PROTOCOL_VERSION})
        source = package / "mcp_server.py"
        source.write_bytes(source.read_bytes() + b"\n")
        with closing(rpc.McpClient(store)) as upgraded:
            new = rpc.text(upgraded.tool_call(TOOL, {"nonce": "new"}))
            old = rpc.text(original.tool_call(TOOL, {"nonce": "old"}))
    assert json.loads(new)["version"] == json.loads(old)["version"] == __version__
    assert json.loads(new)["build"] == doctor._build_id(package)
    assert verify(store, old, capsys, monkeypatch, "old")[0] == 0
    code, output = verify(store, new, capsys, monkeypatch, "new")
    assert code == 1 and "build mismatch" in output
    assert not store.exists()


@pytest.mark.parametrize(("field", "value"), [
    ("nonce", []), ("version", 1.0), ("build", {"bad": "x"}), ("store_key", 17),
    ("version", None), ("nonce", None), ("build", "broken"), ("store_key", "short"),
])
def test_malformed_identity_is_invalid_input(tmp_path, capsys, monkeypatch, field, value):
    info = runtime_info(tmp_path)
    info[field] = value
    code, output = verify(tmp_path, json.dumps(info), capsys, monkeypatch)
    assert code == 2 and "unverified" in output


def test_closed_stdin_leaves_the_runtime_unverified(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr("sys.stdin", None)
    assert cli.main(["doctor", "--check-runtime", NONCE, "--store", str(tmp_path)]) == 2
    assert "unverified" in capsys.readouterr().out

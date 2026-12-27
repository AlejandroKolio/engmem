import json

import pytest

from engmem.cli import main
from support import rpc
from test_strict_repo import ALPHA, BETA, note


pytestmark = pytest.mark.parametrize("channel", ["cli", "mcp", "read-only"])


def run(root, capsys, channel, *, exact=False, role=None):
    if channel == "cli":
        args = ["search", "Settings", "--store", str(root), "--repo", ALPHA, "--strict-repo"]
        if exact:
            args.append("--exact")
        if role:
            args.extend(["--role", role])
        assert main(args) == 0
        text, err = capsys.readouterr()
        raw = text + err
    else:
        arguments = dict(query="Settings", repo=ALPHA, strict_repo=True, exact=exact)
        if role:
            arguments["role"] = role
        name = "engmem_search_by_role" if role else "engmem_search"
        request = rpc.tools_call_msg(1, name=name, arguments=arguments)
        code, frames, raw = rpc.run(root, request, read_only=channel == "read-only")
        assert code == 0 and not frames[0]["result"].get("isError")
        text = rpc.result_text(frames)
        out, err = capsys.readouterr()
        raw += out + err

    row, = rpc.telemetry_lines(root)
    assert row["scope"]["strict_repo"] is True
    assert row["scope"]["repos"] == [ALPHA]
    assert row.get("exact", False) is exact
    assert (root / "cost.jsonl").exists() == (channel != "read-only")
    return text, row, raw + json.dumps(row)


@pytest.mark.parametrize("heading", ["Decision Log", "Cold-start primer"])
@pytest.mark.parametrize("exact", [False, True])
def test_hidden_target(tmp_path, capsys, channel, heading, exact):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, heading=heading, word="BetaOnly", entities="[Settings]")
    text, row, recorded = run(tmp_path, capsys, channel, exact=exact)
    assert "2701-old: superseded (successor unavailable)" in text
    assert row["surfaced"] == ["2701-old"]
    for token in ("2702-new", BETA, "BetaOnly"):
        assert token not in recorded
    assert not (tmp_path / "versions" / "2702-new").exists()


@pytest.mark.parametrize(("end", "marker"), [
    ("2701-old", "the chain loops back to 2701-old"),
    ("2702-new", "successor unavailable"),
    ("2709-missing", "successor unavailable"),
])
def test_chain(tmp_path, capsys, channel, end, marker):
    note(tmp_path, "2701-old", status="superseded", successor="2704-mid")
    note(tmp_path, "2704-mid", status="superseded", successor=end, word="Other")
    note(tmp_path, "2702-new", BETA, status="superseded", successor="2703-return", word="Other")
    note(tmp_path, "2703-return", word="Other")
    versions = tmp_path / "versions" / "2702-new"
    versions.mkdir(parents=True)
    prior = versions / "existing.md"
    prior.write_bytes(b"older search")
    text, _, recorded = run(tmp_path, capsys, channel)
    assert "2701-old: superseded by 2704-mid" in text and marker in text
    for target in ("2703-return", "2702-new", "2709-missing", BETA):
        assert target not in recorded
    assert list(versions.iterdir()) == [prior] and prior.read_bytes() == b"older search"
    assert not (tmp_path / "versions" / "2703-return").exists()


def test_shared_decision(tmp_path, capsys, channel):
    shared = note(tmp_path, "2707-shared", f"{ALPHA}, {BETA}")
    text, row, recorded = run(tmp_path, capsys, channel, role="decisions")
    assert text.count("### 2707-shared") == 1
    assert "[role: decisions]" in text and "§1-decision-log" in text
    assert f"repos: {ALPHA}\n" in text and f"snapshot: {ALPHA}" in text
    assert BETA not in recorded
    assert row["role"] == "decisions" and row["surfaced"] == ["2707-shared"]
    if channel == "read-only":
        assert "cite as" not in text and "2707-shared@" not in text
        assert not (tmp_path / "versions").exists()
        return
    retained, = (tmp_path / "versions" / "2707-shared").glob("*.md")
    assert retained.read_bytes() == shared.read_bytes()
    assert "cite as" in text and f"2707-shared@{retained.stem}" in text

import os

import pytest

from support.docs import write_file

from engmem import cache
from engmem.cli import main


def record(store, name, body, status="active", repo="north"):
    return write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\ntitle: Secret title {name}\nstatus: {status}\n"
        f"repos: [{repo}]\n---\n\n{body}\n",
    )


def search(store, *options):
    return main(["search", "скрытый запрос", "--semantic", str(store / "model"),
                 "--store", str(store), *options])


def test_missing_model_never_falls_back_to_lexical(store, capsys):
    record(store, "signal-one", "скрытый запрос")
    assert search(store) == 2
    assert "semantic" in capsys.readouterr().err.lower()
    assert not (store / "telemetry.jsonl").exists()


def vector(score):
    return (score, (1 - score ** 2) ** 0.5) + (0.0,) * 382


@pytest.fixture
def encoded(monkeypatch):
    calls = []

    class Encoder:
        def __init__(self, model_dir):
            pass

        def query(self, text):
            assert text == "скрытый запрос"
            return vector(1.0)

        def passages(self, text):
            calls.append(text)
            yield vector(0.1)
            for word, score in (("beacon", 0.9), ("lamp", 0.7), ("candle", 0.5)):
                if word in text:
                    yield vector(score)

    monkeypatch.setattr("engmem.semantic.Encoder", Encoder)
    return calls


def indexes():
    return list((cache.cache_root() / "semantic").glob("*.vectors"))


def test_best_passage_top_three_and_scope_before_encoding(store, encoded, capsys):
    for name, body in [("one", "cloud"), ("two", "lamp"), ("three", "candle"), ("four", "beacon")]:
        record(store, f"signal-{name}", body)
    record(store, "signal-five", "hidden beacon", repo="south")
    record(store, "signal-six", "hidden beacon", status="draft")
    record(store, "signal-seven", "hidden beacon", status="superseded")
    assert search(store, "--repo", "NORTH") == 0
    out = capsys.readouterr().out
    assert out.index("signal-four") < out.index("signal-two") < out.index("signal-three")
    assert all(f"signal-{name}" not in out for name in ("one", "five", "six", "seven"))
    assert len(encoded) == 4
    assert all("Secret title" in text and "hidden" not in text for text in encoded)
    assert "Secret title" not in out
    assert {item.name for item in store.iterdir()} == {"sessions"}
    index, = indexes()
    payload = index.read_bytes()
    for word in ("Secret title", "beacon", "скрытый запрос", "signal-four"):
        assert word.encode() not in payload
    if os.name == "posix":
        assert index.stat().st_mode & 0o077 == 0


def test_reuse_rebuild_and_invalidation(store, encoded, capsys):
    path = record(store, "signal-one", "lamp")
    record(store, "signal-two", "candle")
    assert search(store) == 0
    cold = capsys.readouterr().out
    assert cold.index("signal-one") < cold.index("signal-two")
    encoded.clear()
    assert search(store) == 0
    assert capsys.readouterr().out == cold
    assert not encoded
    index, = indexes()
    index.write_bytes(b"{broken")
    assert search(store) == 0
    assert capsys.readouterr().out == cold
    assert len(encoded) == 2
    encoded.clear()
    record(store, "signal-two", "beacon")
    assert search(store) == 0
    out = capsys.readouterr().out
    assert out.index("signal-two") < out.index("signal-one")
    assert len(encoded) == 1 and "beacon" in encoded[0]
    path.unlink()
    record(store, "signal-two", "beacon", status="draft")
    assert search(store) == 0
    assert "signal-" not in capsys.readouterr().out


def test_unconfirmed_status_is_never_a_candidate(store, encoded, capsys):
    record(store, "signal-one", "lamp", status="legacy")
    assert search(store) == 0
    assert not encoded and "none found" in capsys.readouterr().out


def test_store_isolation_and_normalized_status(store, encoded):
    other = store.parent / "other"
    (other / "sessions").mkdir(parents=True)
    for root in (store, other):
        record(root, "signal-one", "lamp", status="ACTIVE")
        assert search(root) == 0
    assert len(encoded) == len(indexes()) == 2


@pytest.mark.parametrize("option", [("--role", "decisions"), ("--session", "draft-one"), ("--exact",)])
def test_incompatible_options(store, encoded, option):
    record(store, "signal-one", "beacon")
    assert search(store, *option) == 2
    assert not encoded and not indexes()


@pytest.mark.parametrize("bad", ["---\nid: [\n---\n", "---\nid: invalid id\n---\n"])
def test_partial_load_never_indexes(store, encoded, bad):
    record(store, "signal-one", "beacon")
    write_file(store / "sessions", "broken.md", bad)
    assert search(store) == 2
    assert not encoded and not indexes()


def test_empty_text_indexes_the_actual_fallback(store, encoded):
    for name in ("signal-one", "signal-two"):
        write_file(store / "sessions", f"{name}.md", f'---\nid: {name}\ntitle: "   "\n---\n')
    assert search(store) == 0
    assert sorted(encoded) == ["signal-one", "signal-two"]


@pytest.mark.skipif(os.name != "posix", reason="requires symlink creation")
def test_linked_cache_root_does_not_create_directories(store, encoded, tmp_path, monkeypatch):
    linked = tmp_path / "linked"
    linked.symlink_to(store, target_is_directory=True)
    monkeypatch.setattr(cache, "cache_root", lambda: linked)
    record(store, "signal-one", "beacon")
    assert search(store) == 0
    assert not (store / "semantic").exists()


def test_unwritable_index_is_only_a_warning(store, encoded, capsys, monkeypatch, tmp_path):
    blocked = tmp_path / "blocked"
    blocked.write_bytes(b"keep")
    monkeypatch.setattr(cache, "cache_root", lambda: blocked)
    record(store, "signal-one", "lamp")
    assert search(store) == 0
    out = capsys.readouterr().out
    assert "signal-one" in out and "warning" in out
    assert blocked.read_bytes() == b"keep"


def test_strict_semantic(store, encoded, capsys):
    record(store, "signal-one", "lamp")
    record(store, "signal-hidden", "beacon", repo="south")
    assert search(store, "--repo", "north", "--strict-repo") == 0
    out, err = capsys.readouterr()
    assert "scope: strict repo north " in out and "signal-one" in out
    assert "signal-hidden" not in out + err and len(encoded) == 1
    (store / "sessions" / "unreadable.md").mkdir()
    assert search(store, "--repo", "north", "--strict-repo") == 2
    out, err = capsys.readouterr()
    assert "complete store scan" in out and "unreadable.md" not in out + err

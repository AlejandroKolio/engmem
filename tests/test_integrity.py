import os
import shlex

import pytest

from support.docs import write_file
from support.platform import requires_symlinks

from engmem import doctor
from engmem.cli import main
from engmem.staging import version_of


@pytest.fixture
def store(tmp_path):
    root = tmp_path / "Lighthouse's logs"
    (root / "sessions").mkdir(parents=True)
    return root


def _write(store, name, status="active", extra="", body="Change the beacon interval."):
    return write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\nstatus: {status}\n{extra}---\n\n{body}\n",
    )


def _check(store, capsys, expected=1):
    code = main(["doctor", "--integrity", "--store", str(store)])
    out = capsys.readouterr().out
    assert code == expected, out
    return out if not expected else out.partition("\n")[2]


def test_chain_accepts_a_completed_intent_even_after_its_successor_was_replaced(
    store, capsys, monkeypatch
):
    _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    _write(store, "plan-b", "superseded",
           "supersedes: plan-a@1234567890abcdef\nsuperseded_by: plan-c\n")
    _write(store, "plan-c")
    _write(store, "plan-d", "draft", body="")
    write_file(store / "sessions", "legacy.md", "# An unrelated legacy document.\n")

    def unexpected(*args):
        pytest.fail("integrity must never run the installer probes")

    monkeypatch.setattr(doctor, "diagnose", unexpected)
    out = _check(store, capsys, expected=0)
    assert "0 error(s)" in out and "engmem supersede" not in out


def test_recovery_is_read_only_and_names_the_version_in_the_same_store(store, capsys):
    old = _write(store, "plan-a")
    old.write_bytes(b"\xef\xbb\xbf" + old.read_bytes().replace(b"\n", b"\r\n"))
    seen = version_of(old.read_bytes())
    _write(store, "plan-b", extra=f"supersedes: plan-a@{seen}\n")
    before = {p: p.read_bytes() for p in (store / "sessions").iterdir()}
    out = _check(store, capsys)
    assert "pending" in out and "review" in out
    assert list(store.iterdir()) == [store / "sessions"]
    assert {p: p.read_bytes() for p in (store / "sessions").iterdir()} == before
    path = str(store)
    quoted = "'" + path.replace("'", "''") + "'" if os.name == "nt" else shlex.quote(path)
    assert f"engmem supersede plan-a --by plan-b --expected-version {seen} --store {quoted}" in out


@pytest.mark.parametrize("problem", ["stale", "missing", "draft", "conflict", "competing"])
def test_unsafe_recovery_never_offers_a_write_command(store, capsys, problem):
    prior = _write(store, "plan-a")
    seen = version_of(prior.read_bytes())
    intent = f"supersedes: plan-a@{seen}\n"
    _write(store, "plan-b", extra=intent)
    if problem == "missing":
        prior.unlink()
    if problem == "draft":
        _write(store, "plan-a", "draft")
    if problem == "stale":
        _write(store, "plan-a", body="Keep the old interval.")
    if problem == "conflict":
        _write(store, "plan-a", "superseded", "superseded_by: plan-c\n")
        _write(store, "plan-c")
    if problem == "competing":
        _write(store, "plan-c", extra=intent)
    out = _check(store, capsys)
    assert "plan-a" in out and "plan-b" in out and problem in out
    assert "engmem supersede" not in out


@pytest.mark.parametrize(("status", "link", "expected"), [
    ("superseded", "", "superseded_by"),
    ("superseded", "superseded_by:\n", "superseded_by"),
    ("superseded", "superseded_by: plan-absent\n", "plan-absent"),
    ("superseded", "superseded_by: plan-draft\n", "draft"),
    ("active", "superseded_by: plan-b\n", "superseded_by"),
    ("draft", "superseded_by: plan-b\n", "superseded_by"),
    ("superseded", "superseded_by: plan-b\n", "body"),
    ("superseded", "superseded_by: [plan-b]\n", "superseded_by"),
    ("superseded", "superseded_by: ../plan-b\n", "superseded_by"),
    ("active", "supersedes: plan-b@bogus\n", "supersedes"),
    ("active", "status: superseded\n", "status"),
])
def test_malformed_links_are_named(store, capsys, status, link, expected):
    _write(store, "plan-a", status, link)
    _write(store, "plan-b", body="")
    _write(store, "plan-draft", "draft")
    out = _check(store, capsys)
    assert "plan-a" in out and expected in out


def test_unreadable_duplicate_and_wrong_id_are_reported_together(store, capsys):
    _write(store, "plan-a")
    write_file(store / "sessions", "plan-b.md", "---\nid: plan-a\n---\nText.")
    write_file(store / "sessions", "plan-c.md", "---\nid: plan-z\n---\nText.")
    write_file(store / "sessions", "plan-d.md", "---\nid: [\n---\nMalformed.")
    out = _check(store, capsys)
    assert "duplicate id" in out and "plan-c.md" in out and "plan-d.md" in out


def test_cycles_are_reported_once_each_and_not_for_feeding_chains(store, capsys):
    for old, new in (("a", "b"), ("b", "c"), ("c", "b"), ("d", "d")):
        _write(store, f"plan-{old}", "superseded", f"superseded_by: plan-{new}\n")
    out = _check(store, capsys)
    cycles = [line for line in out.splitlines() if "cycle" in line]
    assert len(cycles) == 2
    assert any("plan-b" in line and "plan-c" in line and "plan-a" not in line for line in cycles)
    assert any("plan-d" in line for line in cycles)


def test_locks_are_named_and_never_stolen(store, capsys):
    names = [".plan-a.md.create-lock", ".plan-b.md.write-lock", ".plan-c.md.write-lock"]
    names.append(".publication-graph.write-lock")
    for name in names:
        (store / "sessions" / name).mkdir()
    out = _check(store, capsys)
    assert all(name in out and (store / "sessions" / name).is_dir() for name in names)
    assert "no engmem" in out and "remove" in out


@requires_symlinks
def test_integrity_does_not_read_through_links(store, capsys):
    path = write_file(store, "outside.md", "---\nid: outside-canary\n---\nText.")
    (store / "sessions" / "plan-a.md").symlink_to(path)
    out = _check(store, capsys)
    assert "plan-a" in out and "outside-canary" not in out


def test_missing_sessions_is_not_reported_as_healthy(tmp_path, capsys):
    assert "sessions" in _check(tmp_path, capsys)


def test_pending_on_ambiguous_documents_is_not_actionable(store, capsys):
    old = _write(store, "plan-a")
    _write(store, "plan-b", extra=f"supersedes: plan-a@{version_of(old.read_bytes())}\n")
    (store / "sessions" / "plan-c.md").write_bytes(old.read_bytes())
    out = _check(store, capsys)
    assert "duplicate id" in out and "engmem supersede" not in out


def test_pending_in_a_draft_does_not_suggest_retiring_the_predecessor(store, capsys):
    old = _write(store, "plan-a")
    _write(store, "plan-b", "draft", f"supersedes: plan-a@{version_of(old.read_bytes())}\n")
    out = _check(store, capsys)
    assert "draft" in out and "engmem supersede" not in out


def test_conflicting_forward_and_reverse_links_are_not_a_recovery_instruction(store, capsys):
    _write(store, "plan-a", "superseded", "superseded_by: plan-c\n")
    prior = _write(store, "plan-b")
    _write(store, "plan-c", extra=f"supersedes: plan-b@{version_of(prior.read_bytes())}\n")
    out = _check(store, capsys)
    assert "conflict" in out and "engmem supersede" not in out


def test_invalid_yaml_does_not_leak_the_documents_text(store, capsys):
    write_file(store / "sessions", "plan-a.md", "---\nid: [\n---\nprivate-canary")
    out = _check(store, capsys)
    assert "plan-a.md" in out and "private-canary" not in out


def test_long_chains_do_not_depend_on_the_interpreter_recursion_limit():
    from engmem.integrity import _cycles

    chain = {f"step-{i}": f"step-{i+1}" for i in range(5000)}
    assert list(_cycles(chain)) == []
    chain["step-5000"] = "step-4999"
    assert list(_cycles(chain)) == [["step-4999", "step-5000", "step-4999"]]


def test_unrelated_damage_does_not_hide_a_recoverable_replacement(store, capsys):
    old = _write(store, "plan-a")
    _write(store, "plan-b", extra=f"supersedes: plan-a@{version_of(old.read_bytes())}\n")
    _write(store, "beacon-a", "superseded", "superseded_by: beacon-absent\n")
    out = _check(store, capsys)
    assert "beacon-absent" in out and "engmem supersede plan-a" in out


def test_a_lock_on_either_document_must_be_resolved_first(store, capsys):
    old = _write(store, "plan-a")
    _write(store, "plan-b", extra=f"supersedes: plan-a@{version_of(old.read_bytes())}\n")
    (store / "sessions" / ".plan-b.md.write-lock").mkdir()
    out = _check(store, capsys)
    assert "pending" in out and "write-lock" in out and "engmem supersede" not in out


def test_recovery_orders_unfinished_replacements(store, capsys):
    old = _write(store, "plan-a")
    mid = _write(store, "plan-b", extra=f"supersedes: plan-a@{version_of(old.read_bytes())}\n")
    _write(store, "plan-c", extra=f"supersedes: plan-b@{version_of(mid.read_bytes())}\n")
    out = _check(store, capsys)
    assert "engmem supersede plan-a" in out and "engmem supersede plan-b" not in out
    assert "plan-b -> plan-c" in out and "finish" in out


def test_circular_intentions_cannot_be_retried(store, capsys):
    _write(store, "plan-a", extra="supersedes: plan-b@0123456789abcdef\n")
    _write(store, "plan-b", extra="supersedes: plan-a@0123456789abcdef\n")
    out = _check(store, capsys)
    assert "cycle" in out and "engmem supersede" not in out


def test_completed_edge_requires_an_explicit_valid_old_id(store, capsys):
    _write(store, "invalid", "superseded", "superseded_by: plan-b\n")
    write_file(store / "sessions", "plan-a.md",
               "---\nstatus: superseded\nsuperseded_by: plan-b\n---\nText.")
    _write(store, "plan-b")
    out = _check(store, capsys)
    assert "invalid" in out and "plan-a" in out and "id" in out


def test_recovery_does_not_depend_on_an_ambiguous_prior_edge(store, capsys):
    first = _write(store, "plan-a", "superseded", "superseded_by: plan-b\n")
    (store / "sessions" / "plan-duplicate.md").write_bytes(first.read_bytes())
    old = _write(store, "plan-b", extra="supersedes: plan-a@0123456789abcdef\n")
    _write(store, "plan-c", extra=f"supersedes: plan-b@{version_of(old.read_bytes())}\n")
    out = _check(store, capsys)
    assert "duplicate id" in out and "engmem supersede" not in out


@pytest.mark.parametrize("front", [
    "{id: plan-a, status: active}",
    "id: plan-a\nstatus: active\nsuperseded_by: &empty null\nnote: *empty",
], ids=["flow", "anchor"])
def test_pending_on_unpatchable_yaml_does_not_offer_a_failing_command(store, capsys, front):
    old = write_file(store / "sessions", "plan-a.md", f"---\n{front}\n---\nA.\n")
    _write(store, "plan-b", extra=f"supersedes: plan-a@{version_of(old.read_bytes())}\n")
    out = _check(store, capsys)
    assert "front matter" in out and "engmem supersede" not in out


def test_integrity_rejects_decision_cycle_across_documents(store, capsys):
    for old, new in (("rule-a", "rule-b"), ("rule-b", "rule-a")):
        _write(store, f"doc-{old}", extra=(
            f"decisions:\n  - id: {old}\n    status: superseded\n    superseded_by: {new}\n"
        ))
    out = _check(store, capsys)
    assert "cycle" in out and "rule-a" in out and "rule-b" in out

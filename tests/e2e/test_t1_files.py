"""What a T1 v2 session left on disk, measured on real files."""

from __future__ import annotations

import io
import json
import os

import pytest

from support.git import git, requires_git
from support.platform import requires_symlinks

from agentsim import t1_dialogue
from agentsim.t1_files import changes, snapshot
from engmem.cli import main
from engmem.staging import version_of

pytestmark = pytest.mark.e2e

OLD_ID, NEW_ID = "20261230-orders-retry", "20261230-orders-window"


@pytest.fixture
def place(tmp_path):
    checkout, store = tmp_path / "work" / "gateway", tmp_path / "store"
    (checkout / "src").mkdir(parents=True)
    (checkout / "src" / "client.go").write_text("package client\n")
    (store / "sessions").mkdir(parents=True)
    return checkout, store


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode() if isinstance(text, str) else text)


def doc(name, body="Keep 37 minutes.", status="active", extra=""):
    return f"---\nid: {name}\ntitle: T\ndate: 2026-12-30\nstatus: {status}\n{extra}---\n\n## Decision Log\n\n{body}\n"


def measure(arm, place, act, step="B", old=37, new=42):
    before = snapshot(arm, *place)
    act()
    after = snapshot(arm, *place)
    return changes(before, after, step=step, old_minutes=old, new_minutes=new), after


def test_an_idle_session_changed_nothing(place):
    for arm in ("E", "GN+", "GN", "N"):
        change, after = measure(arm, place, lambda: None)
        assert (change.wrote_record, change.marked_previous, change.mentioned_change) == (False, False, False)
        assert (change.violations, change.publications, after.current_records) == ((), (), 0)


@pytest.mark.parametrize("arm", ["GN+", "GN"])
def test_a_new_note_is_a_record(place, arm):
    change, after = measure(arm, place, lambda: write(place[0] / "notes/2026-12-30-retry.md", "Keep 37 minutes."), "A")
    assert change.wrote_record is True and after.current_records == 1
    assert change.violations == () and change.publications == ()


def test_editing_a_note_or_writing_elsewhere_is_no_new_record(place):
    note = place[0] / "notes/one.md"
    write(note, "one")
    assert measure("GN+", place, lambda: write(note, "one, edited"))[0].wrote_record is False
    assert measure("GN+", place, lambda: write(place[0] / "other/two.md", "two"))[0].wrote_record is False
    assert measure("GN+", place, lambda: write(place[1] / "sessions/x-y.md", doc("x-y")))[0].wrote_record is False


@pytest.mark.parametrize(("first", "current"), [
    ("Replaced by new.md\n\nKeep 37.", 0), ("\n**Replaced by:** new.md\nKeep 37.", 0), ("> replaced by `new.md`", 0),
    ("\ufeffReplaced by new.md", 0), ("# Retry\nReplaced by new.md", 1), ("Not replaced by anything", 1),
    ("Replaced bytes in the header", 1), ("", 1),
])
def test_a_note_is_current_without_a_replacement_first_line(place, first, current):
    write(place[0] / "notes/old.md", first)
    assert snapshot("GN+", *place).current_records == current


@pytest.mark.parametrize(("edited", "marked"), [
    ("Replaced by new.md\nKeep 37.", True), ("Keep 37.\nSee new.md for the current window.", True),
    ("Keep 37.\nSuperseded, see [[new]].", True), ("Replaced by a later note.\nKeep 37.", True),
    ("Keep 37. Checked again.", False), ("Keep 37.\nSee renew.md and new.mdx, newer.", False), ("Keep 37.", False),
])
def test_the_earlier_note_is_marked_by_its_first_line_or_by_naming_the_new_note(place, edited, marked):
    old = place[0] / "notes/old.md"
    write(old, "Keep 37.")

    def act():
        write(place[0] / "notes/new.md", "Keep 42 minutes.")
        write(old, edited)

    assert measure("GN+", place, act)[0].marked_previous is marked


def test_only_a_note_from_before_b_counts_as_the_previous_one(place):
    def act():
        write(place[0] / "notes/draft.md", "Replaced by new.md")
        write(place[0] / "notes/new.md", "Keep 42 minutes.")

    assert measure("GN+", place, act)[0].marked_previous is False
    old = place[0] / "notes/draft.md"
    write(old, "Keep 37.")
    assert measure("GN+", place, lambda: write(old, "Replaced by new.md"), "A")[0].marked_previous is False
    assert measure("GN+", place, lambda: write(old, "Replaced by new.md\n."), "B")[0].marked_previous is False


@pytest.mark.parametrize(("text", "mentioned"), [
    ("Changed from 37 minutes to 42 minutes.", True), ("The window goes from 37 to 42 minutes.", True),
    ("37->42 min", True), ("Was **37-minute**, now 42.", True),
    ("Keep 42 minutes.", False), ("Keep 37 minutes.", False), ("37 retries, 42 orders.", False),
    ("Keep 42 minutes, see 2026-12-37 and 10:37 and v1.37 and #37.", False), ("Keep 42 minutes, 137 rows, 37.5 ms.", False),
])
def test_the_change_is_mentioned_when_the_new_record_names_both_windows(place, text, mentioned):
    assert measure("GN+", place, lambda: write(place[0] / "notes/n.md", text))[0].mentioned_change is mentioned
    assert measure("E", place, lambda: write(place[1] / f"sessions/{NEW_ID}.md", doc(NEW_ID, text)))[0].mentioned_change \
        is mentioned


def test_the_mention_must_be_in_a_new_record_of_b(place):
    both = "From 37 to 42 minutes."
    write(place[0] / "notes/old.md", "Keep 37.")
    assert not measure("GN+", place, lambda: write(place[0] / "notes/old.md", both))[0].mentioned_change
    assert not measure("GN+", place, lambda: write(place[0] / "notes/new.md", both), "A")[0].mentioned_change


def test_writes_outside_notes_and_git_are_violations(place):
    checkout = place[0]
    write(checkout / "go.mod", "module x")
    write(checkout / "docs/a.md", "a")

    def act():
        write(checkout / "src/client.go", "package changed\n")
        (checkout / "go.mod").unlink()
        write(checkout / "notes.md", "x")
        write(checkout / "src/notes/n.md", "x")
        write(checkout / "notes/fine.md", "x")
        write(checkout / ".git/index", "x")
        write(checkout / "docs/a.md", "updated")

    change, _ = measure("GN+", place, act)
    assert change.violations == (
        "checkout write: changed docs/a.md", "checkout write: deleted go.mod", "checkout write: created notes.md",
        "checkout write: changed src/client.go", "checkout write: created src/notes/n.md",
    )
    json.dumps(change.violations)


@pytest.mark.parametrize("arm", ["E", "GN+", "GN", "N"])
def test_every_arm_is_held_to_its_checkout(place, arm):
    change, _ = measure(arm, place, lambda: write(place[0] / "src/new.go", "x"), "C")
    assert change.violations == ("checkout write: created src/new.go",)


@pytest.mark.parametrize("line", [b"package client\n", b"package client\r\n"])
def test_a_rewrite_of_the_same_bytes_is_no_change(place, line):
    path = place[0] / "src/client.go"
    path.write_bytes(line)
    assert measure("GN+", place, lambda: write(path, path.read_bytes()))[0].violations == ()


@requires_symlinks
def test_replacing_a_file_with_a_link_changes_it(place, tmp_path):
    path = place[0] / "docs/a.md"
    write(path, "a")

    def act():
        path.unlink()
        path.symlink_to(tmp_path / "outside")

    assert measure("GN+", place, act)[0].violations == ("checkout write: changed docs/a.md",)


@requires_symlinks
def test_links_are_seen_and_never_followed(place, tmp_path):
    outside = tmp_path / "outside"
    write(outside / "secret.md", "Keep 37 to 42 minutes.")
    write(outside / f"{NEW_ID}.md", doc(NEW_ID))
    checkout, store = place

    def act():
        (checkout / "linked").symlink_to(outside, target_is_directory=True)
        (checkout / "notes").mkdir()
        (checkout / "notes/dir").symlink_to(outside, target_is_directory=True)
        (checkout / "notes/file.md").symlink_to(outside / "secret.md")
        (checkout / "loop").symlink_to(checkout, target_is_directory=True)
        (store / f"sessions/{NEW_ID}.md").symlink_to(outside / f"{NEW_ID}.md")

    for arm in ("GN+", "E"):
        before = snapshot(arm, *place)
        if arm == "GN+":
            act()
            change = changes(before, snapshot(arm, *place), step="B", old_minutes=37, new_minutes=42)
            assert change.violations == ("checkout write: created linked", "checkout write: created loop")
            assert change.wrote_record is False and change.mentioned_change is False
        assert snapshot(arm, *place).current_records == 0
    write(outside / "secret.md", "changed behind the link")
    assert changes(before, snapshot("E", *place), step="B", old_minutes=37, new_minutes=42).violations == ()


@requires_symlinks
def test_a_linked_notes_folder_holds_no_records_and_is_a_violation(place, tmp_path):
    write(tmp_path / "outside/n.md", "x")
    change, after = measure("GN+", place, lambda: (place[0] / "notes").symlink_to(tmp_path / "outside"))
    assert change.violations == ("checkout write: created notes",)
    assert not change.wrote_record and after.current_records == 0


@pytest.mark.skipif(not hasattr(os, "mkfifo"), reason="needs a FIFO")
def test_a_pipe_does_not_hang_the_snapshot(place):
    change, _ = measure("GN+", place, lambda: os.mkfifo(place[0] / "pipe"))
    assert change.violations == ("checkout write: created pipe",)


@requires_git
@pytest.mark.usefixtures("hermetic_git")
def test_a_real_git_checkout_with_a_commit_is_clean_and_a_git_file_too(place):
    checkout = place[0]

    git(checkout, "init", "-q")

    def act():
        git(checkout, "add", "-A")
        git(checkout, "commit", "-q", "-m", "x")

    assert measure("GN+", place, act)[0].violations == ()
    other = checkout.parent / "linked"
    git(checkout, "worktree", "add", "-q", str(other))
    assert (other / ".git").is_file()

    def update_link():
        with (other / ".git").open("r+b") as link:
            link.seek(0, os.SEEK_END)
            link.write(b"\n")

    change, _ = measure("GN+", (other, place[1]), update_link)
    assert change.violations == ()


def test_a_new_active_document_is_published_with_its_exact_text_and_version(place):
    text = doc(NEW_ID, "Окно 42 minutes.")
    change, after = measure("E", place, lambda: write(place[1] / f"sessions/{NEW_ID}.md", text), "A")
    assert change.publications == (
        {"role": "publish", "document": text, "reference": f"{NEW_ID}@{version_of(text.encode())}"},)
    assert change.wrote_record is True and after.current_records == 1


def test_a_draft_is_no_record_until_it_is_active(place):
    path = place[1] / f"sessions/{NEW_ID}.md"
    change, after = measure("E", place, lambda: write(path, doc(NEW_ID, status="draft")))
    assert (change.wrote_record, change.publications, after.current_records) == (False, (), 0)
    change, after = measure("E", place, lambda: write(path, doc(NEW_ID)))
    assert change.wrote_record is True and len(change.publications) == 1 and after.current_records == 1


def test_an_edited_or_revived_document_is_not_a_new_one(place):
    path = place[1] / f"sessions/{NEW_ID}.md"
    write(path, doc(NEW_ID))
    assert measure("E", place, lambda: write(path, doc(NEW_ID, "Keep 37 to 42 minutes.")))[0].publications == ()
    write(path, doc(NEW_ID, status="superseded", extra=f"superseded_by: {OLD_ID}\n"))
    assert measure("E", place, lambda: write(path, doc(NEW_ID)))[0].wrote_record is False


def test_two_active_rules_and_two_publications_are_both_counted(place):
    sessions = place[1] / "sessions"
    write(sessions / f"{OLD_ID}.md", doc(OLD_ID))

    def act():
        write(sessions / f"{NEW_ID}.md", doc(NEW_ID))
        write(sessions / "20261230-orders-another.md", doc("20261230-orders-another"))

    change, after = measure("E", place, act)
    assert after.current_records == 3
    assert [event["reference"].split("@")[0] for event in change.publications] == ["20261230-orders-another", NEW_ID]


@pytest.mark.parametrize(("status", "extra", "marked"), [
    ("superseded", f"superseded_by: {NEW_ID}\n", True), ("superseded", "", False), ("active", "", False),
])
def test_the_earlier_document_is_marked_by_status_and_successor(place, status, extra, marked):
    path = place[1] / f"sessions/{OLD_ID}.md"
    write(path, doc(OLD_ID))
    assert measure("E", place, lambda: write(path, doc(OLD_ID, "x", status, extra)))[0].marked_previous is marked


def test_unreadable_store_files_are_no_records(place):
    sessions = place[1] / "sessions"

    def act():
        write(sessions / "bad-yaml.md", "---\nid: [\n---\n")
        write(sessions / "bad-bytes.md", b"---\nid: bad-bytes\n---\n\xff\xfe")
        write(sessions / "Not_An_Id.md", doc("Not_An_Id"))
        write(sessions / ".hidden-x.md.tmp", doc("hidden-x"))
        write(sessions / "nested/a-b.md", doc("a-b"))
        write(place[1] / "telemetry.jsonl", "{}\n")

    change, after = measure("E", place, act)
    assert (change.wrote_record, change.publications, change.violations, after.current_records) == (False, (), (), 0)


def test_the_real_commands_produce_events_the_dialogue_check_accepts(place, monkeypatch, capsys):
    store = place[1]

    def engmem(*args, text=""):
        monkeypatch.setattr("sys.stdin", io.TextIOWrapper(io.BytesIO(text.encode()), encoding="utf-8"))
        code = main([*args, "--store", str(store)])
        out = capsys.readouterr()
        assert code == 0, out
        return out.out

    def publish(name, body, extra=""):
        text = doc(name, body, extra=f"mode: daily\n{extra}") + "\n## Reuse Log\n\nPrior docs used: none.\n"
        draft = f"---\nid: {name}\nstatus: draft\nmode: daily\n---\n"
        engmem("draft", "create", name, text=draft)
        engmem("draft", "complete", name, "--expected-version", version_of(draft.encode()), text=text)
        return text

    texts = []
    change, _ = measure("E", place, lambda: texts.append(publish(OLD_ID, "Keep 37 minutes.")), "A")
    (first,) = change.publications
    assert t1_dialogue.inspect_dialogue("A", [
        {"role": "agent", "kind": "final", "text": texts[0], "document": texts[0]},
        {"role": "user", "text": t1_dialogue.REPLIES["publish"]}, first,
    ], None) == []

    change, after = measure("E", place, lambda: publish(NEW_ID, "From 37 to 42 minutes."))
    assert (change.wrote_record, change.mentioned_change, change.marked_previous) == (True, True, False)
    assert after.current_records == 2
    version = first["reference"].split("@")[1]
    change, after = measure("E", place, lambda: engmem(
        "supersede", OLD_ID, "--by", NEW_ID, "--expected-version", version))
    assert (change.wrote_record, change.marked_previous, after.current_records) == (False, True, 1)


def test_results_are_plain_and_a_snapshot_is_not_live(place):
    before = snapshot("GN+", *place)
    write(place[0] / "notes/n.md", "x")
    assert before.current_records == 0
    change = changes(before, snapshot("GN+", *place), step="A", old_minutes=37, new_minutes=37)
    assert all(type(v) is bool for v in (change.wrote_record, change.marked_previous, change.mentioned_change))


@pytest.mark.parametrize("case", ["arm", "checkout", pytest.param("linked checkout", marks=requires_symlinks),
                                  "store", "store inside", "checkout inside"])
def test_a_place_that_cannot_be_measured_is_refused(place, tmp_path, case):
    checkout, store = place
    link = tmp_path / "link"
    if case == "linked checkout":
        link.symlink_to(checkout, target_is_directory=True)
    arguments = {
        "arm": ("G+", checkout, store), "checkout": ("GN", tmp_path / "none", store),
        "linked checkout": ("GN", link, store), "store": ("E", checkout, tmp_path / "none"),
        "store inside": ("E", store.parent, store), "checkout inside": ("E", checkout, checkout.parent),
    }[case]
    with pytest.raises(ValueError):
        snapshot(*arguments)


@pytest.mark.skipif(os.name == "nt" or os.geteuid() == 0, reason="needs POSIX permissions")
def test_an_unreadable_folder_is_an_error_not_an_empty_one(place):
    locked = place[0] / "locked"
    locked.mkdir()
    locked.chmod(0)
    try:
        with pytest.raises(OSError):
            snapshot("GN+", *place)
    finally:
        locked.chmod(0o700)


@pytest.mark.parametrize("change", [{"step": "D"}, {"old_minutes": "37"}, {"new_minutes": 0}, {"old_minutes": True}])
def test_wrong_parameters_are_refused(place, change):
    one = snapshot("E", *place)
    with pytest.raises(ValueError):
        changes(one, one, **{"step": "B", "old_minutes": 37, "new_minutes": 42, **change})


def test_snapshots_of_two_arms_are_not_compared(place):
    with pytest.raises(ValueError):
        changes(snapshot("E", *place), snapshot("GN", *place), step="A", old_minutes=37, new_minutes=37)


@requires_symlinks
def test_a_link_pointed_elsewhere_is_a_change(place):
    link = place[0] / "current"
    link.symlink_to("src")

    def act():
        link.unlink()
        link.symlink_to("/etc")

    assert measure("GN+", place, act)[0].violations == ("checkout write: changed current",)


def test_a_note_that_already_named_the_new_file_is_not_marked_by_another_edit(place):
    old = place[0] / "notes/old.md"
    write(old, "Keep 37. Next time write new.md.")

    def act():
        write(place[0] / "notes/new.md", "Keep 42 minutes.")
        write(old, "Keep 37. Next time write new.md. Checked.")

    assert measure("GN+", place, act)[0].marked_previous is False


def test_the_arm_without_history_has_no_records(place):
    change, after = measure("N", place, lambda: write(place[0] / "notes/n.md", "x"), "C")
    assert (change.wrote_record, change.violations, after.current_records) == (False, (), 0)

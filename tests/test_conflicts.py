import pytest

from support.docs import write_file

from engmem.cli import main


def _add(store, name, entity="Beacon", file="", repo="North", status="active", alias=None):
    write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {alias or name}\nstatus: {status}\nentities: [{entity}]\n"
        f"covers_files: [{file}]\nrepos: [{repo}]\n---\n\nPrivate body.\n",
    )


def _run(store, capsys, *args, expected=0):
    code = main(["conflicts", "--store", str(store), *args])
    out, err = capsys.readouterr()
    assert code == expected, (out, err)
    assert "Private body" not in out
    return out


def test_signals_and_scope(store, capsys):
    _add(store, "plan-a", "BEACON, Beacon", "src/Main.py")
    _add(store, "plan-b", "beacon", "src/main.py", "north")
    _add(store, "plan-c", "Light", "src/Main.py", "")
    _add(store, "plan-d", "Light", "unrelated")
    _add(store, "plan-e", repo="South")
    _add(store, "plan-f", status="draft")
    _add(store, "plan-g", status="superseded")
    out = _run(store, capsys, "--doc", "plan-a")
    assert out.count("plan-b") == 1 and out.count("plan-c") == 1
    assert "beacon" in out.lower() and "src/Main.py" in out
    assert "src/main.py" not in out
    assert all(f"plan-{name}" not in out for name in "defg")
    scoped = _run(store, capsys, "--repo", " NORTH ", "--doc", "plan-a")
    assert "plan-b" in scoped and "plan-c" not in scoped
    _run(store, capsys, "--repo", "South", "--doc", "plan-a", expected=1)
    _run(store, capsys, "--doc", "plan-f", expected=1)


def test_order_limit_and_no_writes(store, capsys):
    for name in ("plan-c", "plan-b", "plan-a"):
        _add(store, name)
    _add(store, "plan-d", file="x")
    _add(store, "plan-e", file="x")
    before = {p: p.read_bytes() for p in store.rglob("*") if p.is_file()}
    out = _run(store, capsys, "--limit", "2")
    assert "plan-d" in out and "plan-e" in out
    assert out.index("plan-d") < out.index("plan-a")
    assert "plan-b" in out and "plan-c" not in out
    assert "2 of 10" in out and "incomplete" not in out
    assert before == {p: p.read_bytes() for p in store.rglob("*") if p.is_file()}


def test_no_repo_only_matches_or_empty_signals(store, capsys):
    _add(store, "plan-a", "' '")
    _add(store, "plan-b", "' '")
    assert "No candidates" in _run(store, capsys)
    _run(store, capsys, "--doc", "no-such", expected=1)


def test_scan_errors_and_duplicates_are_not_silent(store, capsys):
    _add(store, "plan-a")
    _add(store, "plan-b")
    _add(store, "plan-c", alias="plan-a")
    write_file(store / "sessions", "broken.md", "---\n[")
    out = _run(store, capsys, expected=1)
    assert "incomplete" in out and "No candidates" not in out
    _run(store, capsys, "--doc", "plan-a", expected=1)


def test_budget_does_not_hide_targeted_results(store, capsys, monkeypatch):
    from engmem import conflicts

    monkeypatch.setattr(conflicts, "PAIR_BUDGET", 1)
    for name in ("plan-a", "plan-b", "plan-c"):
        _add(store, name)
    assert "incomplete" in _run(store, capsys, expected=1)
    assert _run(store, capsys, "--doc", "plan-c").count("plan-c") == 2


def test_metadata_cannot_inject_lines(store, capsys):
    for name in ("plan-a", "plan-b"):
        _add(store, name, r'"lamp\nextra\x1b[2J"')
    out = _run(store, capsys)
    assert "lamp" in out and "\nextra" not in out and "\x1b" not in out


@pytest.mark.parametrize("args", [("--limit", "0"), ("--limit", "101"), ("--repo", " ")])
def test_bad_options(store, args):
    with pytest.raises(SystemExit) as exc:
        main(["conflicts", "--store", str(store), *args])
    assert exc.value.code == 2


def test_long_ids_remain_distinguishable(store, capsys):
    names = ["plan-" + "x" * 120 + suffix for suffix in "ab"]
    for index, name in enumerate(names):
        _add(store, f"source-{index}", alias=name)
    out = _run(store, capsys)
    assert all(name in out for name in names)


def test_damaged_repository_scope_is_not_an_unscoped_match(store, capsys):
    _add(store, "plan-a")
    write_file(store / "sessions", "plan-b.md",
               "---\nid: plan-b\nstatus: active\nentities: [Beacon]\nrepos: {South: main}\n---\n")
    out = _run(store, capsys, expected=1)
    assert "incomplete" in out and "repos" in out and "Potential conflicts" not in out


def test_find_candidate_by_entity_across_repos_only_in_allowed_scope(store, capsys):
    from engmem.staging import version_of

    _add(store, "old-retry", repo="orders")
    _add(store, "other-rule", repo="accounting")
    _add(store, "private-draft", repo="orders", status="draft")
    version = version_of((store / "sessions/old-retry.md").read_bytes())
    args = ("--entity", "Beacon", "--repo")
    assert "old-retry" not in _run(store, capsys, *args, "storefront")
    out = _run(store, capsys, *args, "orders")
    assert f"old-retry@{version}" in out and "other-rule" not in out
    assert "private-draft" not in out and "confirm" in out


def test_entity_review_marks_truncation_only_for_visible_candidates(store, capsys):
    _add(store, "old-retry", repo="orders")
    _add(store, "other-rule", repo="accounting")
    args = ("--entity", "Beacon", "--repo", "orders", "--limit", "1")
    assert "more candidates" not in _run(store, capsys, *args)
    _add(store, "new-retry", repo="orders")
    out = _run(store, capsys, *args)
    assert "more candidates" in out and "other-rule" not in out


def _copy(store, name, *copies):
    for copy in copies:
        (store / "sessions" / f"{copy}.md").write_bytes(
            (store / "sessions" / f"{name}.md").read_bytes()
        )


@pytest.mark.parametrize("target", ["plan-a", "plan-b"])
def test_an_identical_backup_keeps_the_pair_and_is_reported(store, capsys, target):
    _add(store, "plan-a")
    _add(store, "plan-b")
    pair = _run(store, capsys, "--doc", target)
    assert "plan-a" in pair and "note:" not in pair
    _copy(store, "plan-a", "backup", "aaa")
    for args in (("--doc", target), ()):
        out = _run(store, capsys, *args)
        assert "showing 1 of 1" in out and "incomplete" not in out
        note, = [line for line in out.splitlines() if line.startswith("note:")]
        assert "plan-a has identical copies (aaa.md, backup.md, plan-a.md)" in note


def test_an_identical_backup_keeps_the_entity_candidate_and_is_reported(store, capsys):
    from engmem.staging import version_of

    _add(store, "plan-a")
    _copy(store, "plan-a", "backup")
    version = version_of((store / "sessions/plan-a.md").read_bytes())
    out = _run(store, capsys, "--entity", "Beacon", "--repo", "North")
    assert out.count(f"plan-a@{version}") == 1
    assert "note: plan-a has identical copies (backup.md, plan-a.md)" in out


def test_only_shown_records_are_reported_as_copied(store, capsys):
    _add(store, "plan-a")
    _add(store, "plan-b")
    _add(store, "plan-far", repo="South")
    _copy(store, "plan-far", "far-backup")
    for args in (("--doc", "plan-a"), ("--repo", "North"), ("--entity", "Beacon", "--repo", "North")):
        out = _run(store, capsys, *args)
        assert "plan-a" in out and "far" not in out


@pytest.mark.parametrize("args", [(), ("--doc", "plan-b"), ("--entity", "Beacon")])
def test_copies_that_differ_are_never_chosen(store, capsys, args):
    _add(store, "plan-a")
    _add(store, "plan-b")
    _copy(store, "plan-a", "backup")
    _add(store, "changed", alias="plan-a", file="other.py")
    out = _run(store, capsys, *args, expected=1)
    assert "Review incomplete: 1 load error" in out and "plan-a" not in out


def test_file_conflicts_need_the_same_path_in_the_same_repository(store, capsys):
    for name, coverage in (
        ("one-rule", "{shop: [orders.py]}"),
        ("other-rule", "{orders: [orders.py]}"),
        ("shared-rule", "{' SHOP ': [orders.py]}"),
        ("old-rule", "[orders.py]"),
    ):
        write_file(store / "sessions", f"{name}.md",
                   f"---\nid: {name}\nstatus: active\nrepos: [orders, shop]\n"
                   f"covers_files: {coverage}\n---\nRule.\n")
    for args in ((), ("--doc", "one-rule"), ("--repo", "shop")):
        out = _run(store, capsys, *args)
        assert "showing 1 of 1" in out
        assert "one-rule <> shared-rule | file=orders.py, repo=shop" in out
    assert "No candidates" in _run(store, capsys, "--repo", "orders")
    _add(store, "legacy-rule", "", "orders.py", "Shop")
    out = _run(store, capsys, "--doc", "legacy-rule")
    assert "showing 2 of 2" in out and "other-rule" not in out and "old-rule" not in out


@pytest.mark.parametrize("paths, shared", [("orders.py, null", "orders.py"), ("z.py, 1", "z.py"),
                                           ("./a.py", "./a.py")])
def test_legacy_coverage_retains_literal_text_matches(store, capsys, paths, shared):
    for name in ("old-rule", "new-rule"):
        _add(store, name, "", paths, "orders")
    _add(store, "numeric-rule", "", "'1'", "orders")
    for args in ((), ("--doc", "old-rule"), ("--repo", "orders")):
        out = _run(store, capsys, *args)
        assert "showing 1 of 1" in out
        assert f"file={shared}, repo=orders" in out and "numeric-rule" not in out

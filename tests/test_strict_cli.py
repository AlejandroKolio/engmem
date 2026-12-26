import pytest

from engmem.cli import main
from test_strict_repo import ALPHA, BETA, note


def test_search_help_explains_strict_scope_and_warning_limit(capsys, monkeypatch):
    monkeypatch.setenv("COLUMNS", "80")
    with pytest.raises(SystemExit) as exc:
        main(["search", "--help"])
    assert exc.value.code == 0
    help_text = " ".join(capsys.readouterr().out.split())
    assert "requires --repo" in help_text
    assert "With --strict-repo, only warnings for selected records" in help_text


def test_strict_search_preserves_note_text_and_leaves_direct_reads_available(tmp_path, capsys):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, word="BetaOnly")
    visible = note(tmp_path, "2703-alpha", word=f"Settings also affect {BETA}",
                   heading="Cold-start primer", entities="[Settings]")
    assert main(["search", "Settings", "--store", str(tmp_path),
                 "--repo", ALPHA, "--strict-repo"]) == 0
    out, err = capsys.readouterr()
    assert f"Settings also affect {BETA}." in out
    assert "2701-old: superseded (successor unavailable)" in out
    assert "2702-new" not in out + err and "BetaOnly" not in out + err
    assert not (tmp_path / "versions" / "2702-new").exists()
    retained, = (tmp_path / "versions" / "2703-alpha").glob("*.md")
    assert retained.read_bytes() == visible.read_bytes()
    assert f"2703-alpha@{retained.stem}" in out

    assert main(["read", "2702-new", "--store", str(tmp_path)]) == 0
    assert "BetaOnly" in capsys.readouterr().out


@pytest.mark.parametrize("detail", [[], ["--all-warnings"]])
def test_strict_cli(tmp_path, capsys, detail):
    note(tmp_path, "2701-old", status="superseded", successor="2702-new")
    note(tmp_path, "2702-new", BETA, word="BetaOnly", entities="[]")
    (tmp_path / "beta-stray.md").touch()
    assert main(["search", "Settings", "--st", str(tmp_path), "--strict-repo",
                 "--repo", ALPHA, *detail]) == 0
    out, err = capsys.readouterr()
    assert "scope: strict repo svc-alpha " in out
    assert "2701-old: superseded (successor unavailable)" in out
    assert all(x not in out + err for x in ("2702-new", BETA, "BetaOnly", "beta-stray"))
    assert not (tmp_path / "versions" / "2702-new").exists()


@pytest.mark.parametrize("options", [[], ["--unscoped"], ["--all-repos"],
                                    ["--repo", ALPHA, "--repo", " "]])
def test_invalid_scope(tmp_path, capsys, options):
    assert main(["search", "Settings", "--store", str(tmp_path),
                 "--strict-repo", *options]) == 2
    out, err = capsys.readouterr()
    assert "--repo" in out and "store not found" not in out + err
    assert not list(tmp_path.iterdir())


def test_store_abbreviation(tmp_path, capsys):
    note(tmp_path, "2701-hit")
    assert main(["search", "Settings", "--st", str(tmp_path)]) == 0
    assert "2701-hit" in capsys.readouterr().out


def test_strict_stray_errors_preserve_only_count_and_generic_warning(store, capsys, monkeypatch):
    def partial_scan(root):
        return [root / "beta-stray.md"], ["beta-locked", "beta-unreadable"]

    monkeypatch.setattr("engmem.commands.stray_documents", partial_scan)
    assert main(["search", "Settings", "--store", str(store), "--strict-repo", "--repo", ALPHA]) == 0
    out, err = capsys.readouterr()
    assert "1 markdown file(s) sit outside the searched set" in out
    assert out.count("incomplete stray file scan") == err.count("incomplete stray file scan") == 1
    assert "beta-" not in out + err


def test_strict_stray_oserror_is_redacted_only_in_strict_mode(store, capsys, monkeypatch):
    def failed_scan(root):
        raise OSError("beta-private")

    monkeypatch.setattr("engmem.commands.stray_documents", failed_scan)
    args = ["search", "Settings", "--store", str(store), "--repo", ALPHA]
    assert main([*args, "--strict-repo"]) == 0
    out, err = capsys.readouterr()
    assert "incomplete stray file scan" in out and "incomplete stray file scan" in err
    assert "beta-private" not in out + err
    with pytest.raises(OSError, match="beta-private"):
        main(args)

from concurrent.futures import ThreadPoolExecutor

import pytest

from support.home import redirect_home
from support.platform import requires_symlinks

from engmem import workspaces as ws
from engmem.runtime import StoreSettingError
from engmem.settings import setting_file


@pytest.fixture
def home(tmp_path, monkeypatch):
    redirect_home(monkeypatch, tmp_path / "home")
    monkeypatch.chdir(tmp_path)
    return (tmp_path / "home").resolve()


def test_selection_and_forgetting_preserve_the_store(home, tmp_path, monkeypatch):
    company = tmp_path / "company"
    lab = company / "lab"
    child = lab / "client"
    child.mkdir(parents=True)
    assert ws.select() is None
    ws.create("work", None, [str(company)])
    ws.create("study", None, [])
    with pytest.raises(StoreSettingError):
        ws.select()
    ws.use("study")
    study = home / "Developer" / "engmem-workspaces" / "study"
    assert ws.select() == ("study", study)
    ws.use(None)
    monkeypatch.chdir(child)
    assert ws.select()[0] == "work"
    ws.bind("study", str(lab))
    assert ws.select() == ("study", study)
    assert ws.select("work")[0] == "work"
    ws.unbind("study", str(lab))
    assert ws.select()[0] == "work"
    ws.remove("study")
    assert (study / "sessions").is_dir()
    with pytest.raises(StoreSettingError):
        ws.create("study", None, [])
    ws.remove("work")
    assert ws.select() is None
    with pytest.raises(StoreSettingError):
        ws.select("work")


@pytest.mark.parametrize("name", ["", "A", "con", "aux", "com1", "../x", "a\n", "a/b", "-x"])
def test_name_is_portable(home, name):
    with pytest.raises(StoreSettingError):
        ws.create(name, None, [])
    assert not setting_file("workspaces.json").exists()


def test_registry_updates_are_serialized(home):
    with ThreadPoolExecutor(max_workers=4) as pool:
        list(pool.map(lambda n: ws.create(n, None, []), ("alpha", "beta", "gamma", "delta")))
    assert set(ws.list_workspaces()[0]) == {"alpha", "beta", "gamma", "delta"}


def test_overlaps_and_duplicate_roots_are_refused_before_creation(home, tmp_path):
    store = tmp_path / "stores" / "one"
    ws.create("work", str(store), [str(tmp_path)])
    for path in (store, store.parent, store / "two"):
        with pytest.raises(StoreSettingError):
            ws.create("personal", str(path), [])
    assert not (store / "two").exists()
    with pytest.raises(StoreSettingError):
        ws.create("personal", None, [str(tmp_path)])
    assert ws.select() == ("work", store.resolve())


def test_missing_store_never_falls_through(home, tmp_path):
    ws.create("work", None, [str(tmp_path)])
    ws.create("personal", None, [])
    ws.use("personal")
    store = ws.select()[1]
    (store / "sessions").rmdir()
    with pytest.raises(StoreSettingError):
        ws.select()
    ws.remove("work")


@requires_symlinks
@pytest.mark.parametrize("part", ["store", "sessions", "root"])
def test_redirected_paths_fail_closed(home, tmp_path, part):
    root = tmp_path / "project"
    root.mkdir()
    ws.create("work", None, [str(root)])
    ws.create("personal", None, [])
    ws.use("personal")
    store = ws.select("work")[1]
    path = {"store": store, "sessions": store / "sessions", "root": root}[part]
    path.rename(path.with_suffix(".old"))
    path.symlink_to(ws.select("personal")[1], target_is_directory=True)
    with pytest.raises(StoreSettingError):
        ws.select(None if part == "root" else "work")


@pytest.mark.parametrize("bad", ["", "[]", "{}", "{", '{"version": 1, "version": 1}',
                                    '{"version":1,"fallback":"work","workspaces":{}}'])
def test_invalid_registry_is_never_overwritten(home, bad):
    path = setting_file("workspaces.json")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(bad, encoding="utf-8")
    with pytest.raises(StoreSettingError):
        ws.select()
    with pytest.raises(StoreSettingError):
        ws.create("work", None, [])
    assert path.read_text(encoding="utf-8") == bad


def test_case_aliases_share_a_physical_root_and_store(home, tmp_path, monkeypatch):
    root = tmp_path / "Research"
    root.mkdir()
    alias = tmp_path / "research"
    if not alias.exists():
        pytest.skip("case-sensitive filesystem")
    ws.create("work", str(tmp_path / "Records"), [str(alias)])
    ws.create("study", None, [])
    ws.use("study")
    monkeypatch.chdir(root)
    assert ws.select()[0] == "work"
    with pytest.raises(StoreSettingError):
        ws.bind("study", str(root))
    with pytest.raises(StoreSettingError):
        ws.create("copy", str(tmp_path / "records" / "new"), [])

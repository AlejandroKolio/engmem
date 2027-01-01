import json
import re
import secrets
import subprocess
import sys
import tomllib
from contextlib import closing
from pathlib import Path

import pytest

from engmem import cli, workspaces
from engmem.settings import setting_file
from support import rpc
from support.docs import ACTIVE_CONTENT, DRAFT_CONTENT
from support.platform import requires_permission_enforcement, requires_symlinks

DOC = "20260101-widget-cache"
OLD = "20250101-original"
CREATE = {"id": DOC, "content": DRAFT_CONTENT}


def capture_key(project):
    output = subprocess.check_output(
        [rpc.ENGMEM_BIN, "capture", "show"], cwd=project, text=True, encoding="utf-8"
    )
    return re.search(r"^store-key: ([a-f0-9]{64})$", output, re.MULTILINE)[1]


def live_key(client):
    nonce = secrets.token_hex(8)
    result = client.tool_call("engmem_runtime_info", {"nonce": nonce})
    info = json.loads(rpc.text(result))
    assert info["nonce"] == nonce
    return info["store_key"]


def snapshot(store):
    return {p.relative_to(store): p.read_bytes() for p in store.rglob("*") if p.is_file()}


def test_codex_work_profile_cannot_save_personal_task(env, tmp_path, monkeypatch):
    home, work = env
    personal = tmp_path / "personal"
    personal.mkdir()
    for name, project in (("work", work), ("personal", personal)):
        workspaces.create(name, str(home / name), [str(project)])
    assert cli.main(["install", "--agent", "codex"]) == 0
    profile = tomllib.loads((home / ".codex/config.toml").read_text(encoding="utf-8"))
    args = profile["mcp_servers"]["engmem"]["args"]
    store = Path(args[args.index("--store") + 1])
    assert store == (home / "work").resolve()
    monkeypatch.chdir(personal)
    key = capture_key(personal)
    with closing(rpc.McpClient(store)) as client:
        pinned = live_key(client)
        assert key != pinned == capture_key(work)
        before = snapshot(store)
        for extra in ({}, {"expected_store_key": key}):
            result = client.tool_call("engmem_create_draft", {**CREATE, **extra})
            assert result.get("isError") and "expected_store_key" in rpc.text(result)
            assert snapshot(store) == before
    assert not list(home.glob(f"*/sessions/{DOC}.md"))


def test_all_document_writes_require_the_original_key_in_a_mixed_profile(env):
    home, work = env
    store = home / "work"
    workspaces.create("work", str(store), [str(work)])
    workspaces.create("personal", str(home / "personal"), [])
    key = capture_key(work)
    old = store / "sessions" / f"{OLD}.md"
    old.write_text(ACTIVE_CONTENT.replace(DOC, OLD), encoding="utf-8")
    new = store / "sessions" / f"{DOC}.md"

    with closing(rpc.McpClient(store)) as client:
        assert live_key(client) == key

        def write(name, args):
            before = snapshot(store)
            for extra in ({}, {"expected_store_key": "0" * 64}):
                refused = client.tool_call(name, {**args, **extra})
                assert refused.get("isError") and "expected_store_key" in rpc.text(refused)
                assert key not in rpc.text(refused) and "CacheWarmer" not in rpc.text(refused)
                assert snapshot(store) == before
            result = client.tool_call(name, {**args, "expected_store_key": key})
            assert not result.get("isError"), rpc.text(result)
            return rpc.text(result)

        created = write("engmem_create_draft", CREATE)
        assert new.read_text(encoding="utf-8") == DRAFT_CONTENT
        version = re.search(r"version: (\w+)", created)[1]
        completion = {"id": DOC, "content": ACTIVE_CONTENT, "expected_version": version}
        stale = client.tool_call("engmem_complete_draft", {
            **completion, "expected_version": "0" * 16, "expected_store_key": "0" * 64,
        })
        assert stale.get("isError") and "expected_store_key" in rpc.text(stale)
        assert version not in rpc.text(stale) and "WidgetCache" not in rpc.text(stale)
        write("engmem_complete_draft", completion)
        assert new.read_text(encoding="utf-8") == ACTIVE_CONTENT
        write("engmem_mark_superseded", rpc.versioned(store, {"id": OLD, "superseded_by": DOC}))
        assert "status: superseded" in old.read_text(encoding="utf-8")


@pytest.mark.parametrize("value", [None, 42, False, [], {}])
def test_explicit_non_string_key_is_never_an_omission(tmp_path, value):
    message = rpc.tools_call_msg(1, name="engmem_create_draft", arguments={**CREATE, "expected_store_key": value})
    _, replies, _ = rpc.run(tmp_path, message)
    assert replies[0]["error"]["code"] == rpc.INVALID_PARAMS
    assert "must be a string" in replies[0]["error"]["message"]


def test_legacy_client_only_works_while_the_profile_has_one_store(env):
    home, work = env
    store = home / "work"
    workspaces.create("work", str(store), [str(work)])
    with closing(rpc.McpClient(store)) as client:
        refused = client.tool_call("engmem_create_draft", {**CREATE, "expected_store_key": ""})
        assert refused.get("isError")
        assert not client.tool_call("engmem_create_draft", CREATE).get("isError")
        workspaces.create("personal", str(home / "personal"), [])
        args = rpc.versioned(store, {"id": DOC, "content": ACTIVE_CONTENT})
        result = client.tool_call("engmem_complete_draft", args)
        assert result.get("isError") and "expected_store_key" in rpc.text(result)
        assert (store / "sessions" / f"{DOC}.md").read_text(encoding="utf-8") == DRAFT_CONTENT


@pytest.mark.parametrize("flags", [(), ("--read-only",)])
@pytest.mark.parametrize("redirect", [False, pytest.param(True, marks=requires_symlinks)])
def test_running_server_refuses_replaced_root_before_any_store_access(tmp_path, flags, redirect):
    store = tmp_path / "store"
    (store / "sessions").mkdir(parents=True)
    with closing(rpc.McpClient(store, *flags)) as client:
        client.call("initialize", {"protocolVersion": rpc.PROTOCOL_VERSION})
        store.rename(tmp_path / "original")
        target = tmp_path / "other" if redirect else store
        (target / "sessions").mkdir(parents=True)
        (target / "sessions" / f"{OLD}.md").write_text(ACTIVE_CONTENT.replace(DOC, OLD), encoding="utf-8")
        if redirect:
            store.symlink_to(target, target_is_directory=True)
        before = snapshot(target)
        calls = [
            ("engmem_search", {"query": "WidgetCache"}),
            ("engmem_search_by_role", {"query": "WidgetCache", "role": "decisions"}),
        ]
        if not flags:
            calls.extend([
                ("engmem_runtime_info", {"nonce": "after"}),
                ("engmem_read", {"id": OLD}),
                ("engmem_create_draft", CREATE),
            ])
        for name, args in calls:
            result = client.tool_call(name, args)
            assert result.get("isError") and "restart" in rpc.text(result)
            assert OLD not in rpc.text(result) and str(target) not in rpc.text(result)
            assert snapshot(target) == before


def test_missing_store_can_be_installed_once_and_then_is_pinned(tmp_path):
    store = tmp_path / "new"
    with closing(rpc.McpClient(store)) as client:
        key = live_key(client)
        assert not store.exists()
        (store / "sessions").mkdir(parents=True)
        assert live_key(client) == key
        created = client.tool_call("engmem_create_draft", {**CREATE, "expected_store_key": key})
        assert not created.get("isError"), rpc.text(created)
        store.rename(tmp_path / "moved")
        result = client.tool_call("engmem_create_draft", {**CREATE, "expected_store_key": key})
        assert result.get("isError") and "restart" in rpc.text(result)
        assert not store.exists()


@pytest.mark.parametrize("source", ["workspace", "environment", "saved", "default", "broken"])
def test_explicit_pin_is_not_a_single_store_when_cli_can_route_elsewhere(env, monkeypatch, source):
    home, project = env
    store = home / "pinned"
    (store / "sessions").mkdir(parents=True)
    other = home / "Developer" / "engmem"
    if source == "workspace":
        workspaces.create("other", str(other), [str(project)])
    elif source == "environment":
        monkeypatch.setenv("ENGMEM_HOME", str(other))
    elif source == "saved":
        assert cli.main(["store", "set", str(other)]) == 0
    elif source == "default":
        (other / "sessions").mkdir(parents=True)
    else:
        registry = setting_file("workspaces.json")
        registry.parent.mkdir(parents=True)
        registry.write_text("{", encoding="utf-8")
    result, refused = rpc.call(store, name="engmem_create_draft", arguments=CREATE)
    assert refused and "expected_store_key" in rpc.text(result)
    assert not snapshot(store)


@requires_symlinks
def test_existing_store_alias_may_not_be_retargeted(env):
    home, _ = env
    store = home / "store"
    alias = home / "alias"
    (store / "sessions").mkdir(parents=True)
    alias.symlink_to(store, target_is_directory=True)
    with closing(rpc.McpClient(alias)) as client:
        key = live_key(client)
        store.rename(home / "moved")
        alias.unlink()
        alias.symlink_to(home / "moved", target_is_directory=True)
        refused = client.tool_call("engmem_create_draft", {**CREATE, "expected_store_key": key})
        assert refused.get("isError") and "restart" in rpc.text(refused)
        assert not snapshot(home / "moved")


def test_unknown_registry_shape_cannot_enable_legacy_writes(env):
    home, work = env
    store = home / "work"
    workspaces.create("work", str(store), [str(work)])
    registry = setting_file("workspaces.json")
    data = json.loads(registry.read_bytes())
    data["fallback"] = "missing"
    registry.write_text(json.dumps(data), encoding="utf-8")
    result, refused = rpc.call(store, name="engmem_create_draft", arguments=CREATE)
    assert refused and "expected_store_key" in rpc.text(result)
    assert not snapshot(store)


def registry_with(store, roots, **changes):
    entry = {"store": str(store), "roots": roots}
    return {"version": 1, "fallback": None, "workspaces": {"work": entry}, **changes}


INVALID_REGISTRIES = {
    "boolean-version": lambda s, r: registry_with(s, r, version=True),
    "float-version": lambda s, r: registry_with(s, r, version=1.0),
    "future-version": lambda s, r: registry_with(s, r, version=2),
    "missing-version": lambda s, r: {"fallback": None, "workspaces": {"work": {"store": str(s), "roots": r}}},
    "extra-field": lambda s, r: registry_with(s, r, extra=1),
    "missing-roots": lambda s, r: registry_with(s, r, workspaces={"work": {"store": str(s)}}),
    "extra-entry-field": lambda s, r: registry_with(
        s, r, workspaces={"work": {"store": str(s), "roots": r, "extra": 1}}
    ),
    "roots-not-a-list": lambda s, r: registry_with(s, r[0]),
    "relative-root": lambda s, r: registry_with(s, ["work"]),
    "parent-root": lambda s, r: registry_with(s, [f"{r[0]}/../other"]),
    "blank-root": lambda s, r: registry_with(s, [" "]),
    "non-string-root": lambda s, r: registry_with(s, [1]),
    "duplicate-root": lambda s, r: registry_with(s, [*r, *r]),
    "invalid-name": lambda s, r: registry_with(s, r, workspaces={"Work": {"store": str(s), "roots": r}}),
    "reserved-name": lambda s, r: registry_with(s, r, workspaces={"con": {"store": str(s), "roots": r}}),
    "unprintable-store": lambda s, r: registry_with(f"{s}\n", r),
    "unknown-fallback": lambda s, r: registry_with(s, r, fallback="missing"),
    "non-string-fallback": lambda s, r: registry_with(s, r, fallback=["work"]),
    "list": lambda s, r: [],
}


def document_writes(store):
    old = store / "sessions" / f"{OLD}.md"
    old.write_text(ACTIVE_CONTENT.replace(DOC, OLD), encoding="utf-8")
    yield "engmem_create_draft", lambda: CREATE
    yield "engmem_complete_draft", lambda: rpc.versioned(store, {"id": DOC, "content": ACTIVE_CONTENT})
    yield "engmem_mark_superseded", lambda: rpc.versioned(store, {"id": OLD, "superseded_by": DOC})


def assert_cli_refuses(project):
    shown = subprocess.run([rpc.ENGMEM_BIN, "capture", "show"], cwd=project, capture_output=True)
    assert shown.returncode == 2
    return shown.stderr


def assert_key_required(client, store, name, args):
    before = snapshot(store)
    result = client.tool_call(name, args)
    assert result.get("isError") and "expected_store_key required" in rpc.text(result)
    assert snapshot(store) == before


@pytest.mark.parametrize("damage", INVALID_REGISTRIES.values(), ids=INVALID_REGISTRIES)
def test_registry_damaged_while_running_stops_every_keyless_write_until_repaired(env, damage):
    home, work = env
    store = (home / "work").resolve()
    workspaces.create("work", str(store), [str(work)])
    registry = setting_file("workspaces.json")
    valid = registry.read_bytes()
    damaged = json.dumps(damage(store, [str(work.resolve())]))
    with closing(rpc.McpClient(store)) as client:
        for name, arguments in document_writes(store):
            args = arguments()
            registry.write_text(damaged, encoding="utf-8")
            assert_cli_refuses(work)
            assert_key_required(client, store, name, args)
            assert registry.read_text(encoding="utf-8") == damaged
            registry.write_bytes(valid)
            result = client.tool_call(name, args)
            assert not result.get("isError"), rpc.text(result)


def test_invalid_registry_still_allows_an_explicit_key_and_read_only_search(env):
    home, work = env
    store = (home / "work").resolve()
    workspaces.create("work", str(store), [str(work)])
    key = capture_key(work)
    setting_file("workspaces.json").write_text(
        json.dumps(registry_with(store, [str(work)], version=True)), encoding="utf-8"
    )
    with closing(rpc.McpClient(store)) as client:
        for name, arguments in document_writes(store):
            result = client.tool_call(name, {**arguments(), "expected_store_key": key})
            assert not result.get("isError"), rpc.text(result)
    with closing(rpc.McpClient(store, "--read-only")) as client:
        result = client.tool_call("engmem_search", {"query": "WidgetCache"})
        assert not result.get("isError") and DOC in rpc.text(result)


@requires_symlinks
@pytest.mark.parametrize(("part", "reason"), [
    ("root", b"workspace root redirected:"),
    ("sessions", b"workspace sessions directory missing or redirected:"),
], ids=["root", "sessions"])
def test_redirected_workspace_path_requires_a_key(env, monkeypatch, part, reason):
    home, work = env
    store = (home / "work").resolve()
    workspaces.create("work", str(store), [str(work)])
    path = work.resolve() if part == "root" else store / "sessions"
    moved = path.with_name("moved")
    key = capture_key(work)
    cwd_outside_renamed_directory = home
    monkeypatch.chdir(cwd_outside_renamed_directory)
    with closing(rpc.McpClient(store)) as client:
        assert live_key(client) == key
        path.rename(moved)
        path.symlink_to(moved, target_is_directory=True)
        assert reason in assert_cli_refuses(moved if part == "root" else work)
        assert_key_required(client, store, "engmem_create_draft", CREATE)
        path.unlink()
        moved.rename(path)
        assert capture_key(work) == key
        assert not client.tool_call("engmem_create_draft", CREATE).get("isError")


@pytest.mark.parametrize("damage", ["", " \n", "{}\n\n", "{}\0", "relative", "{}\n{}"])
def test_invalid_saved_store_requires_a_key_until_repaired(env, damage):
    home, work = env
    store = (home / "pinned").resolve()
    (store / "sessions").mkdir(parents=True)
    assert cli.main(["store", "set", str(store)]) == 0
    setting = setting_file("store")
    valid = setting.read_bytes()
    with closing(rpc.McpClient(store)) as client:
        setting.write_text(damage.replace("{}", str(store)), encoding="utf-8")
        assert_cli_refuses(work)
        assert_key_required(client, store, "engmem_create_draft", CREATE)
        setting.write_bytes(valid)
        assert not client.tool_call("engmem_create_draft", CREATE).get("isError")


@pytest.mark.parametrize("damage", [
    "file",
    pytest.param("dangling", marks=requires_symlinks),
    pytest.param("dangling-parent", marks=requires_symlinks),
])
def test_unavailable_default_is_not_an_absent_default(env, damage):
    home, _ = env
    store = (home / "pinned").resolve()
    (store / "sessions").mkdir(parents=True)
    default = home / "Developer" / "engmem"
    broken = default.parent if damage == "dangling-parent" else default
    broken.parent.mkdir(parents=True, exist_ok=True)
    if damage == "file":
        broken.write_text("", encoding="utf-8")
    else:
        broken.symlink_to(home / "unmounted", target_is_directory=True)
    with closing(rpc.McpClient(store)) as client:
        assert_key_required(client, store, "engmem_create_draft", CREATE)
        broken.unlink()
        assert not client.tool_call("engmem_create_draft", CREATE).get("isError")


@pytest.mark.parametrize("flags", [(), ("--store", ""), ("--workspace", "work")],
                         ids=["implicit", "blank-store", "named"])
def test_server_without_an_explicit_store_loses_keyless_writes_with_its_workspace(env, flags):
    home, work = env
    store = (home / "work").resolve()
    workspaces.create("work", str(store), [str(work)])
    key = capture_key(work)
    with closing(rpc.McpClient(None, *flags)) as client:
        assert live_key(client) == key
        for name, arguments in document_writes(store):
            args = arguments()
            workspaces.remove("work")
            assert capture_key(work) != key
            assert_key_required(client, store, name, args)
            assert not (home / "Developer").exists()
            workspaces.create("work", str(store), [str(work)])
            result = client.tool_call(name, args)
            assert not result.get("isError"), rpc.text(result)


def test_server_bound_by_the_saved_choice_loses_keyless_writes_with_it(env):
    home, _ = env
    store = (home / "saved").resolve()
    (store / "sessions").mkdir(parents=True)
    assert cli.main(["store", "set", str(store)]) == 0
    with closing(rpc.McpClient(None)) as client:
        live_key(client)
        setting_file("store").unlink()
        assert_key_required(client, store, "engmem_create_draft", CREATE)
        assert cli.main(["store", "set", str(store)]) == 0
        assert not client.tool_call("engmem_create_draft", CREATE).get("isError")


def test_explicit_store_keeps_keyless_writes_after_the_last_workspace_is_removed(env):
    home, work = env
    store = (home / "work").resolve()
    workspaces.create("work", str(store), [str(work)])
    with closing(rpc.McpClient(store)) as client:
        for name, arguments in document_writes(store):
            args = arguments()
            if workspaces.list_workspaces()[0]:
                workspaces.remove("work")
            result = client.tool_call(name, args)
            assert not result.get("isError"), rpc.text(result)


def test_implicit_default_store_accepts_keyless_writes(env):
    home, _ = env
    store = home / "Developer" / "engmem"
    (store / "sessions").mkdir(parents=True)
    with closing(rpc.McpClient(None)) as client:
        assert not client.tool_call("engmem_create_draft", CREATE).get("isError")
    assert (store / "sessions" / f"{DOC}.md").is_file()


@requires_symlinks
@pytest.mark.skipif(sys.platform == "win32", reason="Windows drops `..` before it opens a path")
@pytest.mark.parametrize("flags", [(), ("--workspace", "work"), ("--store", "pinned")],
                         ids=["implicit", "named", "explicit"])
@pytest.mark.parametrize("source", ["default", "default-parent", "home", "saved", "environment"])
@pytest.mark.parametrize("fault", ["missing", pytest.param("denied", marks=requires_permission_enforcement)])
def test_unreachable_route_to_the_pinned_store_requires_a_key(env, monkeypatch, flags, source, fault):
    home = env[0].resolve()
    store = home / "pinned"
    workspaces.create("work", str(store), [str(home)])
    mount = home / "mount"
    mount.mkdir()
    default = home / "Developer" / "engmem"
    if source == "default":
        default.parent.mkdir()
        default.symlink_to(mount / ".." / "pinned", target_is_directory=True)
    elif source == "default-parent":
        (home / "real").mkdir()
        (home / "real" / "engmem").symlink_to(store, target_is_directory=True)
        default.parent.symlink_to(mount / ".." / "real", target_is_directory=True)
    elif source == "home":
        default.parent.mkdir()
        default.symlink_to(store, target_is_directory=True)
        for name in ("HOME", "USERPROFILE"):
            monkeypatch.setenv(name, str(mount / ".."))
    elif source == "environment":
        monkeypatch.setenv("ENGMEM_HOME", str(mount / ".." / "pinned"))
    monkeypatch.chdir(home)
    with closing(rpc.McpClient(None, *flags)) as client:
        live_key(client)
        workspaces.remove("work")
        if source == "saved":
            assert cli.main(["store", "set", str(mount / ".." / "pinned")]) == 0
            assert ".." in setting_file("store").read_text(encoding="utf-8")
        for name, arguments in document_writes(store):
            args = arguments()
            if fault == "missing":
                mount.rmdir()
            else:
                mount.chmod(0)
            try:
                assert_key_required(client, store, name, args)
            finally:
                if fault == "missing":
                    mount.mkdir()
                else:
                    mount.chmod(0o700)
            result = client.tool_call(name, args)
            assert not result.get("isError"), rpc.text(result)


@pytest.mark.parametrize("source", ["default", "saved", "environment"])
def test_uninitialized_store_reports_itself_and_accepts_keyless_writes_once_created(env, monkeypatch, source):
    home, _ = env
    store = home / "Developer" / "engmem" if source == "default" else home / "new"
    if source == "saved":
        setting = setting_file("store")
        setting.parent.mkdir(parents=True)
        setting.write_text(str(store), encoding="utf-8")
    elif source == "environment":
        monkeypatch.setenv("ENGMEM_HOME", str(store))
    with closing(rpc.McpClient(None)) as client:
        result = client.tool_call("engmem_create_draft", CREATE)
        assert result.get("isError") and "store not found" in rpc.text(result)
        assert not store.exists()
        (store / "sessions").mkdir(parents=True)
        result = client.tool_call("engmem_create_draft", CREATE)
        assert not result.get("isError"), rpc.text(result)

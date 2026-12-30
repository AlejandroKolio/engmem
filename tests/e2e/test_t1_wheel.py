import base64
import hashlib
import json
import os
import stat
import subprocess
import sys
import tomllib
import zipfile
from pathlib import Path

import pytest

from agentsim import t1, t1_wheel
from agentsim.sandbox import REPO_ROOT

pytestmark = pytest.mark.e2e

INFO = "engmem-0.6.0.dist-info"
PRODUCT = {
    "engmem/__init__.py": "from importlib.metadata import version\n__version__ = version('engmem')\n",
    "engmem/templates/start.md": "start\n",
    f"{INFO}/METADATA": "Metadata-Version: 2.4\nName: engmem\nVersion: 0.6.0\n",
}


@pytest.fixture
def wheel(tmp_path, monkeypatch):
    def build(files=None, link=None):
        path = tmp_path / "engmem.whl"
        with zipfile.ZipFile(path, "w") as archive:
            for name, text in (PRODUCT if files is None else files).items():
                archive.writestr(name, text)
            if link:
                entry = zipfile.ZipInfo(link)
                entry.external_attr = (stat.S_IFLNK | 0o777) << 16
                archive.writestr(entry, "/etc/passwd")
        monkeypatch.setattr(t1_wheel, "WHEEL_SHA256", hashlib.sha256(path.read_bytes()).hexdigest())
        return path

    return build


@pytest.fixture
def site(tmp_path, monkeypatch):
    """A stand-in for the environment's site-packages, with one small file per dependency."""
    root = tmp_path / "site"
    for package, (name, version) in t1_wheel.DEPENDENCIES.items():
        _install(root, package, name, version)
    monkeypatch.setattr(t1_wheel, "_site", lambda: root)
    return root


def _install(root, package, name, version):
    files = {f"{package}/__init__.py": f"NAME = {name!r}\n", f"{package}/data/table.txt": "data\n"}
    rows = [f"{package}/__pycache__/__init__.cpython-311.pyc,,", f"../../bin/{package},,"]
    for path, text in files.items():
        (root / path).parent.mkdir(parents=True, exist_ok=True)
        (root / path).write_bytes(text.encode())
        digest = base64.urlsafe_b64encode(hashlib.sha256(text.encode()).digest()).rstrip(b"=").decode()
        rows.append(f"{path},sha256={digest},{len(text)}")
    info = root / f"{name.replace('-', '_')}-{version}.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n")
    (info / "RECORD").write_text("\n".join(rows) + "\n")


def _files(target):
    return {p.relative_to(target).as_posix() for p in target.rglob("*") if not p.is_dir()}


def test_pins_match_the_lock_file_and_the_frozen_product():
    lock = tomllib.loads((REPO_ROOT / "uv.lock").read_text(encoding="utf-8"))
    locked = {package["name"]: package for package in lock["package"]}
    assert dict(t1_wheel.DEPENDENCIES.values()) == {
        name: locked[name]["version"] for name in ("pyyaml", "markdown-it-py", "mdurl")
    }
    needed, queue = set(), ["engmem"]
    while queue:
        for dependency in locked[queue.pop()].get("dependencies", []):
            needed.add(dependency["name"])
            queue.append(dependency["name"])
    assert needed == {name for name, _ in t1_wheel.DEPENDENCIES.values()}
    assert (t1.PRODUCT_REVISION, t1_wheel.WHEEL_SHA256) == (
        "611b94195582b60ed2f105bdc083dd2adab6c601",
        "31509b14d4bdab53eb58efecca9c16ea30503554fca16d0b5f513aa5173c656b",
    )


def test_the_installation_holds_only_the_product_and_its_runtime_packages(wheel, site, tmp_path):
    (site / "editable.pth").write_text("/somewhere/src\n")
    (site / "yaml" / "stray.py").write_text("raise SystemExit\n")
    target = tmp_path / "product"
    report = t1_wheel.prepare(wheel(), target)
    expected = {*PRODUCT}
    for package in ("yaml", "markdown_it", "mdurl"):
        expected |= {f"{package}/__init__.py", f"{package}/data/table.txt"}
    assert _files(target) == expected
    assert json.loads(json.dumps(report)) == report
    assert report["wheel_sha256"] == t1_wheel.WHEEL_SHA256
    assert report["product"] == t1.PRODUCT_REVISION
    assert report["dependencies"] == {"pyyaml": "6.0.3", "markdown-it-py": "4.2.0", "mdurl": "0.1.2"}
    assert report["files"] == {
        name: hashlib.sha256((target / name).read_bytes()).hexdigest() for name in expected
    }


@pytest.mark.skipif(os.name != "posix", reason="POSIX modes")
def test_the_installation_is_private_writable_and_shares_no_file_with_the_source(wheel, site, tmp_path):
    target = tmp_path / "product"
    before = os.umask(0)
    try:
        t1_wheel.prepare(wheel(), target)
    finally:
        os.umask(before)
    for path in (target, *target.rglob("*")):
        assert not path.is_symlink()
        assert stat.S_IMODE(path.stat().st_mode) == (0o700 if path.is_dir() else 0o600)
        assert path.is_dir() or path.stat().st_nlink == 1
    (target / "later.txt").write_text("the caller adds its own files")


def test_a_wheel_with_other_bytes_installs_nothing(wheel, site, tmp_path):
    path = wheel()
    path.write_bytes(path.read_bytes() + b"\0")
    with pytest.raises(ValueError, match="SHA-256"):
        t1_wheel.prepare(path, tmp_path / "product")
    assert not (tmp_path / "product").exists()


@pytest.mark.parametrize("name", [
    "../outside.py", "/outside.py", "engmem/../../outside.py", "engmem/a:b.py", "C:/outside.py", "other/module.py",
    pytest.param("engmem/a\\b.py", marks=pytest.mark.skipif(os.sep == "\\", reason="zipfile turns it into /")),
    "engmem.pth", "engmem/hook.pth", "engmem/__pycache__/x.cpython-311.pyc", "engmem/module.pyc", "engmem/",
    "engmem-0.6.0.data/scripts/run", f"{INFO}/direct_url.json", "ENGMEM/__init__.py",
])
def test_an_unexpected_wheel_member_installs_nothing(wheel, site, tmp_path, name):
    with pytest.raises(ValueError, match="wheel member"):
        t1_wheel.prepare(wheel({**PRODUCT, name: "x"}), tmp_path / "product")
    assert not (tmp_path / "product").exists()


def test_a_link_or_a_repeated_name_in_the_wheel_installs_nothing(wheel, site, tmp_path):
    with pytest.raises(ValueError, match="wheel member"):
        t1_wheel.prepare(wheel(link="engmem/link.py"), tmp_path / "product")
    with pytest.raises(ValueError, match="wheel member"):
        t1_wheel.prepare(wheel({**PRODUCT, "engmem/__INIT__.py": "x"}), tmp_path / "product")
    assert not (tmp_path / "product").exists()


@pytest.mark.parametrize("missing", ["engmem/__init__.py", f"{INFO}/METADATA"])
def test_an_incomplete_wheel_installs_nothing(wheel, site, tmp_path, missing):
    files = {name: text for name, text in PRODUCT.items() if name != missing}
    with pytest.raises(ValueError, match="incomplete wheel"):
        t1_wheel.prepare(wheel(files), tmp_path / "product")
    assert not (tmp_path / "product").exists()


def _other_version(site):
    metadata = site / "mdurl-0.1.2.dist-info" / "METADATA"
    metadata.write_text(metadata.read_text().replace("0.1.2", "0.1.3"))


def _missing(site):
    (site / "mdurl-0.1.2.dist-info").rename(site / "gone")


def _twice(site):
    info = site / "mdurl-0.1.1.dist-info"
    info.mkdir()
    (info / "METADATA").write_text("Metadata-Version: 2.4\nName: mdurl\nVersion: 0.1.1\n")


def _edited(site):
    (site / "mdurl" / "__init__.py").write_text("changed\n")


def _deleted(site):
    (site / "mdurl" / "data" / "table.txt").unlink()


def _unhashed(site):
    record = site / "mdurl-0.1.2.dist-info" / "RECORD"
    record.write_text(record.read_text() + "mdurl/extra.py,,\n")


def _editable(site):
    (site / "mdurl-0.1.2.dist-info" / "RECORD").write_text("_editable_impl_mdurl.pth,,\n")


def _without_record(site):
    (site / "mdurl-0.1.2.dist-info" / "RECORD").unlink()


def _climbing(site):
    (site.parent / "secret").write_bytes(b"x")
    digest = base64.urlsafe_b64encode(hashlib.sha256(b"x").digest()).rstrip(b"=").decode()
    record = site / "mdurl-0.1.2.dist-info" / "RECORD"
    record.write_text(record.read_text() + f"mdurl/../../secret,sha256={digest},1\n")


@pytest.mark.parametrize("damage,reason", [
    (_other_version, "mdurl 0.1.2 must be installed exactly once"),
    (_missing, "mdurl 0.1.2 must be installed exactly once"),
    (_twice, "mdurl 0.1.2 must be installed exactly once"),
    (_edited, "a file of mdurl differs from its RECORD"),
    (_unhashed, "unexpected file in mdurl"),
    (_deleted, "unexpected file in mdurl"),
    (_climbing, "unexpected file in mdurl"),
    (_editable, "mdurl has no installed files on record"),
    (_without_record, "mdurl has no installed files on record"),
])
def test_a_dependency_that_is_not_the_locked_one_intact_installs_nothing(wheel, site, tmp_path, damage, reason):
    damage(site)
    with pytest.raises(ValueError, match=reason):
        t1_wheel.prepare(wheel(), tmp_path / "product")
    assert not (tmp_path / "product").exists()


@pytest.mark.skipif(os.name != "posix", reason="links need no privilege on POSIX")
@pytest.mark.parametrize("linked", ["mdurl/__init__.py", "mdurl/data", "mdurl"])
def test_a_linked_dependency_installs_nothing_even_with_the_right_bytes(wheel, site, tmp_path, linked):
    moved = tmp_path / "moved"
    (site / linked).rename(moved)
    (site / linked).symlink_to(moved)
    with pytest.raises(ValueError, match="unexpected file in mdurl"):
        t1_wheel.prepare(wheel(), tmp_path / "product")
    assert not (tmp_path / "product").exists()


def test_an_existing_target_is_refused_and_kept(wheel, site, tmp_path):
    target = tmp_path / "product"
    target.mkdir()
    (target / "mine.txt").write_text("keep")
    with pytest.raises(FileExistsError):
        t1_wheel.prepare(wheel(), target)
    assert _files(target) == {"mine.txt"}


@pytest.mark.skipif(os.name != "posix", reason="links need no privilege on POSIX")
def test_a_link_in_place_of_the_target_is_refused(wheel, site, tmp_path):
    target = tmp_path / "product"
    target.symlink_to(tmp_path / "elsewhere")
    with pytest.raises(FileExistsError):
        t1_wheel.prepare(wheel(), target)
    assert not (tmp_path / "elsewhere").exists()


def test_a_failed_write_leaves_no_partial_installation(wheel, site, tmp_path, monkeypatch):
    real, target = os.fdopen, tmp_path / "product"

    def full(descriptor, *args, **kwargs):
        if (target / "engmem/__init__.py").exists() and (target / "yaml").exists():
            os.close(descriptor)
            raise OSError("disk full")
        return real(descriptor, *args, **kwargs)

    path = wheel()
    monkeypatch.setattr(os, "fdopen", full)
    with pytest.raises(OSError, match="disk full"):
        t1_wheel.prepare(path, target)
    assert not target.exists()


def test_only_an_isolated_environment_supplies_the_dependencies(monkeypatch):
    monkeypatch.setattr(sys, "prefix", sys.base_prefix)
    with pytest.raises(ValueError, match="virtual environment"):
        t1_wheel._site()


def test_the_installed_packages_run_without_the_environment_or_the_checkout(wheel, tmp_path):
    target = tmp_path / "product"
    t1_wheel.prepare(wheel(), target)
    code = """
import json, sys
sys.path.insert(0, sys.argv[1])
import engmem, markdown_it, mdurl, yaml
yaml.safe_load("a: 1")
markdown_it.MarkdownIt().parse("[a](b)")
found = [m.__file__ for m in list(sys.modules.values()) if getattr(m, "__file__", None)]
print(json.dumps([engmem.__version__, [engmem.__file__, markdown_it.__file__, mdurl.__file__, yaml.__file__], found]))
"""
    done = subprocess.run([sys.executable, "-I", "-S", "-B", "-c", code, str(target)],
                          capture_output=True, text=True, timeout=60, cwd=tmp_path)
    assert done.returncode == 0, done.stderr
    version, packages, found = json.loads(done.stdout)
    assert version == "0.6.0"
    assert all(Path(path).is_relative_to(target) for path in packages)
    assert not [path for path in found if Path(path).is_relative_to(REPO_ROOT)]
    assert not list(target.rglob("*.pyc"))

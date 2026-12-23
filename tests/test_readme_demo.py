"""Keep the README example reproducible without a configured agent or personal store."""

import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET


ROOT = Path(__file__).resolve().parents[1]


def test_demo_finds_the_replacement_and_leaves_the_users_files_alone(tmp_path):
    store = tmp_path / "personal"
    sessions = store / "sessions"
    sessions.mkdir(parents=True)
    note = sessions / "private-order.md"
    note.write_text("Personal order request_id", encoding="utf-8")
    cache = tmp_path / "cache"

    result = subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "demo.py")],
        cwd=tmp_path,
        env={
            **os.environ,
            "ENGMEM_HOME": str(store),
            "XDG_CACHE_HOME": str(cache),
            "PYTHONPATH": str(ROOT / "src"),
        },
        capture_output=True, encoding="utf-8", check=True,
    )

    assert "private-order" not in result.stdout
    assert set(store.rglob("*")) == {sessions, note}
    assert not cache.exists()
    assert "order-attempts: superseded by order-retries" in result.stdout
    assert "cite as (Reuse Log prior-doc): order-retries@" in result.stdout
    assert "Generate a new request_id" not in result.stdout

    preview = ET.parse(ROOT / "docs" / "brand" / "engmem-retry.svg")
    for line in preview.findall(".//{http://www.w3.org/2000/svg}text"):
        if line.get("class") == "label":
            continue
        excerpt = "".join(line.itertext()).replace("$ ", "> ")
        assert excerpt in result.stdout

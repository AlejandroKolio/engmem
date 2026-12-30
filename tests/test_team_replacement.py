import pytest

from support import rpc
from support.search import run_search
from engmem.cli import main
from engmem.staging import version_of


def _note(name, repo, body="", status="active", intent=""):
    return (
        f"---\nid: {name}\ntitle: Order request_id retries\nstatus: {status}\n"
        "mode: daily\ndate: 2026-12-30\ntask_date: 2026-12-30\n"
        f"repos: [{repo}]\nentities: [OrderRequest]\ntags: [retry]\nrelated: []\n"
        f"{intent}---\n{body}"
    )


@pytest.mark.parametrize("channel", ["cli", "mcp"])
def test_storefront_to_orders_across_an_interrupted_save(store, capsys, channel):
    sessions = store / "sessions"
    old = sessions / "storefront-retry.md"
    old.write_text(_note(old.stem, "storefront", "Generate a new request_id per attempt."), encoding="utf-8")
    version = version_of(old.read_bytes())
    name = "orders-retry"
    decision = "Reuse the request_id per order. A lost response must not create another order."
    draft = _note(name, "orders", status="draft")
    content = _note(name, "orders", f"\n## Decision Log\n\n{decision}\n",
                    intent=f"supersedes: {old.stem}@{version}\n")

    def search(strict=False):
        if channel == "cli":
            flags = ["--strict-repo", "--repo", "storefront"] if strict else []
            code, out, err = run_search(store, old.stem, *flags, capsys=capsys)
            assert code == 0
            return out + err
        options = {"strict_repo": True, "repo": "storefront"} if strict else {}
        result, error = rpc.call(store, name="engmem_search", arguments={"query": old.stem, **options})
        assert not error
        return rpc.text(result)

    def call(tool, **args):
        result, error = rpc.call(store, name="engmem_" + tool, arguments=args)
        assert not error, result

    call("create_draft", id=name, content=draft)
    call("complete_draft", id=name, content=content, expected_version=version_of(draft.encode()))
    assert "replacement not finished" in search()
    assert name not in search(strict=True)
    call("mark_superseded", id=old.stem, superseded_by=name, expected_version=version)
    result = search()
    assert "replacement not finished" not in result
    assert name in result and decision in result
    assert name not in search(strict=True)
    assert main(["doctor", "--integrity", "--store", str(store)]) == 0
    assert len(list(sessions.glob("*.md"))) == 2

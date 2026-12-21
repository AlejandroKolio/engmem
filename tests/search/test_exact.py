import pytest

from support.docs import write_file

from engmem.scoring import Scope, matching_drafts, search
from engmem.spine import load_store


def _write(store, name, body, extra="", status="active"):
    write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\nstatus: {status}\ndate: 2026-01-01\ntitle: Lighthouse\n{extra}---\n\n{body}\n",
    )


@pytest.mark.parametrize("query, good, bad", [
    ("user_id", "x.user_id;", "my_user_id user id user_id_suffix UserId"),
    ("user", "user!", "user_id superuser username UserKey"),
    ("MQ", "MQ", "MessageQueue MqController"),
    ("cache cache", "Cache\n  CACHE", "cache"),
    ("queue delay", "Queue DELAY", "queue-delay delay queue"),
    ("срок оплаты", "СРОК\tоплаты", "срок оплатыа"),
    ("C++", "Ｃ++", "C#"),
    ("straße", "STRASSE", "strassen"),
    ("verified", "[Verified]", "unverified"),
    ("x.y", "x.y", "x y"),
    ("error 42", "## Error 42\nCheck", "## Error\n42"),
])
def test_literal_boundaries_and_warm_cache(store, query, good, bad):
    _write(store, "plan-a", good)
    _write(store, "plan-b", bad)
    docs = load_store(store / "sessions").docs
    for _ in range(2):
        result = search(docs, query, exact=True)
        assert [h.doc.id for h in result.hits] == ["plan-a"]
        assert not result.hits[0].weak and not result.ambiguous


def test_each_field_and_section_is_separate(store):
    _write(store, "plan-a", "## First\nnightly\n## Next\nwindow",
           "entities: [nightly, window]\ntags: [nightly, window]\n")
    _write(store, "plan-b", "nightly window", "entities: [nightly window]\n")
    _write(store, "plan-c", "nightly window\n## Other\nnightly window")
    _write(store, "plan-d", "unused", "tags: [nightly window]\n")
    docs = load_store(store / "sessions").docs
    hits = search(docs, "nightly window", exact=True).hits
    assert [h.doc.id for h in hits] == ["plan-b", "plan-c", "plan-d"]
    assert len(hits[1].section_hits) == 2
    assert hits[1].score == hits[2].score
    assert [h.doc.id for h in search(docs, "plan-b", exact=True).hits] == ["plan-b"]


def test_status_scope_and_draft_pass_use_exact_mode(store):
    _write(store, "plan-old", "Queue delay", "superseded_by: plan-new\n", "superseded")
    _write(store, "plan-new", "delay queue")
    _write(store, "plan-blue", "queue delay", "repos: [Blue]\n")
    _write(store, "plan-draft", "## Decision Log\nqueue delay", status="draft")
    _write(store, "plan-other", "## Decision Log\ndelay queue", status="draft")
    docs = load_store(store / "sessions").docs
    scope = Scope(unscoped=True)
    result = search(docs, "queue delay", scope, exact=True)
    assert not result.hits
    assert [n.successor.id for n in result.superseded_notes] == ["plan-new"]
    drafts = matching_drafts(docs, "queue delay", scope, published=result, exact=True)
    assert [d.id for d in drafts] == ["plan-draft"]

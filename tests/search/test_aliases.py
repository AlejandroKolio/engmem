import pytest

from support.docs import write_file

from engmem.scoring import Scope, matching_drafts, search
from engmem.spine import load_store


def _write(store, name, aliases, *, status="active", extra="", entities="[]"):
    write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\ntitle: Lighthouse\nstatus: {status}\ndate: 2026-01-01\n"
        f"task_date: 2026-01-01\ntags: []\nentities: {entities}\naliases: {aliases}\n"
        f"{extra}---\n\n## Decision Log\nUse a timer.\n",
    )


@pytest.mark.parametrize("alias,query,miss", [
    ("повторное списание", "как избежать ПОВТОРНОГО сбоя ПОВТОРНОЕ   списание", "списание повторное"),
    ("MQ", "ＭＱ", "MQ_client"),
    ("user_id", "x.user_id", "user id"),
    ("C++", "C++", "C#"),
    ("Straße", "STRASSE", "strassen"),
    ("retry window", "nightly retry window", "retry"),
    ("JobQueue", "JobQueue", "JQ"),
])
def test_match_an_entire_alias_in_one_direction_only(store, alias, query, miss):
    _write(store, "plan-a", f"['{alias}']")
    _write(store, "plan-b", "[]")
    docs = load_store(store / "sessions").docs
    assert [h.doc.id for h in search(docs, query).hits] == ["plan-a"]
    assert not search(docs, miss).hits
    assert not search(docs, query, exact=True).hits


def test_best_alias_once_without_stacking_or_reordering(store):
    _write(store, "plan-a", "[retry, retry window, RETRY WINDOW]")
    _write(store, "plan-b", "[retry window, retry]")
    _write(store, "plan-c", "[retry window]", entities="[retry window]")
    _write(store, "plan-d", "[]", entities="[retry window]")
    docs = load_store(store / "sessions").docs
    hits = search(docs, "retry window").hits
    assert [h.doc.id for h in hits] == ["plan-c", "plan-d", "plan-a", "plan-b"]
    assert hits[0].score == hits[1].score
    assert hits[2].score == hits[3].score == 2
    partial = {h.doc.id: h for h in search(docs, "retry window today").hits}
    assert partial["plan-a"].score == pytest.approx(4 / 3)
    assert partial["plan-a"].matched_fields["aliases"] == ["retry", "window"]


def test_collision_uses_only_active_in_scope_and_preserves_draft_pass(store):
    _write(store, "plan-a", "[MQ]", extra="repos: [North]\n")
    _write(store, "plan-b", "[mq]", extra="repos: [South]\n")
    _write(store, "plan-c", "[MQ]", status="draft")
    _write(store, "plan-d", "[MQ]", status="superseded",
           extra="repos: [North]\nsuperseded_by: plan-a\n")
    docs = load_store(store / "sessions").docs
    result = search(docs, "MQ")
    assert result.ambiguous and len(result.hits) == 2
    assert all(h.ambiguous and not h.weak for h in result.hits)
    assert [h.doc.id for h in result.superseded_notes] == ["plan-d"]
    assert [d.id for d in matching_drafts(docs, "MQ", published=result)] == ["plan-c"]
    scoped = search(docs, "MQ", Scope(repos=("North",)))
    assert not scoped.ambiguous and not scoped.hits[0].ambiguous
    assert all(h.weak for h in search(docs, "MQ unrelated topic").hits)


def test_explicit_alias_survives_existing_entity_cluster_filter(store):
    for name, entity in (("plan-a", "MessageQueue"), ("plan-b", "MessageQueue"),
                         ("plan-c", "MeterQuota")):
        _write(store, name, "[MQ]", entities=f"[MQ, {entity}]")
    result = search(load_store(store / "sessions").docs, "MQ")
    assert result.ambiguous
    assert [h.doc.id for h in result.hits] == ["plan-a", "plan-b", "plan-c"]


def test_yaml_scalars_are_not_silently_stringified(store):
    _write(store, "plan-a", "[on, no, 123, null, {}, ' ', '!!!', 'ok', '42']")
    result = load_store(store / "sessions")
    assert not result.errors and result.docs[0].spine_complete
    assert any("aliases" in problem.message for problem in result.warnings)
    for query in ("true", "false", "123", "none"):
        assert not search(result.docs, query).hits
    for query in ("ok", "42"):
        assert not search(result.docs, query).hits[0].weak

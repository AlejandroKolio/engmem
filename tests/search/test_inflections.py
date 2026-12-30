import pytest

from support.docs import write_file

from engmem.scoring import Scope, search
from engmem.spine import load_store


def _write(store, body, name="signal-one", title="Beacon", extra=""):
    write_file(
        store / "sessions", f"{name}.md",
        f"---\nid: {name}\ntitle: {title}\nstatus: active\n{extra}---\n\n{body}\n",
    )
    return load_store(store / "sessions").docs


@pytest.mark.parametrize("query,text", [
    ("повторная обработка", "повторной обработки"),
    ("обработки", "обработка"),
    ("поток", "потоки"),
    ("потоки", "поток"),
    ("ключ", "ключи"),
    ("ключи", "ключ"),
    ("заказ", "заказа"),
    ("заказом", "заказ"),
    ("повторное списание", "повторного списания"),
    ("обработкой", "обработка"),
    ("заказов", "заказ"),
    ("списание", "списания"),
    ("retry", "retries"),
    ("retries", "Retry"),
    ("policies", "policy"),
    ("messages", "message"),
    ("status", "statuses"),
    ("delivery policies", "deliveries policy"),
])
def test_word_forms_return_weak_evidence_in_both_cache_states(store, query, text):
    docs = _write(store, f"Details: {text}.")
    for _ in range(2):
        hit, = search(docs, query).hits
        assert hit.weak and hit.strength.word_forms == text
        assert hit.section_hits and hit.score == 1
        assert not search(docs, query, exact=True).hits


@pytest.mark.parametrize("query,text", [
    ("поток", "потокы"), ("ошибка", "ошибк"),
    ("statuses", "statuse"), ("processes", "processe"),
    ("retry", "retrying"), ("retry", "RetriesPolicy"), ("retry", "RETRIES"),
    ("retry", "retries_count"), ("retry", "retries42"), ("retry", "max.retries"),
    ("retry", "max-retries"), ("status", "statu"), ("заказ", "заказчик"),
    ("повторная обработка", "обработки повторной"),
    ("повторная обработка", "повторной другой обработки"),
    ("повторная обработка", "## Повторной\nобработки"),
    ("повторная обработка", "повторной\n## Next\nобработки"),
    ("RETRY", "retries"), ("RetryCount", "retrycounts"),
    ("retry_count", "retries counts"), ("API", "apis"), ("ID", "ids"),
])
def test_no_invented_matches(store, query, text):
    assert not search(_write(store, text), query).hits


def test_a_direct_hit_prevents_fallback(store):
    _write(store, "Retries")
    docs = _write(store, "Retry", "signal-two")
    assert [h.doc.id for h in search(docs, "retry").hits] == ["signal-two"]


def test_index_fields_and_sections_are_searched_separately(store):
    _write(store, "Text", "signal-title", title="Retries")
    _write(store, "Text", "signal-alias", extra="aliases: [retries]\n")
    _write(store, "## Retries\nText", "signal-heading")
    docs = _write(store, "Text", "signal-retries", extra="entities: [retries]\ntags: [retries]\n")
    assert {h.doc.id for h in search(docs, "retry").hits} == {
        "signal-title", "signal-alias", "signal-heading",
    }

def test_a_filename_is_not_a_title_for_word_forms(store):
    write_file(store / "sessions", "retries.md", "Details.")
    docs = load_store(store / "sessions").docs
    assert not search(docs, "retry").hits


@pytest.mark.parametrize("title", ["retries\u0301abc", "e\u0301retries"])
def test_marks_are_part_of_the_word(store, title):
    assert not search(_write(store, "Details", title=title), "retry").hits


def test_b15_a_weak_partial_match_does_not_hide_the_whole_phrase(store):
    _write(store, "Защита от повторной обработки платежей")
    docs = _write(store, "Обработка изображений", "signal-two")
    for _ in range(2):
        hits = search(docs, "повторная обработка").hits
        assert [h.doc.id for h in hits] == ["signal-one", "signal-two"]
        assert hits[0].strength.word_forms == "повторной обработки"
        assert all(h.weak for h in hits)
    assert not search(docs, "повторная обработка", exact=True).hits


def test_b15_a_record_found_both_ways_appears_once(store):
    docs = _write(store, "Обработка идёт. Защита от повторной обработки платежей")
    hit, = search(docs, "повторная обработка").hits
    assert hit.strength.word_forms == "повторной обработки" and hit.section_hits


def test_b15_a_reliable_hit_still_prevents_the_second_pass(store):
    _write(store, "Защита от повторной обработки платежей")
    docs = _write(store, "Повторная обработка запрещена", "signal-two")
    assert [h.doc.id for h in search(docs, "повторная обработка").hits] == ["signal-two"]


def test_b15_one_weak_redirect_does_not_hide_the_phrase(store):
    _write(store, "Защита от повторной обработки платежей")
    _write(store, "Lamp.", "signal-new")
    write_file(store / "sessions", "signal-old.md", (
        "---\nid: signal-old\ntitle: Lamp\nstatus: superseded\nsuperseded_by: signal-new\n---\n\n"
        "Обработка изображений\n"
    ))
    outcome = search(load_store(store / "sessions").docs, "повторная обработка")
    assert outcome.hits[0].doc.id == "signal-one"
    assert [note.doc.id for note in outcome.superseded_notes] == ["signal-old"]


def test_b15_the_phrase_must_be_in_scope(store):
    _write(store, "Защита от повторной обработки", extra="repos: [beacon]\n")
    docs = _write(store, "Обработка изображений", "signal-two", extra="repos: [harbor]\n")
    hits = search(docs, "повторная обработка", Scope(repos=("harbor",))).hits
    assert [h.doc.id for h in hits] == ["signal-two"]

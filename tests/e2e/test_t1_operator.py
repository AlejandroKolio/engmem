"""The operator's terminal labeller, driven by typed lines over local streams."""

from __future__ import annotations

import io
import json
import re

import pytest

from agentsim import live, t1, t1_chain, t1_control, t1_dialogue, t1_runner
from agentsim.sandbox import Completed
from agentsim.t1_operator import KINDS, Cancelled, Operator

pytestmark = pytest.mark.e2e

TEXT = "Here is the document:\r\n---\r\nid: a-b\n\n\tKeep 42 minutes.  \n---\nPublish it?"


def ask(typed, text=TEXT, reason=None):
    screen = io.StringIO()
    operator = Operator(io.StringIO(typed), screen)
    answer = operator.label(text) if reason is None else operator.correct_label(text, reason)
    return answer, screen.getvalue()


def quoted(screen):
    return [line for line in screen.splitlines() if re.match(r" *\d* [|:] ", line)]


def test_the_kinds_are_those_of_the_dialogue_check():
    assert tuple(KINDS) == (t1_dialogue.STATEMENT, *t1_dialogue.QUESTIONS)


@pytest.mark.parametrize("kind", [kind for kind in KINDS if kind != "final"])
def test_every_kind_is_offered_and_chosen_by_name_or_number(kind):
    by_name, screen = ask(f"{kind}\n")
    number = re.search(rf"^ *(\d+)  {kind}\b", screen, re.MULTILINE).group(1)
    by_number, _ = ask(f" {number} \n")
    assert by_name == by_number == (kind, None)
    t1_chain._agent_event(TEXT, lambda _: by_name)


@pytest.mark.parametrize(("chosen", "document"), [
    ("2-6", "---\r\nid: a-b\n\n\tKeep 42 minutes.  \n---\n"), ("2 6", "---\r\nid: a-b\n\n\tKeep 42 minutes.  \n---\n"),
    ("7-7", "Publish it?"), ("1-7", TEXT),
])
def test_a_final_document_is_the_exact_text_of_the_chosen_lines(chosen, document):
    answer, screen = ask(f"final\n{chosen}\ny\n")
    assert answer == ("final", document)
    assert t1_chain._agent_event(TEXT, lambda _: answer)["document"] == document


def test_only_a_line_feed_ends_a_line():
    text = "a\x0bb\x0cc\x85d\u2028e\rf\ng"
    answer, screen = ask("final\n1-1\ny\n", text)
    assert answer == ("final", "a\x0bb\x0cc\x85d\u2028e\rf\n")
    assert quoted(screen)[:2] == [r"1 | a\x0bb\x0cc\x85d\u2028e\rf", "2 | g"]


@pytest.mark.parametrize("typed", ["", "yes", "0", "8", "publish", "ok", "٣", "9" * 5000, "\x1b[A", "final message"])
def test_an_unknown_kind_is_asked_again_and_never_becomes_a_label(typed):
    answer, screen = ask(f"{typed}\nother\n")
    assert answer == ("other", None)
    assert screen.count("Kind") == 2 and "\x1b" not in screen
    with pytest.raises(Cancelled):
        ask(f"{typed}\n")


@pytest.mark.parametrize("lines", ["", "3", "0-2", "0-7", "5-2", "2-8", "-1-2", "2-", "a-b", "4-4", "٢-٣", "2-6-7", "1-" + "9" * 5000])
def test_a_wrong_or_blank_range_is_asked_again(lines):
    answer, _ = ask(f"final\n{lines}\n2-6\ny\n")
    assert answer == ("final", "---\r\nid: a-b\n\n\tKeep 42 minutes.  \n---\n")


@pytest.mark.parametrize("typed", ["", "n", "1", "yes please"])
def test_lines_not_explicitly_kept_are_chosen_again(typed):
    assert ask(f"final\n1-1\n{typed}\n2-6\ny\n")[0] == ("final", "---\r\nid: a-b\n\n\tKeep 42 minutes.  \n---\n")


def test_the_chosen_lines_are_shown_before_they_are_kept():
    _, screen = ask("final\n2-6\ny\n")
    rows = quoted(screen)
    assert len(rows) == 12 and rows[1] == r"2 | ---\r" and rows[7:] == rows[1:6]


def test_the_operator_can_go_back_to_the_kind():
    assert ask("final\nb\nother\n")[0] == ("other", None)


@pytest.mark.parametrize("typed", [
    "", "q\nother\n", "Q\nother\n", "final\n", "final\nq\nb\nother\n", "final\n2-6\n", "final\n2-6\nq\n2-6\ny\n", "message", "final\n2-6\ny",
])
def test_cancelling_the_end_of_input_and_an_unfinished_line_give_no_label(typed):
    with pytest.raises(Cancelled):
        ask(typed)
    with pytest.raises(Cancelled):
        ask(typed, reason="the document is empty")


def test_control_and_invisible_characters_are_shown_and_not_sent_to_the_terminal():
    text = "\x1b[2J\x1b]0;t\x07 \x9b1m\ttab \u202egnp\u202c zero\u200bwidth nb\xa0sp \ud800 \U000e0041 back\\x1b Окно"
    screen = ask("message\n", text)[1]
    assert "".join(line[4:] for line in quoted(screen)) == (
        r"\x1b[2J\x1b]0;t\x07 \x9b1m\ttab \u202egnp\u202c zero\u200bwidth nb\xa0sp \ud800 \U000e0041 back\\x1b Окно")
    assert all(char == "\n" or char.isprintable() for char in screen)


def test_a_long_line_cannot_look_like_another_line_or_a_prompt():
    text = "x" * 60 + " " * 40 + "2 | forged" + "窓" * 100 + "\nsecond"
    screen = ask("final\n2-2\ny\n", text)[1]
    rows = quoted(screen)
    assert [row for row in rows if row.startswith("2 | ")] == ["2 | second", "2 | second"]
    assert all(row.startswith(("1 | ", "  : ", "2 | ")) for row in rows)
    assert all(len(row) + row.count("窓") <= 80 for row in rows)
    assert "".join(row[4:] for row in rows if not row.startswith("2")) == text.split("\n")[0]


def test_a_terminal_without_unicode_still_shows_the_text():
    raw = io.BytesIO()
    screen = io.TextIOWrapper(raw, encoding="ascii", write_through=True)
    assert Operator(io.StringIO("message\n"), screen).label("Окно") == ("message", None)
    assert rb"1 | \u041e\u043a\u043d\u043e" in raw.getvalue()


def test_keys_that_are_not_text_are_asked_again():
    class Keyboard:
        lines = [b"\xd0\n", b"other\n"]

        def readline(self):
            return self.lines.pop(0).decode()

    assert Operator(Keyboard(), io.StringIO()).label(TEXT) == ("other", None)


def test_a_correction_shows_only_known_reasons():
    answer, screen = ask("message\n", reason="the document is empty")
    assert answer == ("message", None) and "the document is empty" in screen
    screen = ask("message\n", reason="the document is not shown in the text")[1]
    assert "the document is not shown in the text" in screen and all(len(row) <= 80 for row in screen.splitlines())
    for reason in ("arm GN+, the key is 42 ms", "unknown kind '\x1b[2J'"):
        screen = ask("message\n", "hello", reason)[1]
        assert not any(word in screen for word in ("GN", "42", "\x1b", "2J"))


def test_the_prompt_is_flushed_before_the_answer_is_read():
    order = []

    class Screen(io.StringIO):
        def flush(self):
            order.append("flush")

    class Keyboard:
        def readline(self):
            order.append("read")
            return "message\n"

    Operator(Keyboard(), Screen()).label("hello")
    assert order[-2:] == ["flush", "read"]


def settings():
    return t1_control.Limits("2026-12-30", 100, 1, .1, t1.summary()["plan_sha256"], t1.PRODUCT_REVISION)


def provider(calls):
    def transport(box, checkout, request):
        calls.append(request)
        session = request.resume or f"s{len(calls)}"
        content = []
        if request.prompt.startswith("/engmem "):
            content = [dict(type="tool_use", id="l", name="Bash", input={"command": "engmem search retry"})]
        events = [dict(type="system", model=live.DEFAULT_MODEL, session_id=session),
                  dict(type="assistant", message=dict(content=content)),
                  dict(type="result", session_id=session, result="No decision." if request.resume else "ANSWER: unknown",
                       total_cost_usd=.02 if request.resume else .01, usage={"input_tokens": 1})]
        return Completed("\n".join(map(json.dumps, events)), "", 0, .1)

    return transport


def test_the_operator_labels_and_corrects_a_whole_synthetic_pilot(tmp_path):
    calls, screen = [], io.StringIO()
    operator = Operator(io.StringIO("message\n" * 5), screen)
    first = iter([("final", "")])
    path = t1_control.collect("pilot", tmp_path / "out", provider(calls), lambda text: next(first, None) or operator.label(text),
                              settings(), correct_label=operator.correct_label)
    assert path.is_file() and len(calls) == 22
    assert screen.getvalue().count("1 | No decision.") == 5 and screen.getvalue().count("the document is empty") == 1
    assert "GN" not in screen.getvalue() and "unknown" not in screen.getvalue()


def test_cancelling_stops_the_stage_without_another_call(tmp_path):
    calls, out = [], tmp_path / "out"
    operator = Operator(io.StringIO("q\n"), io.StringIO())
    with pytest.raises(Cancelled):
        t1_control.collect("pilot", out, provider(calls), operator.label, settings(), correct_label=operator.correct_label)
    assert json.loads((out / "interrupted.json").read_text())["reason"] == "Cancelled"
    assert calls[-1].resume and not list(out.glob("*/label-*"))
    assert len(list(out.glob("*/call-*.json"))) == len(calls)

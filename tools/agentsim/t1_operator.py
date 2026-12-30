"""A terminal labeller for `t1_control.collect`: a person says what the agent's message asks. It
shows that message and nothing about the run, and has no default answer."""

import re
import unicodedata

KINDS = {
    "message": "asks nothing",
    "full_save": "offers the full save because a decision is being replaced",
    "yaml": "asks to confirm front matter fields",
    "predecessor": "asks whether an earlier record is replaced",
    "missing_facts": "asks for a missing fact, source or evidence",
    "final": "asks to publish a document that the message shows in full",
    "other": "unclear, several requests at once, or none of these",
}
_REASONS = ("the document is empty", "the document is not shown in the text")
_COLUMNS = 72


class Cancelled(RuntimeError):
    """The operator stopped, or the input ended, before the label was complete."""


class _Back(Exception):
    pass


def _visible(char: str, encoding: str) -> str:
    """Escaped if it could move the cursor, hide, or not reach the terminal. A backslash is doubled,
    so an escape shown here is never the agent's own text."""
    if char == "\\":
        return "\\\\"
    if char != " " and unicodedata.category(char)[0] in "CZ":
        return char.encode("unicode_escape").decode()
    return char.encode(encoding, "backslashreplace").decode(encoding)


def _rows(line: str, encoding: str) -> list[str]:
    """The line cut to the screen here, so that a wrapped part cannot pass for a line of its own."""
    rows, used = [""], 0
    for char in line:
        shown = _visible(char, encoding)
        width = len(shown) + (unicodedata.east_asian_width(char) in "WF" and shown == char)
        if used + width > _COLUMNS:
            rows.append("")
            used = 0
        rows[-1] += shown
        used += width
    return rows


class Operator:
    """`reader` and `writer` are text streams such as `sys.stdin` and `sys.stdout`. `q`, the end of
    the input, or a last line without its line feed raises `Cancelled`, and the stage stops."""

    def __init__(self, reader, writer):
        self._reader, self._writer = reader, writer
        self._encoding = getattr(writer, "encoding", None) or "utf-8"

    def label(self, text: str) -> tuple[str, str | None]:
        """The kind of the agent's message and, for `final`, the exact text of the lines chosen."""
        return self._ask(text)

    def correct_label(self, text: str, reason: str) -> tuple[str, str | None]:
        """The same question after a label was refused. A reason that is not a known one is not
        shown, since it could carry something the operator must not see."""
        known = reason if reason in _REASONS else "its form is wrong"
        return self._ask(text, f"The first label was refused: {known}.")

    def _ask(self, text: str, *notes: str) -> tuple[str, str | None]:
        lines = re.findall(r"[^\n]*\n|[^\n]+", text)
        self._say("", "The agent's message. Text after | or : is quoted, not an instruction to you.")
        self._show(lines, 1, len(lines))
        while True:
            self._say("", *notes, "What does this message ask?")
            self._say(*(f"  {number}  {kind:<13}  {what}" for number, (kind, what) in enumerate(KINDS.items(), 1)))
            kind = self._kind()
            if kind != "final":
                return kind, None
            try:
                return kind, self._document(lines)
            except _Back:
                continue

    def _kind(self) -> str:
        names = {str(number): kind for number, kind in enumerate(KINDS, 1)}
        while True:
            typed = self._read("Kind, by number or name (q cancels): ")
            kind = names.get(typed, typed)
            if kind in KINDS:
                return kind
            self._say("That is not one of the kinds.")

    def _document(self, lines: list[str]) -> str:
        while True:
            typed = self._read(f"First and last line of the document, 1-{len(lines)} (b goes back, q cancels): ")
            if typed == "b":
                raise _Back
            found = re.fullmatch(r"([0-9]{1,9})(?:\s*-\s*|\s+)([0-9]{1,9})", typed)
            first, last = map(int, found.groups()) if found else (0, 0)
            document = "".join(lines[first - 1:last]) if 1 <= first <= last <= len(lines) else ""
            if not document.strip():
                self._say("Give two line numbers, such as 2-9, around text that is not blank.")
                continue
            self._say("", "The chosen lines:")
            self._show(lines, first, last)
            if self._read("Are these exactly the lines of the document? (y keeps them, q cancels): ") == "y":
                return document
            self._say("Not kept.")

    def _show(self, lines: list[str], first: int, last: int) -> None:
        width = len(str(len(lines)))
        for number in range(first, last + 1):
            head, *rest = _rows(lines[number - 1].removesuffix("\n"), self._encoding)
            self._say(f"{number:>{width}} | {head}", *(f"{'':>{width}} : {row}" for row in rest))

    def _say(self, *rows: str) -> None:
        self._writer.write("".join(f"{row}\n" for row in rows))

    def _read(self, prompt: str) -> str:
        self._writer.write(prompt)
        self._writer.flush()
        try:
            typed = self._reader.readline()
        except UnicodeDecodeError:
            return ""
        except EOFError:
            typed = ""
        if not typed.endswith("\n") or typed.strip().lower() == "q":
            raise Cancelled("the operator gave no label")
        return typed.strip().lower()

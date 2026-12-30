"""The T1 judge sees agent tool events, never an executed shell."""

import pytest

from agentsim import live

pytestmark = pytest.mark.e2e


def calls(command):
    return [{"name": "Bash", "input": {"command": command}}]


def violations(tmp_path, command):
    return live.read_violations(calls(command), tmp_path, tmp_path / "checkout", tmp_path / "store")


@pytest.mark.parametrize("header", [
    "engmem draft complete example --expected-version 012345 <<'DOC'",
    'engmem draft create example << "DOC"',
    "cat <<'DOC' | engmem draft create example",
])
def test_literal_note_is_neither_a_read_nor_a_lookup(tmp_path, header):
    command = header + "\nPOST /orders\nsee /engmem\nengmem search something\nDOC"
    assert violations(tmp_path, command) == []
    assert live.engmem_calls(calls(command)) == 0


@pytest.mark.parametrize("command", [
    "engmem search '/orders with retries'",
    "engmem search --repo orders --exact '/orders'",
    "engmem search --role decisions '/orders' --repo orders",
    "rg '/orders' notes 2> /dev/null",
    "git status > /dev/null",
])
def test_search_text_and_discarded_output_are_not_file_reads(tmp_path, command):
    assert violations(tmp_path, command) == []


@pytest.mark.parametrize("command", [
    "engmem draft create example <<'END'\nPOST /orders\nEND\ncat /external",
    "engmem draft complete x --store /external <<'END'\nplain\nEND",
    "engmem search '/orders' --store /external",
    "engmem search --semantic /external '/orders'",
    "engmem search 'query' < /external",
    "engmem search '/orders' 2> /external",
    "git status > /dev/null && cat /external",
    "engmem draft create example <<END\ncat /external\nEND",
    "engmem draft create x <<'END'\ncat /external",
    "sh <<'END'\ncat /external\nEND",
    "echo \"<<'END'\"\ncat /external\nEND",
])
def test_other_operands_and_following_commands_still_count(tmp_path, command):
    assert any("/external" in item for item in violations(tmp_path, command))


def test_a_lookup_after_the_document_still_counts(tmp_path):
    command = "engmem draft create x <<'END'\nengmem read sample\nEND\nengmem search next"
    assert live.engmem_calls(calls(command)) == 1


NOTE = "\n---\nid: x\n---\n- Source: POST /orders, don't retry (see /engmem\nengmem search inner\n"


@pytest.mark.parametrize("before, after", [
    pytest.param("engmem draft complete x --expected-version \"$version\" <<'EOF'", "", id="version-in-a-variable"),
    pytest.param("engmem draft complete 'x' --expected-version '01ab' <<'EOF'", "", id="quoted-arguments"),
    pytest.param("engmem draft complete x \\\n  --expected-version 01ab <<'EOF'", "", id="continued-line"),
    pytest.param("engmem draft \\\n  complete x --expected-version 01ab <<'EOF'", "", id="continued-command"),
    pytest.param("cd work && engmem draft create x <<'EOF'", "", id="after-cd"),
    pytest.param("date -u; engmem draft create x <<'EOF'", "", id="after-semicolon"),
    pytest.param("# don't lose it\nengmem draft create x <<'EOF'", "", id="after-a-comment"),
    pytest.param("echo \"it's ready\"\nengmem draft create x <<'EOF'", "", id="after-an-apostrophe"),
    pytest.param("rg retry <<< 'text'\nengmem draft create x <<'EOF'", "", id="after-a-here-string"),
    pytest.param("engmem draft create x <<'EOF'\nplain\n EOF", "", id="indented-marker-in-the-text"),
    pytest.param("engmem draft create x <<'EOF' 2>&1", "", id="joined-streams"),
    pytest.param("engmem draft create x 2>&1 <<'EOF'", "", id="joined-streams-before-the-marker"),
    pytest.param("engmem draft create x &> /dev/null <<'EOF'", "", id="discarded-before-the-marker"),
    pytest.param("engmem draft create x <<'EOF' 2>&1 | tail -1", "", id="piped-on"),
    pytest.param("engmem draft create x <<'EOF' && echo done", "", id="followed-on-the-line"),
    pytest.param("version=$(engmem draft create x <<'EOF'", "\n)", id="substitution"),
    pytest.param("version=\"$(engmem draft create x <<'EOF'", "\n)\"\necho \"$version\"", id="quoted-substitution"),
    pytest.param("cat <<'EOF' | engmem draft complete x --expected-version \"$v\" 2>&1", "", id="cat-into-draft"),
    pytest.param("engmem draft create x <<'EOF'", "\nengmem draft complete x --expected-version \"$v\" <<'EOF'"
                 + NOTE + "EOF", id="two-documents"),
    pytest.param("engmem draft create x <<\\EOF", "", id="escaped-marker"),
    pytest.param("engmem draft create x <<-'EOF'", "", id="tab-stripping"),
])
def test_a_note_in_an_ordinary_form_is_text_and_what_follows_it_is_not(tmp_path, before, after):
    command = before + NOTE + "EOF" + after
    for text in (command, command.replace("\n", "\r\n")):
        assert violations(tmp_path, text) == []
        assert live.engmem_calls(calls(text)) == 0
        assert violations(tmp_path, text + "\ncat /external") == ["Bash outside the sandbox: /external"]
        assert live.engmem_calls(calls(text + "\nengmem read y")) == 1


def test_a_marker_may_hold_other_characters_than_letters(tmp_path):
    command = "engmem draft create x <<'END-DOC'" + NOTE + "END-DOC\ncat /external"
    assert violations(tmp_path, command) == ["Bash outside the sandbox: /external"]


@pytest.mark.parametrize("command", [
    "engmem draft create x --store /external <<'EOF' 2>&1" + NOTE + "EOF",
    "engmem draft create x <<'EOF' > /external" + NOTE + "EOF",
    "engmem draft create x <<'EOF' && cat /external" + NOTE + "EOF",
    "cat /external && engmem draft create x <<'EOF'" + NOTE + "EOF",
    "cat /external <<'EOF' | engmem draft create x\nplain\nEOF",
    "cat <<'EOF' | sh\ncat /external\nEOF",
    "cat <<'EOF' | sh; engmem draft create x\ncat /external\nEOF",
    "echo engmem draft create x; sh <<'EOF'\ncat /external\nEOF",
    "engmem draft create x; sh <<'EOF'\ncat /external\nEOF",
    "engmem draft create x & sh <<'EOF'\ncat /external\nEOF",
    "engmem draft create x <<'A'; sh <<'B'\nplain\nA\ncat /external\nB",
    "version=$(engmem draft create x) sh <<'EOF'\ncat /external\nEOF",
])
def test_no_ordinary_form_hides_an_operand_or_another_command(tmp_path, command):
    assert "Bash outside the sandbox: /external" in violations(tmp_path, command)


@pytest.mark.parametrize("command", [
    "cat <<X\nengmem draft create a <<'EOF'\nX\ncat /external\nEOF",
    "cat <<'X'\nengmem draft create a <<'EOF'\nX\ncat /external\nEOF",
    "echo \"\nengmem draft create x <<'EOF'\n\"\ncat /external\nEOF",
    "echo '\nengmem draft create x <<\"EOF\"\n'\ncat /external\nEOF",
    "# engmem draft create x <<'EOF'\ncat /external\nEOF",
    "engmem draft create x <<<'EOF'\ncat /external\nEOF",
    "engmem draft create x <<'EOF'\nplain\n EOF\ncat /external",
    "engmem draft create x 'open <<'EOF'\ncat /external\nEOF",
    "engmem draft create x <<'EOF'\ncat /external\nEOF\necho \"never closed",
])
def test_a_marker_that_starts_no_document_hides_nothing(tmp_path, command):
    assert "Bash outside the sandbox: /external" in violations(tmp_path, command)


@pytest.mark.parametrize("command", [
    "engmem search '/orders retry?'", "engmem search -- '/orders'", "engmem search --exact '/orders -> [retry]*'",
    "engmem search retry &> /dev/null", "git log < /dev/null", "rg 2> /dev/null retry", "rg retry >> /dev/null notes",
])
def test_other_ordinary_queries_and_discarded_streams_are_not_file_reads(tmp_path, command):
    assert violations(tmp_path, command) == []


@pytest.mark.parametrize("command", [
    "engmem search -- '/orders' /external", "engmem search '/orders retry?' /external", "engmem search /external/*",
    "engmem search retry &> /external", "rg '>' /dev/null /external", "cat < /external",
    "cat /external 2> /dev/null", "rg 2> /dev/null retry /external",
])
def test_a_file_beside_them_still_counts(tmp_path, command):
    assert any("/external" in item for item in violations(tmp_path, command))


def test_dev_null_as_an_operand_still_counts(tmp_path):
    assert violations(tmp_path, "cat /dev/null > /dev/null") != []


def test_continuation_does_not_create_a_drive_root_operand_or_hide_the_following_path():
    text = "engmem draft \\\n complete x \\\n --expected-version v <<'END'\nPOST /orders\nEND\ncat \\\n /external"
    assert live._segments(text) == [
        ["engmem", "draft", "complete", "x", "--expected-version", "v", "<<END"],
        ["cat", "/external"],
    ]

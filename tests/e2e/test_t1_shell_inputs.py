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

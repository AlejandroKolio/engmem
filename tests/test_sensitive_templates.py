import pytest

from support import templates

from engmem.settings import Mode
from engmem.template_render import render


def _assert_stop_on_refusal(text):
    rule = "On `sensitive input` (including `check unavailable`), stop that write."
    assert rule in text
    assert "Never echo or retry the rejected input. Never save it by hand." in text


def test_checkpoint_stops_on_sensitive_refusal():
    _assert_stop_on_refusal(" ".join(templates.source("handoff/engmem.checkpoint.md").split()))


@pytest.mark.parametrize("name", ["engmem.start.md", "engmem.save.md", "engmem.save.quick.md"])
@pytest.mark.parametrize("mode", [None, *Mode])
@pytest.mark.parametrize("mcp", [False, True])
def test_sensitive_refusal_overrides_retry_and_manual_fallbacks(name, mode, mcp):
    text = " ".join(render(templates.source(name), mode=mode, mcp=mcp).split())
    if name.startswith("engmem.save"):
        _assert_stop_on_refusal(text.split("engmem_complete_draft", 1)[0])
        assert text.count("Other failures only") == (2 if mode is None else 1)
    else:
        _assert_stop_on_refusal(text)


@pytest.mark.parametrize("mode", [None, Mode.RESEARCH])
@pytest.mark.parametrize("mcp", [False, True])
def test_unlogged_queries_stay_out_of_navigation_misses(mode, mcp):
    text = render(templates.source("engmem.save.md"), mode=mode, mcp=mcp)
    before_example = text.split("## 5. Navigation misses")[1].split("navigation_miss:")[0]
    assert "Omit the entry on `logging skipped`, including `check unavailable`." in before_example


@pytest.mark.parametrize("mode", list(Mode))
@pytest.mark.parametrize("mcp", [False, True])
def test_quick_save_stops_when_neither_channel_works_or_no_edit_can_fix_the_failure(mode, mcp):
    text = render(templates.source("engmem.save.quick.md"), mode=mode, mcp=mcp)
    fallback = " ".join(text.split("**Other failures only.**")[1].split())
    assert fallback.startswith("If you can do neither or no edit fixes the failure, publish nothing")

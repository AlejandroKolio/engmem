"""Pure parity check between the T1 pilot Bash allowlists and the offline contract matrix."""

from agentsim import t1
from agentsim.t1_programs import bash_tools

_ARM_STEPS: dict[str, tuple[str, ...]] = {
    "E": ("A", "B", "C"),
    "GN+": ("A", "B", "C"),
    "GN": ("A", "B", "C"),
    "N": ("C",),
}


def _contract_tools(arm: str, step: str) -> tuple[str, ...]:
    if not isinstance(arm, str) or not isinstance(step, str) or step not in _ARM_STEPS.get(arm, ()):
        raise ValueError(f"unknown T1 arm or step: {arm!r}/{step!r}")
    return tuple(
        name
        for name, enabled in (
            ("date", arm == "E" or (arm in ("GN", "GN+") and step in ("A", "B"))),
            ("engmem", arm == "E"),
            ("git", True),
            ("rg", arm in ("GN", "GN+")),
        )
        if enabled
    )


def required_tools(arm: str, step: str) -> tuple[str, ...]:
    expected = _contract_tools(arm, step)
    matching = [run for run in t1.plan("pilot") if run.arm == arm and step in tuple(run.steps)]
    if not matching:
        raise ValueError(f"no T1 pilot case covers {arm}/{step}")
    observed = {bash_tools(run.tools(step)) for run in matching}
    if len(observed) != 1:
        raise ValueError(f"T1 pilot cases disagree on Bash tools for {arm}/{step}")
    (actual,) = observed
    if actual != expected:
        raise ValueError(f"T1 Bash tools for {arm}/{step} {actual!r} do not match contract {expected!r}")
    return actual

"""Pure parity check between the T1 pilot Bash allowlists and the offline contract matrix."""

import re

from agentsim import t1

_ARM_STEPS: dict[str, tuple[str, ...]] = {
    "E": ("A", "B", "C"),
    "GN+": ("A", "B", "C"),
    "GN": ("A", "B", "C"),
    "N": ("C",),
}
_BASH_ENTRY = re.compile(r"Bash\(([A-Za-z0-9_.+-]+):\*\)")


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


def _plan_bash_tools(tools: str) -> tuple[str, ...]:
    if not isinstance(tools, str) or not tools:
        raise ValueError("empty or invalid T1 tool list")
    programs: list[str] = []
    for entry in tools.split(","):
        if not entry or entry != entry.strip():
            raise ValueError(f"malformed T1 tool entry: {entry!r}")
        if entry.lower().startswith("bash"):
            match = _BASH_ENTRY.fullmatch(entry)
            if match is None:
                raise ValueError(f"malformed T1 Bash tool entry: {entry!r}")
            programs.append(match.group(1))
    if len(programs) != len(set(programs)):
        raise ValueError(f"duplicate T1 Bash tool entry: {programs!r}")
    return tuple(sorted(programs))


def required_tools(arm: str, step: str) -> tuple[str, ...]:
    expected = _contract_tools(arm, step)
    matching = [run for run in t1.plan("pilot") if run.arm == arm and step in tuple(run.steps)]
    if not matching:
        raise ValueError(f"no T1 pilot case covers {arm}/{step}")
    observed = {_plan_bash_tools(run.tools(step)) for run in matching}
    if len(observed) != 1:
        raise ValueError(f"T1 pilot cases disagree on Bash tools for {arm}/{step}")
    (actual,) = observed
    if actual != expected:
        raise ValueError(f"T1 Bash tools for {arm}/{step} {actual!r} do not match contract {expected!r}")
    return actual

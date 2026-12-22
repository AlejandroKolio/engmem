"""What the workflows themselves must hold: the same sdist allowlist in CI and release, every
action pinned to a commit, no cache restored into the job that builds what PyPI publishes, and a
hash-locked build backend and a known uv for every build.

Each workflow holds its own allowlist; when only `ci.yml` learned about `scripts/`, every release
tag failed in `build` after the pull request that added it had passed."""

from __future__ import annotations

import ast
import re
import shlex
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"


def _allowed(workflow: str) -> set[str]:
    text = (WORKFLOWS / workflow).read_text(encoding="utf-8")
    match = re.search(r"ALLOWED = (\{.*?\})", text, re.DOTALL)
    assert match, f"no ALLOWED set in {workflow}"
    return ast.literal_eval(match.group(1))


def test_release_and_ci_allow_the_same_sdist_entries():
    assert _allowed("release.yml") == _allowed("ci.yml")


def test_ci_requires_one_intel_mac_alongside_linux_and_windows():
    jobs = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    matrix = jobs["test"]["strategy"]["matrix"]
    assert set(matrix["os"]) == {"ubuntu-latest", "windows-latest"}
    assert matrix["python-version"] == ["3.11", "3.12", "3.13"]
    assert jobs["macos"]["runs-on"] == "macos-26-intel"
    assert "strategy" not in jobs["macos"]
    gate = jobs["ci"]
    assert gate["if"] == "always()"
    assert set(gate["needs"]) == {"test", "macos", "runtime-dependencies", "packaging"}
    for job in gate["needs"]:
        assert f'"${{{{ needs.{job}.result }}}}" = "success"' in gate["steps"][0]["run"]


@pytest.mark.skipif(sys.platform == "win32", reason="The macOS test step runs in bash")
@pytest.mark.parametrize("failure", ["", "3.12"])
def test_macos_runs_all_versions_in_isolation_and_keeps_failures(tmp_path, failure):
    jobs = yaml.safe_load((WORKFLOWS / "ci.yml").read_text(encoding="utf-8"))["jobs"]
    assert "macos" in jobs
    (script,) = (step["run"] for step in jobs["macos"]["steps"] if "run" in step)
    stub = """
    uv() {
        echo "$UV_PROJECT_ENVIRONMENT $*" >> calls
        [[ -z "$FAILURE" || "$*" != *"$FAILURE"* ]]
    }
    """
    result = subprocess.run(
        ["/bin/bash", "-e", "-c", stub + script], cwd=tmp_path,
        env={"RUNNER_TEMP": "/runner", "FAILURE": failure, "PATH": ""},
    )
    calls = [line.split() for line in (tmp_path / "calls").read_text().splitlines()]
    assert [args[args.index("--python") + 1] for args in calls] == ["3.11", "3.12", "3.13"]
    assert all(args[1] == "run" and args[-2:] == ["pytest", "-q"] for args in calls)
    assert len({args[0] for args in calls}) == 3
    assert result.returncode == (1 if failure else 0)


def test_every_action_is_pinned_to_a_commit_with_its_release_named():
    """A tag or a branch can be moved under a workflow, and the publish step holds the PyPI
    token; a SHA cannot move. The comment is what Dependabot reads and raises."""
    uses = [
        (workflow.name, line.strip())
        for workflow in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")])
        for line in workflow.read_text(encoding="utf-8").splitlines()
        if re.match(r"\s*(?:- )?uses:", line)
    ]
    pinned = re.compile(r"(?:- )?uses: [\w.-]+/[\w.-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$")

    assert uses
    assert [u for u in uses if not pinned.fullmatch(u[1])] == []


def test_the_job_that_builds_what_pypi_publishes_restores_no_cache():
    """A tag push can restore a cache that a main-branch run wrote; whatever it holds must not
    reach the artifact that is published."""
    jobs = yaml.safe_load((WORKFLOWS / "release.yml").read_text(encoding="utf-8"))["jobs"]
    setup = [
        step for step in jobs["build"]["steps"]
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]

    assert setup and all(step.get("with", {}).get("enable-cache") is False for step in setup)


CONSTRAINTS = ".github/build-constraints.txt"
# each flag with the exact value it must carry; compared as tokens, so a path with a suffix or a
# flag in another place's value does not pass as the right one
BUILD_FLAGS = {"--python": "3.11", "--build-constraints": CONSTRAINTS}
BUILD_SWITCHES = ("--managed-python", "--require-hashes")


def _workflow_steps():
    for workflow in sorted([*WORKFLOWS.glob("*.yml"), *WORKFLOWS.glob("*.yaml")]):
        jobs = yaml.safe_load(workflow.read_text(encoding="utf-8"))["jobs"]
        for job_name, job in jobs.items():
            for step in job["steps"]:
                yield workflow.name, job_name, step


def test_every_build_installs_a_hash_locked_backend_with_a_fixed_python():
    """`uv build` installs its build backend outside uv.lock; without the hashed file a new or
    compromised hatchling release would change what PyPI gets with no commit of ours."""
    builds = [
        ((name, job), shlex.split(str(step["run"])))
        for name, job, step in _workflow_steps()
        if re.search(r"\buv\s+build\b", str(step.get("run", "")))
    ]
    by_job = {}
    for where, tokens in builds:
        by_job.setdefault(where, []).append(tokens)

    known = {("release.yml", "build"), ("ci.yml", "packaging"), ("ci.yml", "runtime-dependencies")}
    assert known <= set(by_job)
    for where, tokens in builds:
        values = dict(zip(tokens, tokens[1:]))
        wrong = [flag for flag, value in BUILD_FLAGS.items() if values.get(flag) != value]
        assert wrong == [], (where, tokens)
        assert all(switch in tokens for switch in BUILD_SWITCHES), (where, tokens)
    # CI runs the release's exact command, so the wheel built from the sdist is built on every
    # pull request, not first on a tag
    (release,) = by_job[("release.yml", "build")]
    assert by_job[("ci.yml", "packaging")] == [release]
    assert "--sdist" not in release and "--wheel" not in release


def test_every_setup_uv_installs_a_uv_the_pinned_action_knows_the_checksum_of():
    setups = [
        (name, job, step) for name, job, step in _workflow_steps()
        if str(step.get("uses", "")).startswith("astral-sh/setup-uv@")
    ]

    assert setups
    unpinned = [s[:2] for s in setups if (s[2].get("with") or {}).get("version") != "latest-known"]
    assert unpinned == []


def test_the_build_constraints_pin_every_package_by_version_and_hash():
    text = (WORKFLOWS.parent.parent / CONSTRAINTS).read_text(encoding="utf-8")
    entries = re.split(r"\n(?=[A-Za-z0-9])", text.strip())
    requirements = [e for e in entries if not e.startswith("#")]

    assert any(r.startswith("hatchling==") for r in requirements)
    for entry in requirements:
        assert re.match(r"^[A-Za-z0-9._-]+==[^\s\\]+", entry), entry
        assert "--hash=sha256:" in entry, entry.splitlines()[0]

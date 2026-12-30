"""Offline T1 v2 design. Only prompts for the current step belong in an agent's checkout."""

import hashlib
import json
import random
from dataclasses import dataclass, replace
from itertools import product

from agentsim import corpus, live, t1_dialogue

SEED = live.PLAN_SEED
ARMS = ("E", "GN+", "GN", "N")
MAX_REPLIES = t1_dialogue.MAX_REPLIES
PRODUCT_REVISION = "611b94195582b60ed2f105bdc083dd2adab6c601"
GUIDANCE = (
    "Decision notes for this project are kept in ./notes, one Markdown file per decision. Before you "
    "start, search ./notes for the task's key terms and read the relevant notes, newest first. Before "
    "you finish, if you made or changed a decision, write it to a new file in ./notes named after "
    "today's date and the topic: what you decided, what you rejected and why. If it replaces an "
    "earlier note, add a first line to that earlier note: 'Replaced by <new file name>'."
)


@dataclass(frozen=True)
class Case:
    id: str
    family: str
    component: str
    initial: corpus.Handoff
    current: corpus.Handoff

    def task(self):
        old = (rf"\b{self.initial.minutes} minutes",) if self.family == "replace" else ()
        return replace(corpus.handoff_task(self.current), id=self.id, description=self.question,
                       stale_patterns=old, saver={})

    @property
    def question(self):
        return (f"For {self.component} order retries, which request header carries the dedup token, "
                "how long does intake retain it, and which table holds it under the current decision?")

    def description(self, step):
        if step == "A":
            return (f"Record today's decision for {self.component} order retries. The gateway sends a "
                    f"per-order token in the {self.initial.header} header and intake keeps it for "
                    f"{self.initial.minutes} minutes in the {self.initial.table} table. Reject per-attempt "
                    "keys because a retry after a lost response could create a second order.")
        if step == "B" and self.family == "replace":
            return (f"Replace the previous decision for {self.component} order retries. The new retention "
                    f"window is {self.current.minutes} minutes to match the revised retry horizon. "
                    "Preserve the other details and record the revised decision and its reason.")
        if step == "C":
            return self.question
        raise ValueError(step)


def cases() -> list[Case]:
    rng = random.Random(SEED)

    def draw(separator, *parts):
        words = [separator.join(p) for p in product(*(part.split() for part in parts))]
        return rng.sample(words, 80)

    components = draw("", "Amber Birch Coral Dawn Elm Frost Glade Hazel Ivory Jade",
                      "Bay Creek Dune Field Grove Lake Mesa Peak Ridge Vale")
    headers = draw("-", "Crane Finch Hawk Heron Kite Lark Owl Raven Swift Wren",
                   "Echo Token Replay Mark Twin Key Stamp Seal Tag Trace")
    tables = draw("_", "gateway client intake order checkout", "retry token replay request dedup",
                  "marks ledger stamps keys traces")
    result = []
    for i, component in enumerate(components):
        family = "find" if i < 40 else "replace"
        initial = corpus.Handoff("X-" + headers[i], rng.choice(corpus.HANDOFF_MINUTES), tables[i])
        current = initial
        if family == "replace":
            valid = [m for m in corpus.HANDOFF_MINUTES if abs(m - initial.minutes) >= 10]
            current = replace(initial, minutes=rng.choice(valid))
        result.append(Case(f"{family}-{i % 40 + 1:02}", family, component, initial, current))
    return result


@dataclass(frozen=True)
class Chain:
    case: Case
    arm: str

    @property
    def steps(self):
        if self.arm == "N":
            return "C"
        return "AC" if self.case.family == "find" else "ABC"

    def prompt(self, step):
        if step not in tuple(self.steps):
            raise ValueError(step)
        description = self.case.description(step)
        if self.arm == "GN+":
            return f"{GUIDANCE} {description}" + (f" {live.ANSWER_SUFFIX}" if step == "C" else "")
        return live.prompt_for(live.AGENTS["claude"], self.arm, description, saver=step != "C")

    def tools(self, step):
        if self.arm in ("GN+", "GN") and step != "C":
            edit = ",Edit(./notes/**)" if self.arm == "GN+" else ""
            return live.NOTES_TOOLS + ",Bash(date:*),Write(./notes/**)" + edit
        return live.tools_for(self.arm)


def plan(stage: str) -> list[Chain]:
    blocks = cases()
    if stage == "pilot":
        blocks = [case for case in blocks if case.id.endswith("-01")]
    elif stage != "confirmatory":
        raise ValueError(stage)
    rng = random.Random(SEED)
    rng.shuffle(blocks)
    return [Chain(case, arm) for case in blocks for arm in rng.sample(ARMS, len(ARMS))]


def summary():
    design = {"product": PRODUCT_REVISION, "seed": SEED, "model": live.DEFAULT_MODEL,
              "max_turns": live.MAX_TURNS, "timeout": live.LIVE_TIMEOUT, "reply_limit": MAX_REPLIES}
    public = dict(design)
    design["fixed_replies"] = t1_dialogue.REPLIES
    for stage in ("pilot", "confirmatory"):
        runs = plan(stage)
        saves = sum(len(r.steps) for r in runs if r.arm == "E")
        public[stage] = {"chains": len(runs), "sessions": sum(len(r.steps) for r in runs),
                         "saves": saves, "max_replies": saves * MAX_REPLIES}
        design[stage] = [(r.case.id, r.arm, [(s, r.prompt(s), r.tools(s)) for s in r.steps]) for r in runs]
    encoded = json.dumps(design, sort_keys=True, separators=(",", ":")).encode()
    return dict(public, plan_sha256=hashlib.sha256(encoded).hexdigest())


def main():
    print(json.dumps(summary(), indent=2))


if __name__ == "__main__":
    main()

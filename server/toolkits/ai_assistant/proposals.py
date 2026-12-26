"""Proposals the framework checks: a model's proposed action is checked before the person sees a card, and a
bad one is sent back to the model to fix (a bounded number of rounds). Standard library only.

The app names its checks: `Assistant(..., proposal_checks={"run_program": check}, repair_rounds=2)` where
`check(values) -> list[str] | str | None` (async allowed) returns the problems in plain words, or nothing when
the proposal is fine. The same function is what the page's action `validate` calls (through the app's own
route), so the card and the repair loop agree.
"""
import json
import re

BLOCK = re.compile(r"```(?:action|json)?\s*(\{[\s\S]*?\})\s*```")   # the same block the page reads (web/actions.ts)
REPAIR_ROUNDS = 2


def found(text):
    """The proposals in an answer: [(action name, values)]."""
    out = []
    for m in BLOCK.finditer(text or ""):
        try:
            data = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(data, dict) and isinstance(data.get("do"), str):
            out.append((data["do"], {k: v for k, v in data.items() if k != "do"}))
    return out


def as_list(problems):
    if not problems:
        return []
    if isinstance(problems, str):
        return [problems]
    return [str(p) for p in problems if p]


def repair_message(name, problems):
    return (f"Your proposal ({name}) has this problem:\n" + "\n".join(f"- {p}" for p in problems)
            + "\nFix it and propose again.")


def apply_repair_message(error):
    """The follow-up for an Apply that failed: the error text only, never the data."""
    return (f"Applying that failed: {str(error).strip()[:2000]}. Propose a corrected version, "
            "or tell the person plainly why it cannot work.")

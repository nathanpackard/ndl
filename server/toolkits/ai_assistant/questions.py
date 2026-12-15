"""The assistant's questions for the person (Claude's AskUserQuestion), kept to what a card can show. Standard library only."""

MAX_QUESTIONS, MIN_OPTIONS, MAX_OPTIONS = 4, 2, 6

TOLD = ("Your question is shown to the person as a card with your options; they answer with a click, and their answer "
        "comes as their next message. Don't guess and don't go on: end your turn now with one short line saying what "
        "you're waiting for.")


def question_cards(inp):
    """[{"question", "header", "multiSelect", "options": [{"label", "description"}]}]: at most 4 questions of 2 to 6
    options each; anything without a question or with fewer than two options is dropped."""
    out = []
    for q in ((inp or {}).get("questions") or [])[:MAX_QUESTIONS]:
        if not isinstance(q, dict):
            continue
        options = [{"label": str(o.get("label", ""))[:80], "description": str(o.get("description", ""))[:300]}
                   for o in (q.get("options") or [])[:MAX_OPTIONS] if isinstance(o, dict) and o.get("label")]
        if q.get("question") and len(options) >= MIN_OPTIONS:
            out.append({"question": str(q["question"])[:300], "header": str(q.get("header", ""))[:24],
                        "multiSelect": bool(q.get("multiSelect")), "options": options})
    return out

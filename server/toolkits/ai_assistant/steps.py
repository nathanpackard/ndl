"""The assistant's plan (Claude's TodoWrite list) as steps in plain words. Standard library only."""

STATES = {"pending": "todo", "in_progress": "doing", "completed": "done"}
MOST, CHARS = 20, 160


def plan_steps(inp):
    """[{"text", "now", "state"}]: each step as the person reads it (`text`), what it is doing while it is under way
    (`now`), and whether it is waiting (todo), under way (doing) or finished (done). Odd entries are skipped."""
    out = []
    for t in ((inp or {}).get("todos") or [])[:MOST]:
        if isinstance(t, dict) and t.get("content"):
            out.append({"text": str(t["content"])[:CHARS], "now": str(t.get("activeForm") or t["content"])[:CHARS],
                        "state": STATES.get(t.get("status"), "todo")})
    return out

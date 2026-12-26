"""A per-person allowance: how much AI a person may use in a day. Standard library only.

    Assistant(..., allowance=Allowance(lambda: folder / "allowance.jsonl", daily_usd=2.0, who=lambda conv: "ann"))

Each finished turn adds what it cost to the person's day; a turn started at or past the limit isn't run, and the
person is told when it resets. `view(person)` is the usage meter ({"spent", "limit", "resets_at"}).
"""

import json
import time
from pathlib import Path
from typing import Callable, Optional

DAY = 24 * 3600


from .settings import as_path


class Allowance:
    def __init__(self, file: Callable[[], Path], daily_usd: float, who: Optional[Callable] = None):
        self.file, self.daily_usd = file, float(daily_usd)
        self.who = who or (lambda conv: "everyone")

    def _lines(self):
        try:
            return [json.loads(l) for l in as_path(self.file()).read_text(encoding="utf-8").splitlines() if l.strip()]
        except (OSError, json.JSONDecodeError):
            return []

    def spent(self, person, now=None):
        since = (now or time.time()) - DAY
        return sum(l.get("usd", 0) for l in self._lines() if l.get("person") == person and l.get("time", 0) > since)

    def view(self, person, now=None):
        now = now or time.time()
        mine = [l for l in self._lines() if l.get("person") == person and l.get("time", 0) > now - DAY]
        at = (min(l["time"] for l in mine) + DAY) if mine else None
        # (the same words the host's bugalug/periods.py uses for a rolling window; a toolkit cannot import the platform)
        reset = "nothing used yet in this window" if at is None else "the oldest use stops counting at " + time.strftime("%H:%M", time.localtime(at))
        return {"spent": round(sum(l.get("usd", 0) for l in mine), 6), "limit": self.daily_usd, "resets_at": at,
                "period": "in the last 24 hours", "reset": reset, "no_reset": False}

    def blocked(self, person, now=None):
        return self.spent(person, now) >= self.daily_usd

    def add(self, person, usd, now=None):
        if usd <= 0:
            return
        f = as_path(self.file())
        f.parent.mkdir(parents=True, exist_ok=True)
        with f.open("a", encoding="utf-8") as out:
            out.write(json.dumps({"time": now or time.time(), "person": person, "usd": round(usd, 6)}) + "\n")

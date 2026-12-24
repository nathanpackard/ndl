"""The team side of contexts: several people on one piece of work, each on their own branch (what git-collaboration used to be).

    from .toolkits.contexts import Branches, collab_router

    team = lambda: Branches(context, context / ".bugalug/state/branches.json") if context else None
    app.include_router(collab_router(team, person=lambda: signed_in_person()))      # /api/collab

The core (branches.py) is standard library only: Bugalug itself uses the same module for apps' code.
"""

from typing import Callable, Optional

from fastapi import APIRouter, HTTPException
from pydantic import Field

from ..app_server import Reply
from .branches import Branches


class TeamStatus(Reply):
    main: Optional[str] = Field(None, description="the published branch")
    mine: Optional[str] = Field(None, description="this person's own branch (null until they join)")
    on_my_branch: bool = False
    unpublished: int = Field(0, description="saved versions on my branch not yet published")
    behind: int = Field(0, description="published versions my branch doesn't have yet")
    people: dict[str, str] = Field(default_factory=dict)


class TeamResult(Reply):
    ok: bool
    message: str = ""
    commit: Optional[str] = None


def collab_router(team: Callable[[], Optional[Branches]], person: Callable[[], str],
           check: Optional[Callable[[], Optional[str]]] = None, prefix="/api/collab") -> APIRouter:
    r = APIRouter(prefix=prefix, tags=["contexts"])

    def t() -> Branches:
        x = team()
        if x is None:
            raise HTTPException(409, "There's nothing open to work on together.")
        return x

    def status() -> TeamStatus:
        x, who = t(), person()
        b = x.info(who) or {}
        return TeamStatus(main=b.get("main"), mine=b.get("mine"), on_my_branch=bool(b) and x.current() == b.get("mine"),
                      unpublished=x.unpublished(who), behind=x.behind(who), people=b.get("people", {}))

    @r.get("", response_model=TeamStatus)
    def view() -> TeamStatus:
        """This person's branch, what they haven't published, and what others published that they don't have."""
        return status()

    @r.post("/join", response_model=TeamStatus)
    def join() -> TeamStatus:
        """Put the work on this person's own branch (made from where it was, keeping unsaved work)."""
        t().ensure(person())
        return status()

    @r.post("/catch-up", response_model=TeamResult)
    def catch_up() -> TeamResult:
        problem = t().catch_up(person())
        return TeamResult(ok=problem is None, message=problem or "Up to date with everything published.")

    @r.post("/publish", response_model=TeamResult)
    def publish() -> TeamResult:
        sha, problem = t().publish(person(), check)
        return TeamResult(ok=sha is not None, commit=sha, message=problem or f"Published {sha[:8]}.")

    return r

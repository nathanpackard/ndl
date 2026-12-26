"""`/api/me/usage` and `/api/me/keeps` as typed routes, for an app's Settings page (the app-shell `Meter` and `KeepsCard`).

    from .toolkits.app_server.me_router import me_router
    app.include_router(me_router(dependencies=[Depends(sign_in.person)]))     # whatever tells the host who is signed in; none for the owner only

The answers are the host's, for the person this request is for, and are passed through unchanged: the server adds no number and gates nothing (the host
refuses). Standard library, FastAPI and pydantic.
"""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict

from . import me


class _Reply(BaseModel):
    model_config = ConfigDict(json_schema_serialization_defaults_required=True)


class MeMeter(_Reply):
    resource: str
    label: str
    unit: str                         # what the numbers count: "bytes", "seconds", "credits" (one cent each) or "count"; the app-shell Meter says them in a person's own units
    limit: float | None
    per: str | None
    used: float
    left: float | None
    period: str                       # plain words: "today", "this month", "kept" (a level, like storage)
    resets_at: float | None           # epoch seconds it next resets; None when it never does
    reset: str                        # "resets 1 January", "no reset: it is how much you keep"
    no_reset: bool                    # a level, not a count over time
    words: str                        # period and reset together: "this month, resets 1 January"
    line: str = ""                    # the whole line in the host's words: "Emails: 186 of 200 left this month, resets 1 January."


class MePlan(_Reply):
    id: str
    name: str
    trial: bool
    trial_until: float | None


class MeUsage(_Reply):
    level: str
    plan: MePlan | None
    resources: list[MeMeter]


class MeKept(_Reply):
    key: str
    label: str
    kind: str
    items: int
    bytes: int | None
    complete: bool
    note: str


class MeKeeps(_Reply):
    rows: list[MeKept]
    more: int


def me_router(dependencies=(), prefix="/api/me"):
    router = APIRouter(prefix=prefix, dependencies=list(dependencies))

    def answer(fn, model):
        try:
            return model.model_validate(fn())
        except me.Unavailable as e:
            raise HTTPException(e.status, e.message) from None
        except ValueError:
            raise HTTPException(503, "Bugalug's answer wasn't understood.") from None

    @router.get("/usage")
    def usage() -> MeUsage:
        return answer(me.usage, MeUsage)

    @router.get("/keeps")
    def keeps() -> MeKeeps:
        return answer(me.keeps, MeKeeps)
    return router

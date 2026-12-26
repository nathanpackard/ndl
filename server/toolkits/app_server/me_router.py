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
    unit: str
    limit: float | None
    per: str | None
    used: float
    left: float | None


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

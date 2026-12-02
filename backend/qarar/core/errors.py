"""RFC 9457 Problem Details for HTTP APIs."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

PROBLEM_JSON = "application/problem+json"


class ProblemError(Exception):
    def __init__(self, status: int, title: str, detail: str = "", type_: str = "about:blank", **extra: Any):
        super().__init__(detail or title)
        self.status, self.title, self.detail, self.type, self.extra = status, title, detail, type_, extra


def not_found(entity: str, id_: str) -> ProblemError:
    return ProblemError(404, "Not Found", f"{entity} '{id_}' does not exist", "https://qarar.dev/problems/not-found")


def forbidden(detail: str) -> ProblemError:
    return ProblemError(403, "Forbidden", detail, "https://qarar.dev/problems/forbidden")


def conflict(detail: str, **extra: Any) -> ProblemError:
    return ProblemError(409, "Conflict", detail, "https://qarar.dev/problems/conflict", **extra)


def unprocessable(detail: str, **extra: Any) -> ProblemError:
    return ProblemError(422, "Unprocessable Content", detail, "https://qarar.dev/problems/invalid", **extra)


def install_handlers(app: FastAPI) -> None:
    @app.exception_handler(ProblemError)
    async def _problem(request: Request, exc: ProblemError) -> JSONResponse:
        body = {"type": exc.type, "title": exc.title, "status": exc.status, "detail": exc.detail,
                "instance": str(request.url.path), **exc.extra}
        return JSONResponse(body, status_code=exc.status, media_type=PROBLEM_JSON)

    @app.exception_handler(RequestValidationError)
    async def _validation(request: Request, exc: RequestValidationError) -> JSONResponse:
        body = {"type": "https://qarar.dev/problems/validation", "title": "Validation failed", "status": 422,
                "detail": "Request body or parameters failed schema validation", "instance": str(request.url.path),
                "errors": [{"loc": list(e.get("loc", [])), "msg": e.get("msg")} for e in exc.errors()]}
        return JSONResponse(body, status_code=422, media_type=PROBLEM_JSON)

"""Answers for requests and records that hold text which cannot be written down as UTF-8.

Such text (half of a surrogate pair) cannot be put into any answer, so an
answer that repeats it - a refusal naming what was sent, a validation error
quoting its input, a stored record - would otherwise fail as a server error.
Each becomes a plain refusal that repeats nothing.
"""
from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic_core import PydanticSerializationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.models.text import CANNOT_BE_STORED

CANNOT_BE_SHOWN = "This holds text that is not valid Unicode and cannot be shown."


async def _refusal(request: Request, exc: StarletteHTTPException) -> Response:
    """The usual answer for a refusal; when its own words cannot be sent, the same status without them."""
    try:
        return await http_exception_handler(request, exc)
    except UnicodeEncodeError:
        return JSONResponse({"detail": CANNOT_BE_STORED}, status_code=exc.status_code, headers=exc.headers)


async def _invalid(request: Request, exc: RequestValidationError) -> Response:
    """The usual 422; when what was sent cannot be repeated, the same errors without their input."""
    try:
        return await request_validation_exception_handler(request, exc)
    except (UnicodeEncodeError, PydanticSerializationError):
        pass
    try:
        detail = [{"type": e.get("type"), "loc": e.get("loc"), "msg": e.get("msg")} for e in exc.errors()]
        return JSONResponse({"detail": detail}, status_code=422)
    except (UnicodeEncodeError, PydanticSerializationError, TypeError, ValueError):
        return JSONResponse({"detail": CANNOT_BE_STORED}, status_code=422)


async def _cannot_be_shown(request: Request, exc: Exception) -> Response:
    """A record or an answer that cannot be written down: the request cannot be met as it stands."""
    return JSONResponse({"detail": CANNOT_BE_SHOWN}, status_code=422)


def install(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _refusal)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(UnicodeEncodeError, _cannot_be_shown)
    app.add_exception_handler(PydanticSerializationError, _cannot_be_shown)

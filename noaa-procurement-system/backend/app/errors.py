"""Answers for requests and records that hold text which cannot be written down as UTF-8.

Such text (half of a surrogate pair) cannot be put into any answer, so an
answer that repeats it - a refusal naming what was sent, a validation error
quoting its input, a stored record - would otherwise fail as a server error.
Each becomes a plain refusal that repeats nothing.

Only that case is a refusal. Any other failure to encode or to serialise is a
fault in the program and is answered as one. Either way the log gets the kind
of error and the route it came from, and none of the text.
"""
import logging

from fastapi import FastAPI, Request
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, Response
from pydantic_core import PydanticSerializationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.models.text import CANNOT_BE_STORED

logger = logging.getLogger(__name__)

CANNOT_BE_SHOWN = "This holds text that is not valid Unicode and cannot be shown."
# How Python, and pydantic repeating it, say that a string holds half of a surrogate pair.
SURROGATES = "surrogates not allowed"


def _is_unwritable_text(exc: Exception) -> bool:
    """Whether the error is about text that is not valid Unicode, and not some other fault."""
    if isinstance(exc, UnicodeEncodeError):
        return exc.reason == SURROGATES
    return SURROGATES in str(exc)


def _where(request: Request) -> str:
    """The method and the route as the app declares it: never the address itself, which carries ids."""
    route = request.scope.get("route")
    return f"{request.method} {getattr(route, 'path', None) or '(no route)'}"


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
    """A record or an answer that cannot be written down: the request cannot be met as it stands.

    Anything else that arrives here as the same kind of error is not the
    sender's to put right: a server error, logged as one.
    """
    if _is_unwritable_text(exc):
        logger.warning("Text that is not valid Unicode could not be sent (%s) on %s", type(exc).__name__, _where(request))
        return JSONResponse({"detail": CANNOT_BE_SHOWN}, status_code=422)
    logger.error("An answer could not be written (%s) on %s", type(exc).__name__, _where(request))
    return JSONResponse({"detail": "Internal Server Error"}, status_code=500)


def install(app: FastAPI) -> None:
    app.add_exception_handler(StarletteHTTPException, _refusal)
    app.add_exception_handler(RequestValidationError, _invalid)
    app.add_exception_handler(UnicodeEncodeError, _cannot_be_shown)
    app.add_exception_handler(PydanticSerializationError, _cannot_be_shown)

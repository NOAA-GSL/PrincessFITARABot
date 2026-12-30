"""FastAPI application entry point."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import defaults as team_defaults
from app import errors
from app.api.routes import (
    defaults,
    estimates,
    files,
    health,
    intake,
    packages,
    preparations,
    quotes,
    service,
    sourcing,
)
from app.config import get_settings
from app.log_detail import error_detail
from app.preparation import runner as preparation_runner
from app.research import mode
from app.sourcing import sam

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)
# The HTTP client logs the address of every request it makes at INFO, and an address carries what
# was asked for: the vendor's name sent to SAM.gov. Only its warnings are logged. httpx2 and
# httpcore2 are the client of google-genai 3 (and of the test client, where they are installed).
for _http_client in ("httpx", "httpcore", "httpx2", "httpcore2"):
    logging.getLogger(_http_client).setLevel(logging.WARNING)

settings = get_settings()

# Of what looks like a placeholder, not of what is one: an office may write angle brackets of its own.
EXAMPLE_DEFAULTS_IN_USE = (
    "The defaults in use hold what looks like placeholders of the example (text in angle brackets such as <...>, "
    "XXX-XXX-XXXX, or a name that is the one in defaults.example.json) among the office, the contacts or the "
    "IAA Attachment B settings: forms can carry that text as it stands until it is replaced in a defaults.json "
    "at the repository root. An intake made before then keeps the office's name and the contact it was made "
    "with."
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Application lifespan handler for startup/shutdown."""
    # Startup
    logger.info(f"Starting {settings.APP_NAME} v1.0.0")
    logger.info(f"Environment: {settings.APP_ENV}")
    logger.info(f"LLM Provider: {settings.LLM_PROVIDER}")
    research_mode = mode.effective_research_mode()
    logger.info(f"Price research: {research_mode}")
    if settings.RESEARCH_MODE == "agent" and research_mode != "agent":
        logger.warning("RESEARCH_MODE=agent but the LLM provider has no search; using manual entry")

    if settings.IDENTITY_HEADER:
        logger.warning(
            "IDENTITY_HEADER is set: the %s request header is trusted as given, with no check of "
            "its own. This backend must be reachable only through the sign-in proxy that sets it; "
            "anyone who can reach it directly can be anyone.",
            settings.IDENTITY_HEADER,
        )

    if service.token_is_too_short(settings):
        # Says only that it is too short: never the token, nor how long it is.
        logger.warning(
            "SERVICE_API_TOKEN is set but is too short to be used: it needs at least %d characters. "
            "The service API (/api/service) is switched off until it has a longer one.",
            service.MIN_TOKEN_LENGTH,
        )

    # Of a key that is not set, nothing is said to expire.
    expiring = sam.key_expiry() if settings.SAM_API_KEY else None
    if expiring:
        # Only the date, as the setting gives it: never the key.
        logger.warning("%s", expiring.sentence)

    # Said once, here, and with no value of the defaults: forms made meanwhile look finished and are not.
    try:
        if team_defaults.holds_example_placeholders():
            logger.warning("%s", EXAMPLE_DEFAULTS_IN_USE)
        # Read here so that what is wrong with the form sets, a form that is no longer made among
        # it, is said once as the application starts and not at the first package.
        team_defaults.forms_by_path()
    except Exception as e:
        # Nothing is changed by it: the defaults are read again, and fail as before, where they are used.
        logger.warning("The defaults could not be checked at startup (%s)", error_detail(e))

    # Create required directories
    for dir_path in [settings.UPLOAD_DIR, settings.OUTPUT_DIR]:
        Path(dir_path).mkdir(parents=True, exist_ok=True)

    # What a generation was building when its process died is nobody's package.
    swept = packages.sweep_building(Path(settings.OUTPUT_DIR))
    if swept:
        logger.info("Removed %d unfinished generation folder(s) left under packages/.building", swept)
    # ...and the package it was for says so: ready as it was before, or failed.
    settled = packages.settle_unfinished(Path(settings.OUTPUT_DIR))
    if settled:
        logger.info("Recorded for %d package(s) that the last generation never finished", settled)
    # Of a package moved aside for another owner, only the latest copy is kept.
    pruned = packages.sweep_replaced(Path(settings.OUTPUT_DIR))
    if pruned:
        logger.info("Removed %d earlier cop%s of packages kept under packages/.replaced", pruned,
                    "y" if pruned == 1 else "ies")

    # A preparation may begin forms from here on, until the application stops.
    preparation_runner.start()

    yield

    # Shutdown
    logger.info("Shutting down application")
    # The preparations still running are stopped first, and stored as stopped: one still
    # going would begin work on threads that are about to be ended.
    try:
        await preparations.stop()
    finally:
        # Forms a preparation is still making are finished, and its worker threads ended: off the
        # event loop, and not on the threads that model and search calls use. Whatever became of
        # the step before: it raised, or the shutdown itself was cancelled while it waited.
        await preparation_runner.stop()


def create_app() -> FastAPI:
    """Create and configure FastAPI application."""
    app = FastAPI(
        title=settings.APP_NAME,
        description="Automated NOAA procurement package generation system",
        version="1.0.0",
        docs_url="/api/docs",
        redoc_url="/api/redoc",
        openapi_url="/api/openapi.json",
        lifespan=lifespan,
    )

    # Text that cannot be written down never turns a refusal or an answer into a server error.
    errors.install(app)

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Added last, so outermost: everything under /api/service is refused here (404
    # when SERVICE_API_TOKEN is not set, 401 without the token) before CORS or the
    # router can answer for it.
    app.add_middleware(service.ServiceGate, prefix=f"{settings.API_V1_PREFIX}/service")

    # Include routers
    app.include_router(health.router, prefix=settings.API_V1_PREFIX, tags=["Health"])
    app.include_router(intake.router, prefix=settings.API_V1_PREFIX, tags=["Intake"])
    app.include_router(quotes.router, prefix=settings.API_V1_PREFIX, tags=["Quotes"])
    # Who may see what is decided inside each route (identity.guard_*), after the
    # request has been validated: tests/test_api/test_not_found_uniform.py fails
    # when a route that takes an intake, package or quote id is not covered.
    app.include_router(estimates.router, prefix=settings.API_V1_PREFIX, tags=["Estimates"])
    app.include_router(sourcing.router, prefix=settings.API_V1_PREFIX, tags=["Sourcing"])
    app.include_router(packages.router, prefix=settings.API_V1_PREFIX, tags=["Packages"])
    app.include_router(files.router, prefix=settings.API_V1_PREFIX, tags=["Files"])
    app.include_router(defaults.router, prefix=settings.API_V1_PREFIX, tags=["Defaults"])
    # The workflow app's private API: 404 unless SERVICE_API_TOKEN is set (see ServiceGate above).
    app.include_router(service.router, prefix=settings.API_V1_PREFIX, tags=["Service"])
    app.include_router(preparations.router, prefix=settings.API_V1_PREFIX, tags=["Service"])

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(
        "app.main:app",
        host="0.0.0.0",
        port=8000,
        reload=settings.DEBUG,
    )

"""FastAPI application entry point."""
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import identity
from app.api.routes import defaults, estimates, files, health, intake, packages, quotes, service, sourcing
from app.config import get_settings
from app.research import mode

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s - %(name)s - %(levelname)s - %(message)s"
)
logger = logging.getLogger(__name__)

settings = get_settings()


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

    # Create required directories
    for dir_path in [settings.UPLOAD_DIR, settings.OUTPUT_DIR]:
        Path(dir_path).mkdir(parents=True, exist_ok=True)

    yield

    # Shutdown
    logger.info("Shutting down application")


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

    # CORS middleware
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    # Include routers
    app.include_router(health.router, prefix=settings.API_V1_PREFIX, tags=["Health"])
    app.include_router(intake.router, prefix=settings.API_V1_PREFIX, tags=["Intake"])
    app.include_router(quotes.router, prefix=settings.API_V1_PREFIX, tags=["Quotes"])
    # Every route in these two routers has an {intake_id} path parameter.
    app.include_router(estimates.router, prefix=settings.API_V1_PREFIX, tags=["Estimates"],
                       dependencies=[Depends(identity.guard_intake)])
    app.include_router(sourcing.router, prefix=settings.API_V1_PREFIX, tags=["Sourcing"],
                       dependencies=[Depends(identity.guard_intake)])
    app.include_router(packages.router, prefix=settings.API_V1_PREFIX, tags=["Packages"])
    app.include_router(files.router, prefix=settings.API_V1_PREFIX, tags=["Files"])
    app.include_router(defaults.router, prefix=settings.API_V1_PREFIX, tags=["Defaults"])
    # The workflow app's private API: every route answers 404 unless SERVICE_API_TOKEN is set.
    app.include_router(service.router, prefix=settings.API_V1_PREFIX, tags=["Service"])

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

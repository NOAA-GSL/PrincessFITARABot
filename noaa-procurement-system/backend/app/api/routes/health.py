"""Health check endpoints."""
from fastapi import APIRouter, Depends
from app.config import get_settings, Settings
from app.models import HealthResponse

router = APIRouter()


@router.get("/health", response_model=HealthResponse)
async def health_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Basic health check endpoint."""
    return HealthResponse(
        status="healthy",
        version="1.0.0",
        environment=settings.APP_ENV,
        checks={
            "api": True,
        }
    )


@router.get("/health/ready", response_model=HealthResponse)
async def readiness_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Readiness probe for Kubernetes."""
    checks = {
        "api": True,
        "llm_configured": bool(settings.ANTHROPIC_API_KEY or settings.GEMINI_API_KEY),
    }

    # Check if all critical services are ready
    all_ready = all(checks.values())

    return HealthResponse(
        status="healthy" if all_ready else "degraded",
        version="1.0.0",
        environment=settings.APP_ENV,
        checks=checks
    )

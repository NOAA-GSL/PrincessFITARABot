"""Health check endpoints."""
from fastapi import APIRouter, Depends

from app.config import Settings, get_settings
from app.models import HealthResponse
from app.research import mode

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
        },
        llm_provider=settings.LLM_PROVIDER,
        research_mode=mode.effective_research_mode(),
    )


@router.get("/health/ready", response_model=HealthResponse)
async def readiness_check(settings: Settings = Depends(get_settings)) -> HealthResponse:
    """Readiness probe for Kubernetes."""
    checks = {
        "api": True,
        "llm_configured": bool(settings.BEDROCK_MODEL_ID or settings.VERTEX_PROJECT_ID),
    }

    # Check if all critical services are ready
    all_ready = all(checks.values())

    return HealthResponse(
        status="healthy" if all_ready else "degraded",
        version="1.0.0",
        environment=settings.APP_ENV,
        checks=checks,
        llm_provider=settings.LLM_PROVIDER,
        research_mode=mode.effective_research_mode(),
    )

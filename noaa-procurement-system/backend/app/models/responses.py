"""Common response models."""
from typing import Any

from pydantic import BaseModel, Field


class SuccessResponse(BaseModel):
    """Generic success response."""
    success: bool = True
    message: str = "Operation completed successfully"
    data: dict[str, Any] | None = None


class ErrorResponse(BaseModel):
    """Generic error response."""
    success: bool = False
    error: str
    detail: str | None = None
    code: str | None = None


class HealthResponse(BaseModel):
    """Health check response."""
    status: str = Field(..., description="healthy, degraded, unhealthy")
    version: str
    environment: str
    checks: dict[str, bool] = Field(default_factory=dict)
    llm_provider: str = Field(default="gemini", description="gemini | bedrock | ollama")
    research_mode: str = Field(default="manual", description="agent | manual")

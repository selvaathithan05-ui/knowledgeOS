from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Health-check response schema."""

    status: str = Field(default="ok", examples=["ok"])
    service: str = Field(default="knowledgeos-backend", examples=["knowledgeos-backend"])
    version: str = Field(..., examples=["0.1.0"])
    environment: str = Field(..., examples=["development"])

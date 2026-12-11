from typing import Any, Generic, TypeVar
from pydantic import BaseModel, Field

T = TypeVar("T")


class ErrorResponse(BaseModel):
    """Standardized error response schema."""

    success: bool = Field(default=False)
    error_code: str = Field(..., description="Machine-readable error identifier")
    message: str = Field(..., description="Human-readable error message")
    details: list[dict[str, Any]] | None = Field(default=None, description="Optional structured error details")


class MessageResponse(BaseModel):
    """Simple message response schema."""

    success: bool = Field(default=True)
    message: str


class APIResponse(BaseModel, Generic[T]):
    """Generic envelope for future structured API responses."""

    success: bool = Field(default=True)
    data: T
    message: str | None = None

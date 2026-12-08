from pydantic import BaseModel, Field


class ServiceInfoResponse(BaseModel):
    """Response model for URL Shortener service data."""

    service: str = Field(
        default="FAAS URL Shortener",
        examples=["FAAS URL Shortener"],
    )
    description: str = Field(
        default="FAAS URL Shortener Service",
        examples=["FAAS URL Shortener Service"],
    )
    version: str = Field(default="Version Unknown", examples=["Version Unknown"])
    features: list[str] = Field(
        default=[
            "URL Shortening",
            "URL Redirecting",
        ],
        examples=[
            "URL Shortening",
            "URL Redirecting",
        ],
    )

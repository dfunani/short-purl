from typing import Any

import yaml  # type: ignore [import-untyped]
from pydantic import BaseModel, Field

from app.utils.exceptions import URLShortenerServiceError


class OpenAPISpecifications(BaseModel):
    specifications: dict[str, Any] = Field(default={})

    def model_post_init(self, __context: Any) -> None:
        self.specifications = self.__get_open_api_specifications()

    def __get_open_api_specifications(self) -> Any:
        try:
            with open("./app/api/swagger/swagger.yaml") as f:
                open_api_spec = yaml.safe_load(f)
                return open_api_spec
        except BaseException as e:
            raise URLShortenerServiceError(
                "OPENAPI_ERROR",
                f"Error loading OpenAPI specifications: {e}",
                500,
            ) from e

"""
Build request models from user input so invalid input yields HTTP 422, not 500.

Routers build search request models (FlightSearchRequest, TrainSearchRequest, ...)
manually from query parameters. A pydantic.ValidationError raised there is caused by
the client's input, so it is re-raised as FastAPI's RequestValidationError, which the
framework turns into the standard 422 response. ValidationErrors raised anywhere else
(internal DTOs, cached payloads) are server faults and intentionally still surface as 500.
"""

from typing import Any, Type, TypeVar

from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError

ModelT = TypeVar("ModelT", bound=BaseModel)


def build_request_model(model_cls: Type[ModelT], *, location: str = "query", **data: Any) -> ModelT:
    try:
        return model_cls(**data)
    except ValidationError as exc:
        errors = []
        for err in exc.errors(include_url=False, include_context=False, include_input=False):
            err = dict(err)
            err["loc"] = (location, *err.get("loc", ()))
            errors.append(err)
        raise RequestValidationError(errors) from exc

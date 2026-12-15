"""
JSON encoding shared by every cache backend.

Values FastAPI would convert while building a response (Decimal, datetime, UUID, ...) are converted
here with FastAPI's own encoder, so a response built from a cached value is identical to one built
from the original database rows.
"""

import json
from datetime import date, time, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi.encoders import jsonable_encoder

# datetime is a subclass of date
_ENCODABLE = (Decimal, date, time, timedelta, UUID, set, frozenset)


def _encode_special(value: Any) -> Any:
    if isinstance(value, _ENCODABLE):
        return jsonable_encoder(value)
    # Anything else is a programming error: refuse rather than cache a guess.
    raise TypeError(f"Object of type {type(value).__name__} is not cacheable")


def dumps(value: Any) -> str:
    return json.dumps(value, default=_encode_special)


def loads(text: str) -> Any:
    return json.loads(text)

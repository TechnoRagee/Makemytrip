"""
Pipeline module: normalization, validation, deduplication and storage.
"""

from flight_aggregator.pipeline.normalizer import (
    normalize_flight_number,
    normalize_datetime_to_utc,
    normalize_duration,
    normalize_currency_to_target,
)
from flight_aggregator.pipeline.validator import validate_raw_flight, ValidationResult
from flight_aggregator.pipeline.deduplicator import deduplicate_raw_batch, compute_flight_fingerprint
from flight_aggregator.pipeline.storage import PipelineStorage

__all__ = [
    "normalize_flight_number",
    "normalize_datetime_to_utc",
    "normalize_duration",
    "normalize_currency_to_target",
    "validate_raw_flight",
    "ValidationResult",
    "deduplicate_raw_batch",
    "compute_flight_fingerprint",
    "PipelineStorage",
]

"""
Data Normalization Pipeline: timezones, currencies, durations, codes.
"""

import re
from datetime import datetime, timezone
from typing import Optional, Tuple
from zoneinfo import ZoneInfo
from flight_aggregator.core.logging import logger

# Exchange rates relative to INR (baseline reference)
EXCHANGE_RATES_TO_INR = {
    "INR": 1.0,
    "USD": 83.5,
    "EUR": 90.2,
    "GBP": 105.8,
    "AED": 22.7,
    "SGD": 62.1,
}


def normalize_flight_number(raw_flight: Optional[str]) -> str:
    """
    Standardize flight numbers into 'XX-1234' format.
    Example: '6E 204' -> '6E-204', 'AI-805' -> 'AI-805', 'UK 993' -> 'UK-993'
    """
    if not raw_flight:
        return "UNKNOWN"
    cleaned = raw_flight.strip().upper()
    cleaned = re.sub(r"\s+", "-", cleaned)
    if "-" not in cleaned:
        # Match standard 2-char IATA (letter+letter, digit+letter, letter+digit) or 3-char ICAO
        match = re.match(r"^([A-Z]{2}|[0-9][A-Z]|[A-Z][0-9]|[A-Z]{3})(\d+)$", cleaned)
        if match:
            return f"{match.group(1)}-{match.group(2)}"
    return cleaned


def normalize_duration(duration_input: Optional[any]) -> int:
    """
    Normalizes flight duration strings or values into duration in integer minutes.
    Examples: '2h 15m' -> 135, '02:15' -> 135, '135m' -> 135, 135 -> 135
    """
    if duration_input is None:
        return 0
    if isinstance(duration_input, (int, float)):
        return int(duration_input)

    text = str(duration_input).strip().lower()

    # Pattern like '2h 15m' or '2 hrs 15 mins'
    hours_match = re.search(r"(\d+)\s*(?:h|hr|hour)", text)
    mins_match = re.search(r"(\d+)\s*(?:m|min|minute)", text)

    hours = int(hours_match.group(1)) if hours_match else 0
    mins = int(mins_match.group(1)) if mins_match else 0

    if hours > 0 or mins > 0:
        return (hours * 60) + mins

    # Pattern like '02:15'
    colon_match = re.match(r"^(\d{1,2}):(\d{2})$", text)
    if colon_match:
        return (int(colon_match.group(1)) * 60) + int(colon_match.group(2))

    # Pattern like pure minutes '135'
    digits_match = re.match(r"^\d+$", text)
    if digits_match:
        return int(digits_match.group(0))

    return 0


def parse_datetime_strict(
    dt_input: Optional[any],
    local_tz_str: str = "Asia/Kolkata",
    ref_date: Optional[datetime] = None,
) -> Optional[datetime]:
    """
    Parse a datetime into an aware UTC datetime, or return None when it is missing or
    unparseable. Used by validation so bad timestamps are rejected instead of silently
    becoming "now".
    """
    if isinstance(dt_input, datetime):
        if dt_input.tzinfo is None:
            local_tz = ZoneInfo(local_tz_str)
            return dt_input.replace(tzinfo=local_tz).astimezone(timezone.utc)
        return dt_input.astimezone(timezone.utc)

    if not dt_input:
        return None

    text = str(dt_input).strip()
    if not text:
        return None

    # Try ISO formats first
    try:
        dt = datetime.fromisoformat(text.replace("Z", "+00:00"))
        if dt.tzinfo is None:
            local_tz = ZoneInfo(local_tz_str)
            dt = dt.replace(tzinfo=local_tz)
        return dt.astimezone(timezone.utc)
    except ValueError:
        pass

    # Try format 'YYYY-MM-DD HH:MM:SS' or 'YYYY-MM-DD HH:MM'
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%d-%m-%Y %H:%M", "%d/%m/%Y %H:%M"):
        try:
            dt = datetime.strptime(text, fmt)
            local_tz = ZoneInfo(local_tz_str)
            return dt.replace(tzinfo=local_tz).astimezone(timezone.utc)
        except ValueError:
            pass

    # Format like 'HH:MM' with ref_date
    time_match = re.match(r"^(\d{1,2}):(\d{2})$", text)
    if time_match and ref_date:
        hour = int(time_match.group(1))
        minute = int(time_match.group(2))
        local_tz = ZoneInfo(local_tz_str)
        local_dt = datetime(
            year=ref_date.year,
            month=ref_date.month,
            day=ref_date.day,
            hour=hour,
            minute=minute,
            tzinfo=local_tz,
        )
        return local_dt.astimezone(timezone.utc)

    return None


def normalize_datetime_to_utc(
    dt_input: Optional[any],
    local_tz_str: str = "Asia/Kolkata",
    ref_date: Optional[datetime] = None,
) -> datetime:
    """
    Converts various local datetime strings into aware UTC datetimes.
    Handles ISO strings, 'HH:MM' time strings with ref_date, etc.
    Falls back to now() for missing/unparseable input; validate_raw_flight() rejects such
    items first, so the fallback is only reached by callers that skip validation.
    """
    parsed = parse_datetime_strict(dt_input, local_tz_str=local_tz_str, ref_date=ref_date)
    return parsed if parsed is not None else datetime.now(timezone.utc)


IST = ZoneInfo("Asia/Kolkata")


def normalize_datetime_to_ist_naive(
    dt_input: Optional[any],
    ref_date: Optional[datetime] = None,
) -> datetime:
    """
    Canonical STORAGE form for schedule times: naive IST wall-clock datetime.

    Project convention ("IST everywhere"): flight/train/bus departure and arrival times are
    stored as local Indian time without tzinfo. This matches the AirLabs schedule data
    (the vast majority of rows) and the day-window searches, which use naive local midnight
    bounds. Naive inputs are taken as IST; aware inputs (e.g. '...Z') are converted to IST.
    """
    aware_utc = normalize_datetime_to_utc(dt_input, local_tz_str="Asia/Kolkata", ref_date=ref_date)
    return aware_utc.astimezone(IST).replace(tzinfo=None)


def normalize_currency_to_target(
    amount: float,
    source_curr: str,
    target_curr: str = "INR",
) -> Tuple[float, str]:
    """
    Converts fare amount between supported currencies using conversion rates.
    """
    src = (source_curr or "INR").upper().strip()
    tgt = (target_curr or "INR").upper().strip()

    if src == tgt:
        return round(float(amount), 2), tgt

    # Convert source -> INR -> target
    rate_to_inr = EXCHANGE_RATES_TO_INR.get(src, 1.0)
    inr_val = amount * rate_to_inr
    rate_from_inr = 1.0 / EXCHANGE_RATES_TO_INR.get(tgt, 1.0)
    converted = inr_val * rate_from_inr

    return round(float(converted), 2), tgt

"""Shared server-side validators and formatting helpers for Phase 3 modules.

All forms validate on the server regardless of browser attributes (NFR-05).
"""

import os
import re
from datetime import date, datetime, time, timezone
from zoneinfo import ZoneInfo

HEX_COLOR_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")

# Default application timezone (IST).
# Storage policy:
# - Audit timestamps (`created_at`, `completed_at`) are stored in UTC (`...Z`).
# - Schedule/calendar fields (`start_at`, `end_at`, `due_at`, `exam_at`,
#   `task_date`, `completed_date`) and UI "today/upcoming/past" comparisons use
#   `APP_TIMEZONE` (default `Asia/Kolkata`, UTC+05:30).
DEFAULT_TIMEZONE = "Asia/Kolkata"


def get_app_tz() -> ZoneInfo:
    """Return the configured application timezone (defaults to Asia/Kolkata)."""
    tz_name = os.environ.get("APP_TIMEZONE", DEFAULT_TIMEZONE).strip() or DEFAULT_TIMEZONE
    try:
        return ZoneInfo(tz_name)
    except Exception:
        return ZoneInfo(DEFAULT_TIMEZONE)


def escape_like(term: str, escape_char: str = "\\") -> str:
    """Escape SQL LIKE wildcard characters so searches match literal input."""
    return (
        term.replace(escape_char, escape_char + escape_char)
        .replace("%", escape_char + "%")
        .replace("_", escape_char + "_")
    )


# Accessible default palette for subject dots/charts (matches StudyFlow design system).
SUBJECT_COLORS = [
    ("#4338CA", "Indigo"),
    ("#0F766E", "Teal"),
    ("#B45309", "Amber"),
    ("#166534", "Green"),
    ("#B91C1C", "Crimson"),
    ("#6D28D9", "Violet"),
    ("#0369A1", "Sky"),
    ("#BE185D", "Rose"),
]

ASSIGNMENT_PRIORITIES = ("Low", "Medium", "High")
ASSIGNMENT_STATUSES = ("Not started", "In progress", "Completed")
SESSION_STATUSES = ("Planned", "Completed")


def utc_now_iso() -> str:
    """Return current UTC timestamp in ISO 8601 format for audit columns."""
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def local_now() -> datetime:
    """Return current timezone-aware datetime in APP_TIMEZONE (default IST)."""
    return datetime.now(get_app_tz())


def local_now_iso() -> str:
    """Return current application-local datetime formatted as `YYYY-MM-DDTHH:MM`."""
    return local_now().strftime("%Y-%m-%dT%H:%M")


def parse_iso_date(raw: str | None) -> date | None:
    """Parse `YYYY-MM-DD` strictly, returning None if missing or invalid."""
    if not raw:
        return None
    try:
        return date.fromisoformat(raw.strip())
    except ValueError:
        return None


def parse_iso_time(raw: str | None) -> time | None:
    """Parse `HH:MM` (24-hour) strictly, returning None if missing or invalid."""
    if not raw:
        return None
    try:
        return datetime.strptime(raw.strip(), "%H:%M").time()
    except ValueError:
        return None


def parse_local_datetime(raw: str | None) -> datetime | None:
    """Parse `YYYY-MM-DDTHH:MM` (or date-only with fallback) safely."""
    if not raw:
        return None
    text = raw.strip()
    for fmt in ("%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            continue
    return None


def parse_positive_int(raw: str | None) -> int | None:
    """Parse a positive integer ID safely without raising ValueError."""
    if raw is None or not str(raw).strip().isdigit():
        return None
    val = int(str(raw).strip())
    return val if val > 0 else None


def parse_weekly_target(raw: str | None) -> tuple[float | None, str | None]:
    """Validate subject weekly study target hours (0 to 40, optional step 0.5)."""
    text = (raw or "").strip()
    if text == "":
        return 0.0, None
    try:
        val = float(text)
    except ValueError:
        return None, "Weekly target must be a number."
    if val < 0 or val > 40:
        return None, "Weekly target must be between 0 and 40 hours."
    return round(val, 2), None


def format_human_datetime(iso_text: str | None) -> str:
    """Format `YYYY-MM-DDTHH:MM` as e.g. `30 Dec 2026, 23:59`."""
    dt = parse_local_datetime(iso_text)
    if not dt:
        return iso_text or ""
    return dt.strftime("%d %b %Y, %H:%M")


def format_time_part(iso_text: str | None) -> str:
    """Return `HH:MM` part from an ISO datetime string."""
    dt = parse_local_datetime(iso_text)
    return dt.strftime("%H:%M") if dt else ""


def format_date_part(iso_text: str | None) -> str:
    """Return `YYYY-MM-DD` part from an ISO datetime string."""
    dt = parse_local_datetime(iso_text)
    return dt.strftime("%Y-%m-%d") if dt else ""

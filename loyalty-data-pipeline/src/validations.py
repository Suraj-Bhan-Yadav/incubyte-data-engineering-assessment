"""Row-level and batch-level validation rules."""
from __future__ import annotations

from datetime import date
from typing import Optional, Sequence

import pandas as pd

from src.ingestion import MAIN_FIELDS


TIERS = {"PLT", "GLD", "SLV"}
COUNTRY_MAP = {
    "USA": ("US", "TABLE_USA"),
    "US": ("US", "TABLE_USA"),
    "IND": ("IN", "TABLE_INDIA"),
    "IN": ("IN", "TABLE_INDIA"),
    "PHIL": ("PH", "TABLE_PHILIPPINES"),
    "PH": ("PH", "TABLE_PHILIPPINES"),
    "CAN": ("CA", "TABLE_CANADA"),
    "CA": ("CA", "TABLE_CANADA"),
    "AU": ("AU", "TABLE_AUSTRALIA"),
    "AUS": ("AU", "TABLE_AUSTRALIA"),
}
VALID_STATUSES = {"COMPLETED", "PENDING", "CANCELLED", "REVERSED"}


def validate_member(
    raw: dict,
    *,
    enrollment: Optional[date],
    flight: Optional[date],
    dob: Optional[date],
    as_of: date,
    date_issues: Sequence[Optional[str]],
) -> tuple[list[str], list[str], Optional[date], Optional[str], Optional[str]]:
    """Return errors, warnings, accepted DOB, ISO country and target table."""
    get = lambda key: (
        str(raw.get(key)).strip()
        if raw.get(key) not in (None, "") and not pd.isna(raw.get(key))
        else None
    )
    errors: list[str] = []
    warnings: list[str] = []
    member_id = get("member_id")
    name = get("member_name")
    tier = (get("tier_code") or "").upper()
    country = (get("country") or "").upper()
    iso_country, target_table = COUNTRY_MAP.get(country, (None, None))

    if not member_id:
        errors.append("MEMBER_ID_MISSING")
    elif len(member_id) > 18:
        errors.append("MEMBER_ID_TOO_LONG")
    elif not member_id.isalnum():
        errors.append("MEMBER_ID_BAD_CHARS")
    if not name:
        errors.append("MEMBER_NAME_MISSING")
    elif len(name) > 255:
        errors.append("MEMBER_NAME_TOO_LONG")
    if enrollment is None:
        errors.append("ENROLLMENT_DATE_MISSING_OR_INVALID")
    elif enrollment > as_of:
        errors.append("ENROLLMENT_DATE_IN_FUTURE")
    if target_table is None:
        errors.append("COUNTRY_UNMAPPED")
    if raw.get("source_system") == "MAIN" and raw.get("field_count") != len(MAIN_FIELDS):
        errors.append("FIELD_COUNT_MISMATCH")

    dob_raw = get("dob")
    if dob_raw and (dob is None or dob > as_of or age_on(dob, as_of) > 120):
        warnings.append("DOB_INVALID_OR_IMPOSSIBLE")
        dob = None
    if get("last_flight_date") and flight is None:
        warnings.append("FLIGHT_DATE_INVALID")
    if flight and enrollment and flight < enrollment:
        warnings.append("FLIGHT_BEFORE_ENROLLMENT")
    if flight and flight > as_of:
        warnings.append("FLIGHT_DATE_IN_FUTURE")
    if tier and tier not in TIERS:
        warnings.append("TIER_UNKNOWN")
    active = get("is_active")
    if active and active.upper() not in {"A", "I"}:
        warnings.append("ACTIVE_FLAG_UNKNOWN")
    if "AMBIGUOUS_COMPACT_DATE" in date_issues:
        warnings.append("AMBIGUOUS_COMPACT_DATE")
    if dob_raw and dob_raw.isdigit() and len(dob_raw) == 7:
        warnings.append("DOB_LEADING_ZERO_LOST")

    return errors, warnings, dob, iso_country, target_table


def age_on(dob: date, as_of: date) -> int:
    return as_of.year - dob.year - ((as_of.month, as_of.day) < (dob.month, dob.day))


def validate_redemption(txn: dict) -> list[str]:
    errors = []
    if not txn.get("txn_id"):
        errors.append("TXN_ID_MISSING")
    if not txn.get("member_id"):
        errors.append("MEMBER_ID_MISSING")
    txn_date = txn.get("txn_date")
    feed_date = txn.get("feed_date")
    if txn_date is None:
        errors.append("TXN_DATE_INVALID")
    elif feed_date and txn_date > feed_date:
        errors.append("TXN_DATE_AFTER_FEED_DATE")
    miles = txn.get("miles_redeemed")
    if not isinstance(miles, (int, float)) or isinstance(miles, bool) or miles <= 0:
        errors.append("MILES_NOT_POSITIVE")
    if txn.get("status") not in VALID_STATUSES:
        errors.append("STATUS_UNKNOWN")
    if not txn.get("partner"):
        errors.append("PARTNER_MISSING")
    return errors


def uniqueness_report(staged: pd.DataFrame) -> pd.DataFrame:
    """Return valid member rows whose business key occurs more than once."""
    valid = staged[staged.is_valid]
    duplicates = valid[valid.duplicated("member_id", keep=False)]
    return duplicates.sort_values(
        ["member_id", "source_file_date", "source_file_row"]
    )


def quarantine_id_collisions(staged: pd.DataFrame) -> pd.DataFrame:
    """Quarantine valid same-ID rows that represent different names."""
    staged = staged.copy()
    valid = staged[staged.is_valid]
    normalized_names = valid.assign(
        _name=valid.member_name.str.lower().str.strip()
    ).groupby("member_id")["_name"].nunique()
    collision_ids = set(normalized_names[normalized_names > 1].index)
    collision_rows = staged.index[
        staged.is_valid & staged.member_id.isin(collision_ids)
    ]
    for index in collision_rows:
        staged.at[index, "dq_errors"] = list(staged.at[index, "dq_errors"]) + [
            "MEMBER_ID_COLLISION"
        ]
        staged.at[index, "is_valid"] = False
    return staged

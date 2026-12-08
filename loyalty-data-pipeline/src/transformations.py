"""Typed transformations and the local reference implementation."""
from __future__ import annotations

from datetime import date, datetime
from typing import Optional

import pandas as pd

from src.ingestion import LAYOUTS
from src.validations import age_on, validate_member, validate_redemption


STALE_DAYS = 90


def _compact_mdy(value: str) -> tuple[Optional[date], bool]:
    if not (value.isdigit() and 6 <= len(value) <= 8):
        return None, False
    year, month_day = value[-4:], value[:-4]
    if len(month_day) == 4:
        splits = [(month_day[:2], month_day[2:])]
    elif len(month_day) == 3:
        splits = [(month_day[:1], month_day[1:]), (month_day[:2], month_day[2:])]
    else:
        splits = [(month_day[:1], month_day[1:])]

    candidates = []
    for month, day in splits:
        try:
            candidates.append(date(int(year), int(month), int(day)))
        except ValueError:
            continue
    return (candidates[0] if candidates else None), len(candidates) > 1


def parse_date(
    raw: object, fmt: str
) -> tuple[Optional[date], Optional[str]]:
    """Parse configured date formats without raising on invalid source values."""
    if raw is None:
        return None, "MISSING"
    value = str(raw).strip()
    if value == "" or value.upper() in {"NULL", "NA", "N/A", "NONE", "NAN"}:
        return None, "MISSING"
    if "#" in value:
        return None, "EXCEL_OVERFLOW"
    if fmt == "MDY_COMPACT":
        parsed, ambiguous = _compact_mdy(value)
        if parsed is None:
            return None, "INVALID_DATE"
        return parsed, "AMBIGUOUS_COMPACT_DATE" if ambiguous else None
    try:
        return datetime.strptime(value, fmt).date(), None
    except ValueError:
        return None, "INVALID_DATE"


def transform(frame: pd.DataFrame) -> pd.DataFrame:
    """Parse, validate and derive age/staleness for the input frame."""
    output = []
    for record in frame.to_dict("records"):
        layout = LAYOUTS[record["source_system"]]
        as_of: date = record["file_date"]

        def get(field: str) -> Optional[str]:
            value = record.get(field)
            if value is None or value == "" or pd.isna(value):
                return None
            return str(value).strip()

        enrollment, enrollment_issue = parse_date(
            get("enrollment_date"),
            layout.fmts.get("enrollment_date", "%Y%m%d"),
        )
        flight, flight_issue = parse_date(
            get("last_flight_date"),
            layout.fmts.get("last_flight_date", "%Y%m%d"),
        )
        dob, dob_issue = parse_date(get("dob"), layout.fmts.get("dob", "MDY_COMPACT"))
        errors, warnings, dob, iso_country, target_table = validate_member(
            record,
            enrollment=enrollment,
            flight=flight,
            dob=dob,
            as_of=as_of,
            date_issues=(enrollment_issue, flight_issue, dob_issue),
        )
        days_since_flight = (as_of - flight).days if flight else None
        output.append(
            {
                "member_id": get("member_id"),
                "member_name": get("member_name"),
                "enrollment_date": enrollment,
                "last_flight_date": flight,
                "tier_code": (get("tier_code") or "").upper() or None,
                "agent_name": get("agent_name"),
                "state": get("state"),
                "iso_country": iso_country,
                "target_table": target_table,
                "dob": dob,
                "is_active": get("is_active"),
                "age": age_on(dob, as_of) if dob else None,
                "days_since_flight": days_since_flight,
                "stale_member": (
                    True if days_since_flight is None else days_since_flight > STALE_DAYS
                ),
                "source_file_date": as_of,
                "source_file_row": record["file_row_number"],
                "dq_errors": errors,
                "dq_warnings": warnings,
                "is_valid": not errors,
            }
        )
    return pd.DataFrame(output)


def latest_per_member(staged: pd.DataFrame) -> pd.DataFrame:
    valid = staged[staged.is_valid].sort_values(
        ["source_file_date", "source_file_row"]
    )
    return valid.drop_duplicates("member_id", keep="last")


def apply_batch(tables: dict, staged: pd.DataFrame) -> dict:
    """Apply latest-wins records to local country tables and move changed countries."""
    locations = {}
    for table_name, frame in tables.items():
        for row in frame.itertuples():
            locations[row.member_id] = (
                table_name,
                (row.source_file_date, row.source_file_row),
            )

    for record in latest_per_member(staged).to_dict("records"):
        watermark = (record["source_file_date"], record["source_file_row"])
        current = locations.get(record["member_id"])
        if current and watermark < current[1]:
            continue
        if current and current[0] != record["target_table"]:
            previous = tables[current[0]]
            tables[current[0]] = previous[
                previous.member_id != record["member_id"]
            ]

        table_name = record["target_table"]
        target = tables.get(table_name, pd.DataFrame(columns=staged.columns))
        target = target[target.member_id != record["member_id"]]
        tables[table_name] = (
            pd.concat([target, pd.DataFrame([record])], ignore_index=True)
            if len(target)
            else pd.DataFrame([record])
        )
        locations[record["member_id"]] = (table_name, watermark)
    return tables


def flatten_redemptions(payload: object) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Flatten JSON feeds into accepted and rejected transaction rows."""
    if isinstance(payload, dict):
        payload = [payload]
    if not isinstance(payload, list):
        raise ValueError("Redemption JSON must be an object or a list of objects")

    good, rejected = [], []
    for record in payload:
        if not isinstance(record, dict):
            rejected.append({"errors": ["FEED_RECORD_NOT_OBJECT"], "payload": record})
            continue
        feed_date, _ = parse_date(record.get("feed_date"), "%Y%m%d")
        member_id = str(record.get("member_id") or "").strip()
        redemptions = record.get("redemptions") or []
        if not isinstance(redemptions, list):
            rejected.append(
                {"errors": ["REDEMPTIONS_NOT_ARRAY"], "payload": record}
            )
            continue

        for transaction in redemptions:
            if not isinstance(transaction, dict):
                rejected.append(
                    {"errors": ["TRANSACTION_NOT_OBJECT"], "payload": transaction}
                )
                continue
            txn_date, _ = parse_date(transaction.get("txn_date"), "%Y%m%d")
            txn = {
                "txn_id": transaction.get("txn_id"),
                "member_id": member_id,
                "txn_date": txn_date,
                "feed_date": feed_date,
                "partner": transaction.get("partner"),
                "miles_redeemed": transaction.get("miles_redeemed"),
                "status": str(transaction.get("status") or "").upper(),
            }
            errors = validate_redemption(txn)
            if errors:
                rejected.append({**txn, "errors": errors})
            else:
                good.append(txn)

    columns = [
        "txn_id",
        "member_id",
        "txn_date",
        "feed_date",
        "partner",
        "miles_redeemed",
        "status",
    ]
    accepted = pd.DataFrame(good, columns=columns)
    if not accepted.empty:
        accepted = (
            accepted.sort_values("feed_date")
            .drop_duplicates("txn_id", keep="last")
            .reset_index(drop=True)
        )
    return accepted, pd.DataFrame(rejected)


def join_redemptions(txns: pd.DataFrame, tables: dict) -> pd.DataFrame:
    """Left-join transactions to all country tables; keep unmatched transactions."""
    if tables:
        members = pd.concat(tables.values(), ignore_index=True)[
            ["member_id", "member_name", "tier_code", "iso_country"]
        ]
    else:
        members = pd.DataFrame(
            columns=["member_id", "member_name", "tier_code", "iso_country"]
        )
    joined = txns.merge(members, on="member_id", how="left")
    joined["is_orphan"] = joined["member_name"].isna()
    return joined

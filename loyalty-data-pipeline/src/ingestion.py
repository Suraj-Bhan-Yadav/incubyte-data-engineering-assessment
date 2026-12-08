"""Read source feeds while preserving identifiers and source row numbers."""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Mapping, Optional

import pandas as pd


MAIN_FIELDS = [
    "member_name",
    "member_id",
    "enrollment_date",
    "last_flight_date",
    "tier_code",
    "agent_name",
    "state",
    "country",
    "dob",
    "is_active",
]


@dataclass(frozen=True)
class Layout:
    name: str
    country: Optional[str]
    columns: Mapping[str, str]
    fmts: Mapping[str, str] = field(default_factory=dict)


LAYOUTS = {
    "AUS": Layout(
        "AUS",
        "AU",
        {
            "Unique ID": "member_id",
            "Member Name": "member_name",
            "Tier": "tier_code",
            "Tier Type": "tier_code",
            "Type": "member_type",
            "Date of Birth": "dob",
            "Date of Enrollment": "enrollment_date",
            "Date of Flight": "last_flight_date",
        },
        {
            "dob": "%Y-%m-%d",
            "enrollment_date": "%Y-%m-%d",
            "last_flight_date": "%Y-%m-%d",
        },
    ),
    "IND": Layout(
        "IND",
        "IN",
        {
            "ID": "member_id",
            "Name": "member_name",
            "DOB": "dob",
            "TierCode": "tier_code",
            "EnrollmentDate": "enrollment_date",
            "Individual or Corporate": "member_type",
            "Flight Date": "last_flight_date",
        },
        {
            "dob": "%d/%m/%Y",
            "enrollment_date": "%d/%m/%Y",
            "last_flight_date": "%d/%m/%Y",
        },
    ),
    "USA": Layout(
        "USA",
        "US",
        {
            "ID": "member_id",
            "Name": "member_name",
            "TierCode": "tier_code",
            "EnrollmentDate": "enrollment_date",
            "FlightDate": "last_flight_date",
        },
        {
            "dob": "MDY_COMPACT",
            "enrollment_date": "MDY_COMPACT",
            "last_flight_date": "MDY_COMPACT",
        },
    ),
    "MAIN": Layout(
        "MAIN",
        None,
        {},
        {
            "dob": "MDY_COMPACT",
            "enrollment_date": "%Y%m%d",
            "last_flight_date": "%Y%m%d",
        },
    ),
}


def read_main_file(path: str | Path, file_date: date) -> pd.DataFrame:
    """Read D-records from the pipe-delimited profile feed."""
    rows = []
    with Path(path).open(encoding="utf-8") as source:
        for row_number, line in enumerate(source, 1):
            line = line.rstrip("\r\n")
            if not line.startswith("|D|"):
                continue
            values = line[1:].split("|")[1:]
            record = dict(zip(MAIN_FIELDS, values))
            record.update(field_count=len(values), file_row_number=row_number)
            rows.append(record)

    frame = pd.DataFrame(rows)
    frame["source_system"] = "MAIN"
    frame["file_date"] = file_date
    return frame


def read_country_file(
    path: str | Path, source: str, file_date: date
) -> pd.DataFrame:
    """Read a configured CSV or Excel feed as strings so IDs keep leading zeros."""
    source = source.upper()
    if source not in LAYOUTS or source == "MAIN":
        raise ValueError(f"Unsupported country source: {source}")

    path = Path(path)
    layout = LAYOUTS[source]
    if path.suffix.lower() == ".csv":
        source_frame = pd.read_csv(path, dtype=str, keep_default_na=False)
    elif path.suffix.lower() in {".xlsx", ".xls"}:
        source_frame = pd.read_excel(path, dtype=str).fillna("")
    else:
        raise ValueError(f"Unsupported feed format: {path.suffix}")

    frame = source_frame.rename(columns=layout.columns)
    keep = list(
        dict.fromkeys(name for name in layout.columns.values() if name in frame.columns)
    )
    frame = frame[keep].copy()
    frame["country"] = layout.country
    frame["source_system"] = source
    frame["file_date"] = file_date
    frame["file_row_number"] = range(2, len(frame) + 2)
    frame["field_count"] = len(layout.columns)
    return frame


def read_redemption_file(path: str | Path) -> object:
    """Load a JSON redemption feed."""
    with Path(path).open(encoding="utf-8") as source:
        return json.load(source)

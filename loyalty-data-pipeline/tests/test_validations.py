from datetime import date

import pandas as pd

from src.transformations import transform
from src.validations import quarantine_id_collisions, uniqueness_report


def _member(member_id, name, row):
    return {
        "member_name": name,
        "member_id": member_id,
        "enrollment_date": "20200101",
        "last_flight_date": "",
        "tier_code": "GLD",
        "country": "USA",
        "dob": "03051985",
        "is_active": "A",
        "field_count": 10,
        "file_row_number": row,
        "source_system": "MAIN",
        "file_date": date(2024, 1, 15),
    }


def test_same_id_with_different_names_is_quarantined():
    staged = transform(
        pd.DataFrame([_member("1", "Ari", 2), _member("1", "Bea", 3)])
    )

    result = quarantine_id_collisions(staged)

    assert not result.is_valid.any()
    assert all("MEMBER_ID_COLLISION" in errors for errors in result.dq_errors)


def test_uniqueness_report_only_includes_valid_duplicate_keys():
    staged = transform(
        pd.DataFrame(
            [
                _member("1", "Ari", 2),
                _member("1", "Ari", 3),
                _member("", "Invalid", 4),
            ]
        )
    )

    assert len(uniqueness_report(staged)) == 2

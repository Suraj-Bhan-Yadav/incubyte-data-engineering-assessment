from datetime import date

from src.ingestion import read_country_file, read_main_file


def test_csv_ingestion_preserves_identifier_as_text(tmp_path):
    source = tmp_path / "USA.csv"
    source.write_text(
        "ID,Name,TierCode,EnrollmentDate,FlightDate\n"
        "000123,Sam,PLT,6152022,8202022\n",
        encoding="utf-8",
    )

    frame = read_country_file(source, "USA", date(2024, 1, 15))

    assert frame.loc[0, "member_id"] == "000123"
    assert frame.loc[0, "file_row_number"] == 2
    assert frame.loc[0, "source_system"] == "USA"


def test_excel_ingestion_reads_excel_source(tmp_path):
    import pandas as pd

    source = tmp_path / "AUS.xlsx"
    pd.DataFrame(
        [
            {
                "Unique ID": "0007",
                "Member Name": "Ari",
                "Tier": "GLD",
                "Type": "I",
                "Date of Birth": "1985-03-05",
                "Date of Enrollment": "2020-01-01",
                "Date of Flight": "",
            }
        ]
    ).to_excel(source, index=False)

    frame = read_country_file(source, "AUS", date(2024, 1, 15))

    assert frame.loc[0, "member_id"] == "0007"
    assert frame.loc[0, "member_name"] == "Ari"


def test_main_feed_skips_header_and_keeps_physical_row_number(tmp_path):
    source = tmp_path / "members.psv"
    source.write_text(
        "|H|Member_Name|Member_Id\n"
        "|D|Ari|0007|20200101|20230101|GLD|Agent|CA|USA|03051985|A\n",
        encoding="utf-8",
    )

    frame = read_main_file(source, date(2024, 1, 15))

    assert len(frame) == 1
    assert frame.loc[0, "member_id"] == "0007"
    assert frame.loc[0, "file_row_number"] == 2

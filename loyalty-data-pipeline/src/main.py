"""Command-line runner for the local Loyalty Data Pipeline."""
from __future__ import annotations

import argparse
from datetime import date
from pathlib import Path

import pandas as pd

from src.ingestion import read_country_file, read_main_file, read_redemption_file
from src.transformations import apply_batch, flatten_redemptions, join_redemptions, transform
from src.validations import quarantine_id_collisions


PROJECT_ROOT = Path(__file__).resolve().parents[1]


def _country_path(data_dir: Path, source: str) -> Path:
    for extension in (".xlsx", ".csv"):
        candidate = data_dir / f"{source}{extension}"
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Expected {source}.xlsx or {source}.csv in {data_dir}"
    )


def _main_feed_path(data_dir: Path) -> Path:
    for filename in ("member_profiles.psv", "member_profiles.text", "members_20240115.txt"):
        candidate = data_dir / filename
        if candidate.is_file():
            return candidate
    raise FileNotFoundError(
        f"Expected a pipe-delimited member profile file in {data_dir}"
    )


def run_pipeline(data_dir: Path, as_of: date) -> dict[str, int]:
    """Run all supplied member feeds and the redemption JSON through the demo ETL."""
    frames = [read_main_file(_main_feed_path(data_dir), as_of)]
    for source in ("AUS", "IND", "USA"):
        frames.append(read_country_file(_country_path(data_dir, source), source, as_of))

    staged = quarantine_id_collisions(transform(pd.concat(frames, ignore_index=True)))
    country_tables = apply_batch({}, staged)
    redemptions, rejected_redemptions = flatten_redemptions(
        read_redemption_file(data_dir / "redemption.json")
    )
    joined = join_redemptions(redemptions, country_tables)
    return {
        "member_rows": len(staged),
        "member_rejected": int((~staged.is_valid).sum()),
        "member_id_collisions": int(
            staged.dq_errors.map(lambda errors: "MEMBER_ID_COLLISION" in errors).sum()
        ),
        "redemptions_loaded": len(redemptions),
        "redemptions_rejected": len(rejected_redemptions),
        "orphan_redemptions": int(joined.is_orphan.sum()),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data-dir",
        type=Path,
        default=PROJECT_ROOT / "data",
        help="Directory containing the assessment feeds",
    )
    parser.add_argument(
        "--as-of",
        type=date.fromisoformat,
        required=True,
        help="ISO feed date used for reproducible age and stale calculations",
    )
    args = parser.parse_args(argv)
    metrics = run_pipeline(args.data_dir, args.as_of)
    for name, value in metrics.items():
        print(f"{name}: {value}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

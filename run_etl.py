"""Launch the local ETL CLI from the repository root.

The project modules live in a subdirectory so imports work the same way whether
the CLI is started here or directly with ``python -m src.main`` from the
project directory.
"""
from pathlib import Path
import sys


def main() -> int:
    """Delegate command-line parsing and ETL execution to the project package."""
    project_dir = Path(__file__).resolve().parent / "loyalty-data-pipeline"
    if not project_dir.is_dir():
        raise FileNotFoundError(f"ETL project directory not found: {project_dir}")

    # Put the project root first so local modules resolve without installation.
    sys.path.insert(0, str(project_dir))
    from src.main import main as run_etl

    return run_etl()


if __name__ == "__main__":
    raise SystemExit(main())

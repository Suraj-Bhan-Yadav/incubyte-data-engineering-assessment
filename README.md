# Loyalty Data Pipeline

The runnable project is in [`loyalty-data-pipeline/`](./loyalty-data-pipeline/).
It contains the `data/`, `sql/`, `src/`, `tests/`, and `docs/` layout, plus its
dependency manifest and detailed run instructions in
[`loyalty-data-pipeline/README.md`](./loyalty-data-pipeline/README.md).
The complete walkthrough is in
[`loyalty-data-pipeline/docs/STEP_BY_STEP.md`](./loyalty-data-pipeline/docs/STEP_BY_STEP.md).

The implementation provides a local Python reference pipeline and a
batch-oriented Snowflake SQL path. The included AUS example is CSV; no XLSX
workbook or production SharePoint feeds are included.

Run the local suite from the project directory:

```bash
cd loyalty-data-pipeline
python3 -m pip install -r requirements.txt
python3 -m pytest -q
python3 ../run_etl.py --as-of 2026-12-08
```

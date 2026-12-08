# Loyalty Data Pipeline

A small, reproducible data-engineering assessment project with a local Python
reference pipeline and Snowflake SQL for bulk loading, validation, and curated
tables. The repository history and source dates are not modified; this README
describes the project as it exists.

## Project layout

```text
data/
  AUS.csv                 # supplied sample format; not an XLSX workbook
  IND.csv
  USA.csv
  member_profiles.text    # pipe-delimited main profile feed
  redemption.json
sql/
  01_schema_setup.sql
  02_member_ingest_and_stage.sql
  03_member_upsert.sql
  04_redemption_ingest.sql
  05_quality_gate.sql
  06_batch_runbook.sql
src/
  ingestion.py
  transformations.py
  validations.py
  main.py
tests/
  test_ingestion.py
  test_transformations.py
  test_validations.py
docs/
  architecture.md
requirements.txt
```

For the full local and Snowflake walkthrough, see
[`docs/STEP_BY_STEP.md`](docs/STEP_BY_STEP.md).

`src/ingestion.py` supports CSV and Excel country feeds. The checked-in AUS
example is CSV because no `AUS.xlsx` was supplied; add the actual workbook to
`data/` when available. Excel input requires `openpyxl`.

## Run locally

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python -m pytest -q
python -m src.main --as-of 2026-12-08
```

The explicit `--as-of` date makes age and stale-member calculations
reproducible. The sample country files reuse IDs across countries; those rows
are quarantined as collisions rather than silently overwriting one another.

## Snowflake load path

The Snowflake scripts are the scalable warehouse implementation. Upload the
source files to the internal stage paths used in
`sql/02_member_ingest_and_stage.sql` and set `batch_id` and `file_date` once in
the Snowflake session using `sql/06_batch_runbook.sql`. Run every script in
the same worksheet/session:

1. `01_schema_setup.sql` once (or again safely; durable tables use
   `IF NOT EXISTS`).
2. `02_member_ingest_and_stage.sql` to bulk-copy member files and stage only
   the selected batch.
3. `05_quality_gate.sql` to audit member staging and stop on blocking failures.
4. `03_member_upsert.sql` to MERGE the latest valid members and move changed
   countries without scanning each country table to discover a member's
   location. Run it only if the DQ gate succeeds.
5. `04_redemption_ingest.sql` to copy JSON, flatten transactions, and
   quarantine invalid transactions.

`06_batch_runbook.sql` contains operational guidance and the ordered run
sequence. It does not create placeholder tasks that call undefined procedures.
The SQL is a reference implementation and has not been executed against a
Snowflake account in this environment.

## Load-performance choices

- Use Snowflake `COPY INTO` to parallelize staged-file loads; avoid row-by-row
  inserts from Python.
- Load raw values as strings, then apply set-based, batch-filtered SQL.
- Keep the transformation and audit queries restricted by `batch_id`.
- Deduplicate source rows with `ROW_NUMBER()` before `MERGE`, so each target key
  has at most one source row.
- Use a member-location table to route country moves; only loop over the small
  set of country targets, not individual members.
- Durable tables use `CREATE TABLE IF NOT EXISTS`; rerunning DDL will not erase
  previously loaded data.
- Landing and core tables do not receive speculative clustering keys. Snowflake
  clustering has maintenance cost; add it only after query-profile evidence
  shows poor micro-partition pruning at production volume.
- Retain staged files and use `FORCE=FALSE` for normal loads. COPY load history
  helps prevent accidental file replays; the batch-scoped staging transaction
  makes transformation retries repeatable.
- Reuse warehouse sessions and execute the batch as a short ordered script;
  provisioning DDL is separated from per-batch DML to avoid repeated schema
  work in the hot path.
- Broad duplicate scans are documented as periodic integrity checks rather
  than being run across all history on every batch.

## Data assumptions

- `member_id` is the business key; names are not unique.
- Latest record ordering uses feed date and source row number. Late older files
  do not replace newer member records.
- `stale_member` means more than 90 days since the last flight; a missing flight
  date is treated as stale in this sample solution.
- Compact US dates can be ambiguous. Such dates are flagged; confirm the source
  convention before production use.
- Input feeds are assessment examples, not production data. The original
  SharePoint files were not available when the sample pipeline was prepared.

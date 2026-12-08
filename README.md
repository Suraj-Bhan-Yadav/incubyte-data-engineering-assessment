# Loyalty Data Pipeline: step-by-step guide

This guide documents the code and files currently in this project. The Python
pipeline is a local reference implementation; the Snowflake SQL path performs
the warehouse load. The local Python command does not connect to Snowflake.

## 1. Understand the repository layout

From `loyalty-data-pipeline/`:

```text
data/        Sample member and redemption feeds
docs/        Architecture and operating guides
sql/         Snowflake schema, batch load, quality gate, and runbook
src/         Python ingestion, transformation, validation, and CLI modules
tests/       Tests for ingestion, transformations, and validation rules
requirements.txt
```

The root-level [`run_etl.py`](../../run_etl.py) is a convenience launcher. It
adds this project directory to Python's import path and delegates to
`src.main`. The project-local equivalent is `python -m src.main`.

## 2. Check the input files

The sample `data/` directory currently contains:

- `member_profiles.text`: pipe-delimited profile records.
- `AUS.csv`, `IND.csv`, `USA.csv`: country feeds in their respective layouts.
- `redemption.json`: redemption transactions grouped by member.

`src.ingestion.read_country_file` also accepts `.xlsx` and `.xls` inputs. Put
the actual workbook at `data/AUS.xlsx` if available; the checked-in AUS sample
is a CSV, not a renamed workbook. Snowflake `COPY INTO` does not read Excel
workbooks, so convert Excel input to CSV or Parquet before staging it.

Keep member IDs as text to preserve leading zeroes. Review each country
feed's column names and date conventions before using a new source layout.

## 3. Set up Python

Use Python 3.10 or later. From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

If running from the parent workspace directory instead, the project-local
environment is at `loyalty-data-pipeline/.venv`.

## 4. Run the tests

From `loyalty-data-pipeline/`:

```bash
python -m pytest -q
```

The tests cover feed parsing, identifier preservation, Excel/CSV ingestion,
date handling, age and stale-member calculations, duplicate-key handling,
country moves, redemption flattening, and invalid-row quarantine.

## 5. Run the local reference pipeline

From `loyalty-data-pipeline/`:

```bash
python -m src.main --as-of 2026-12-08
```

Or, from the parent workspace directory:

```bash
python run_etl.py --as-of 2026-12-08
```

Use an ISO date for `--as-of`; it anchors age and stale-member calculations
and makes repeated runs deterministic. To use another feed directory:

```bash
python -m src.main --data-dir /absolute/path/to/data --as-of 2026-12-08
```

The local command prints row counts for accepted/rejected profiles,
member-ID collisions, accepted/rejected redemptions, and orphan redemptions.
The sample feeds intentionally include anomalies and repeated member IDs, so
nonzero rejects are expected. This pandas reference pipeline loads its input
frames into memory; use the Snowflake path for larger volumes.
The `--as-of` date controls derived age/staleness; it does not rewrite the
historical `feed_date` embedded in `data/redemption.json`.

## 6. Follow the Python architecture

1. `src/ingestion.py` reads pipe-delimited, CSV, Excel, and JSON sources. It
   attaches source-system/date/row metadata and keeps identifiers as strings.
2. `src/transformations.py` parses source dates, derives age and staleness,
   resolves the latest member row, applies country changes, flattens redemption
   JSON, and joins redemption rows back to current members.
3. `src/validations.py` applies member/transaction rules, reports duplicate
   keys, and quarantines same-ID/different-name collisions.
4. `src/main.py` coordinates those modules and exposes the `--data-dir` and
   `--as-of` CLI arguments.

The command is useful for local behavior checks. It is not a Snowflake client
and does not upload files or execute SQL.

## 7. Prepare a Snowflake session

Before loading:

1. Use a Snowflake role with database/schema/table creation and stage/file
   loading permissions.
2. Create or select a warehouse and database. The scripts use the `SKYPOINTS`
   database.
3. Create/configure the internal stage `RAW.MEMBER_STAGE`.
4. Upload files under the paths expected by the SQL:
   `main/`, `aus/`, `ind/`, `usa/`, and `redemptions/`.
5. Ensure staged CSV headers and column order match the mappings in
   `sql/02_member_ingest_and_stage.sql`.

Use SnowSQL or an approved Snowflake upload workflow to stage local files.
Do not put passwords, private keys, or tokens in these scripts or commit them
to source control.

## 8. Run the Snowflake scripts in order

Execute all scripts in one Snowflake session so session variables remain
available:

1. Open `sql/06_batch_runbook.sql` and set a unique `batch_id` plus the
   business `file_date`. Run its `USE DATABASE` and `SET` statements first.
2. Run `sql/01_schema_setup.sql` to create schemas, reference data, landing,
   staging, and curated tables. It uses idempotent table creation and MERGEs
   reference rows.
3. Run `sql/02_member_ingest_and_stage.sql` to bulk-copy member files into
   RAW, parse and derive fields in one set-based insert, and record row-level
   DQ errors/warnings. Do not edit batch variables in this script; it reads
   the session values from step 1.
4. Run `sql/05_quality_gate.sql`. If the gate raises an error, inspect
   `DQ.DQ_RESULT` and the staged row errors; stop before the country MERGE.
5. If the gate passes, run `sql/03_member_upsert.sql`. It selects the latest
   valid source row per member, checks the watermark, moves country changes,
   and updates `CORE.MEMBER_LOCATION`.
6. Run `sql/04_redemption_ingest.sql` to copy JSON, flatten transaction arrays,
   quarantine invalid transactions, and MERGE valid transactions by `txn_id`.

The numbered scripts are separate files: execute them in the same worksheet
session rather than assuming a worksheet automatically includes other files.
For routine batches, set a new batch ID and feed date in the runbook. Do not
set `FORCE=TRUE` unless a deliberate file replay is required.

## 9. Review the Snowflake results

- Member staging and row-level DQ: `STG.MEMBER_STG`.
- Batch DQ metrics and gate outcome: `DQ.DQ_RESULT`.
- Rejected redemption transactions: `STG.REDEMPTION_REJECT`.
- Current country members: `CORE.TABLE_USA`, `CORE.TABLE_INDIA`, and the other
  country tables created by the schema script.
- Current member location: `CORE.MEMBER_LOCATION`.
- Flattened redemption facts and member join view: `CORE.REDEMPTION_TXN` and
  `CORE.V_REDEMPTION_WITH_MEMBER`.

The load SQL was not run against a Snowflake account here. Validate SQL syntax,
grants, stage configuration, and query profiles in a non-production Snowflake
environment before scheduling it.

## 10. Performance and operating guidance

- Use `COPY INTO` for file ingestion rather than Python row-by-row inserts.
- Keep each stage/transform/audit operation scoped to the current `batch_id`.
- The staging statement computes `is_valid` during insertion rather than
  scanning the newly inserted batch again for an `UPDATE`.
- The member procedure projects only needed columns into its batch table and
  loops over distinct affected country tables, not individual members.
- `ROW_NUMBER()` reduces each `MERGE` source to one row per business key.
- No clustering keys are enabled by default. Add clustering only when
  Snowflake query profiles show a meaningful pruning problem that outweighs
  reclustering cost.
- Use a unique batch ID and preserve source files for replay/audit. A retry of
  the same batch replaces batch staging/audit rows rather than appending
  duplicate staging records.

## 11. Common issues

- **Missing feed:** confirm `--data-dir` and required filenames. The local CLI
  expects one pipe profile feed, AUS/IND/USA country feeds, and
  `redemption.json`.
- **Missing XLSX reader:** install project requirements, which include
  `openpyxl`; do not change a CSV file's extension to `.xlsx`.
- **Date warnings/rejects:** verify each source's date format and the configured
  layout before changing the parser.
- **Member-ID collisions:** same IDs with different names are quarantined.
  Confirm the true business key with the source owner; do not silently choose
  one person.
- **Snowflake DQ gate failure:** inspect the current batch in `STG.MEMBER_STG`
  and `DQ.DQ_RESULT`; fix or explicitly disposition the source issue before
  calling the country-upsert procedure.
- **Duplicate file load:** normal loads use `FORCE=FALSE`; use a new batch ID
  for new data and intentionally manage Snowflake COPY history for replays.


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
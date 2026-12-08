# ETL architecture

```text
CSV / XLSX / pipe-delimited / JSON files
        |
        v
Python ingestion (preserve text IDs, attach source row metadata)
        |
        +--> Local reference path: transform -> validate -> country tables
        |
        +--> Snowflake path: internal stage -> COPY INTO RAW -> batch-scoped STG
                                                       |
                                                       v
                              row and batch quality gate -> CORE country MERGEs
                                                       |
                                                       +--> JSON FLATTEN -> redemption facts
```

## Snowflake execution model

1. `RAW` stores source values and file/batch metadata without premature type
   conversion.
2. `STG` parses dates, derives age/staleness, and records blocking errors and
   non-blocking warnings.
3. The batch DQ gate records reconciliation and quality metrics before curated
   members are changed.
4. `CORE.MEMBER_LOCATION` records the current target table and watermark. The
   country procedure deduplicates the batch, compares the watermark, moves a
   member if their country changed, and merges only the relevant country slice.
5. Redemption JSON is flattened with `LATERAL FLATTEN`; transactions are
   upserted by transaction ID so later status changes can be applied.

## Operational notes

- `COPY INTO` and set-based SQL are intended to do warehouse-scale work;
  Python provides local behavior checks and source-format normalization.
- Excel files must be converted to CSV/Parquet before using Snowflake `COPY
  INTO`; Snowflake COPY does not ingest `.xlsx` directly. Python's ingestion
  module can read Excel if a supplied workbook is available.
- The scripts are batch-oriented and require stage paths, file formats, grants,
  a warehouse, and the Snowflake account's credentials to be configured by the
  operator.
- Automated Snowpipe/task deployment is intentionally not fabricated in the
  SQL. Add it only after procedures, error handling, notifications, and
  idempotency have been deployed and exercised in the target account.

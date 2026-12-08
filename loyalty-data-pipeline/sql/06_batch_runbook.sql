-- 06_batch_runbook.sql
-- Operational run sequence for the batch-oriented Snowflake ETL.
-- Execute in one Snowflake session so the session variables remain available.
-- Configure RAW.MEMBER_STAGE and its subpaths before running the load scripts.

USE DATABASE SKYPOINTS;

-- Supply a unique batch ID and the business date represented by these files.
SET batch_id = 'B20261208_01';
SET file_date = '2026-12-08'::DATE;

-- Upload source files to the paths expected by
-- 02_member_ingest_and_stage.sql and 04_redemption_ingest.sql, for example:
--   @RAW.MEMBER_STAGE/main/
--   @RAW.MEMBER_STAGE/aus/
--   @RAW.MEMBER_STAGE/ind/
--   @RAW.MEMBER_STAGE/usa/
--   @RAW.MEMBER_STAGE/redemptions/
-- Snowflake COPY does not ingest XLSX files; convert workbooks to CSV or
-- Parquet before upload.

-- Run these scripts in this order in the same session:
--   01_schema_setup.sql
--   02_member_ingest_and_stage.sql
--   05_quality_gate.sql
--   03_member_upsert.sql
--   04_redemption_ingest.sql
--
-- The DQ gate is intentionally before the country MERGE. If it raises, stop
-- and investigate DQ.DQ_RESULT; do not continue to curated-table changes.

-- For scheduled production execution, deploy real stored procedures around
-- each batch step and add Snowpipe/Tasks only after validating their retry,
-- notification, and batch-watermark behavior in the target Snowflake account.

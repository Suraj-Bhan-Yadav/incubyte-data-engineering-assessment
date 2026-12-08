-- =====================================================================
-- 01_schema_setup.sql  |  Loyalty member pipeline  |  Snowflake
-- Layers:  RAW (as-received, all strings)  ->  STG (typed, derived, DQ-flagged)
--          ->  CORE (one table per country + redemption facts)  |  DQ (config + audit)
-- Create durable tables idempotently; seed small reference tables with MERGE.
-- Avoid speculative clustering on write-heavy tables until query profiles justify it.
-- =====================================================================
CREATE DATABASE IF NOT EXISTS SKYPOINTS;
USE DATABASE SKYPOINTS;
CREATE SCHEMA IF NOT EXISTS RAW;
CREATE SCHEMA IF NOT EXISTS STG;
CREATE SCHEMA IF NOT EXISTS CORE;
CREATE SCHEMA IF NOT EXISTS DQ;

-- ---------- Config / reference ----------
CREATE TABLE IF NOT EXISTS DQ.COUNTRY_MAP (       -- many raw spellings -> one ISO code -> one target table
  raw_country   VARCHAR(10) NOT NULL,
  iso_country   CHAR(2)     NOT NULL,
  target_table  VARCHAR(60) NOT NULL              -- e.g. TABLE_INDIA
);
MERGE INTO DQ.COUNTRY_MAP t
USING (
  SELECT column1 AS raw_country, column2 AS iso_country, column3 AS target_table
  FROM VALUES
    ('USA','US','TABLE_USA'),('US','US','TABLE_USA'),
    ('IND','IN','TABLE_INDIA'),('IN','IN','TABLE_INDIA'),
    ('PHIL','PH','TABLE_PHILIPPINES'),('PH','PH','TABLE_PHILIPPINES'),
    ('CAN','CA','TABLE_CANADA'),('CA','CA','TABLE_CANADA'),
    ('AU','AU','TABLE_AUSTRALIA'),('AUS','AU','TABLE_AUSTRALIA')
) s ON t.raw_country = s.raw_country
WHEN MATCHED THEN UPDATE SET iso_country=s.iso_country, target_table=s.target_table
WHEN NOT MATCHED THEN INSERT (raw_country, iso_country, target_table)
  VALUES (s.raw_country, s.iso_country, s.target_table);

CREATE TABLE IF NOT EXISTS DQ.TIER_REF (tier_code CHAR(5) PRIMARY KEY);
MERGE INTO DQ.TIER_REF t
USING (SELECT column1 AS tier_code FROM VALUES ('PLT'),('GLD'),('SLV')) s
  ON t.tier_code = s.tier_code
WHEN NOT MATCHED THEN INSERT (tier_code) VALUES (s.tier_code);

-- Each source layout sends dates differently; parsing is driven by this table, not by guesswork
CREATE TABLE IF NOT EXISTS DQ.SOURCE_DATE_FORMAT (
  source_system VARCHAR(10), enroll_fmt VARCHAR(20), flight_fmt VARCHAR(20), dob_fmt VARCHAR(20), default_country VARCHAR(10));
MERGE INTO DQ.SOURCE_DATE_FORMAT t
USING (
  SELECT column1 AS source_system, column2 AS enroll_fmt, column3 AS flight_fmt,
         column4 AS dob_fmt, column5 AS default_country
  FROM VALUES
    ('MAIN','YYYYMMDD','YYYYMMDD','MDY_COMPACT',NULL),
    ('AUS','YYYY-MM-DD','YYYY-MM-DD','YYYY-MM-DD','AU'),
    ('IND','DD/MM/YYYY','DD/MM/YYYY','DD/MM/YYYY','IN'),
    ('USA','MDY_COMPACT','MDY_COMPACT','MDY_COMPACT','US')
) s ON t.source_system = s.source_system
WHEN MATCHED THEN UPDATE SET enroll_fmt=s.enroll_fmt, flight_fmt=s.flight_fmt,
  dob_fmt=s.dob_fmt, default_country=s.default_country
WHEN NOT MATCHED THEN INSERT (source_system,enroll_fmt,flight_fmt,dob_fmt,default_country)
  VALUES (s.source_system,s.enroll_fmt,s.flight_fmt,s.dob_fmt,s.default_country);

-- ---------- RAW / landing: strings keep parsing errors out of the COPY hot path ----------
CREATE TABLE IF NOT EXISTS RAW.MEMBER_FILE_RAW (
  batch_id           VARCHAR(40)   NOT NULL,
  source_system      VARCHAR(10)   NOT NULL,         -- MAIN | AUS | IND | USA
  file_name          VARCHAR(500)  NOT NULL,
  file_date          DATE          NOT NULL,         -- business date of the feed (from file name)
  file_row_number    NUMBER        NOT NULL,
  load_ts            TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP(),
  field_count        NUMBER,                         -- detects shifted / missing columns
  member_name        VARCHAR, member_id VARCHAR, enrollment_date VARCHAR, last_flight_date VARCHAR,
  tier_code          VARCHAR, agent_name VARCHAR, state VARCHAR, country VARCHAR,
  post_code          VARCHAR, dob VARCHAR, is_active VARCHAR, member_type VARCHAR
);

CREATE TABLE IF NOT EXISTS RAW.REDEMPTION_FEED_RAW (
  batch_id VARCHAR(40), file_name VARCHAR(500), file_row_number NUMBER,
  load_ts TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP(), payload VARIANT
);

-- ---------- STG: typed + derived + DQ flags ----------
CREATE TABLE IF NOT EXISTS STG.MEMBER_STG (
  batch_id VARCHAR(40), source_system VARCHAR(10), file_name VARCHAR(500), file_date DATE, file_row_number NUMBER,
  member_id        VARCHAR(18),
  member_name      VARCHAR(255),
  enrollment_date  DATE,
  last_flight_date DATE,
  tier_code        CHAR(5),
  agent_name       VARCHAR(255),
  state            VARCHAR(5),
  raw_country      VARCHAR(10),
  iso_country      CHAR(2),
  target_table     VARCHAR(60),
  post_code        VARCHAR(5),               -- spec says INT; VARCHAR keeps leading zeros
  dob              DATE,
  is_active        CHAR(1),
  member_type      CHAR(1),                  -- I / C (IND feed only)
  age              NUMBER(3,0),              -- derived
  days_since_flight NUMBER,                  -- derived
  stale_member     BOOLEAN,                  -- derived: > 90 days since last flight
  dq_errors        ARRAY,                    -- blocking  -> row rejected
  dq_warnings      ARRAY,                    -- non-blocking -> row loaded, bad field nulled
  is_valid         BOOLEAN,
  stg_load_ts      TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

-- ---------- CORE: country targets (template + LIKE clones) ----------
CREATE TABLE IF NOT EXISTS CORE.MEMBER_TEMPLATE (
  member_id        VARCHAR(18)  NOT NULL PRIMARY KEY,   -- NOTE: spec marks Member Name as key; see README
  member_name      VARCHAR(255) NOT NULL,
  enrollment_date  DATE         NOT NULL,
  last_flight_date DATE,
  tier_code        CHAR(5),
  agent_name       VARCHAR(255),
  state            VARCHAR(5),
  iso_country      CHAR(2),
  post_code        VARCHAR(5),
  dob              DATE,
  age              NUMBER(3,0),
  is_active        CHAR(1),
  stale_member     BOOLEAN,
  member_type      CHAR(1),
  source_file_date DATE         NOT NULL,                -- "latest record wins" watermark
  source_file_row  NUMBER       NOT NULL,
  updated_ts       TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

CREATE TABLE IF NOT EXISTS CORE.TABLE_USA         LIKE CORE.MEMBER_TEMPLATE;
CREATE TABLE IF NOT EXISTS CORE.TABLE_INDIA       LIKE CORE.MEMBER_TEMPLATE;
CREATE TABLE IF NOT EXISTS CORE.TABLE_PHILIPPINES LIKE CORE.MEMBER_TEMPLATE;
CREATE TABLE IF NOT EXISTS CORE.TABLE_CANADA      LIKE CORE.MEMBER_TEMPLATE;
CREATE TABLE IF NOT EXISTS CORE.TABLE_AUSTRALIA   LIKE CORE.MEMBER_TEMPLATE;

-- The location map routes country moves directly to the prior table, avoiding
-- repeated member-ID discovery scans across every country table.
CREATE TABLE IF NOT EXISTS CORE.MEMBER_LOCATION (
  member_id VARCHAR(18) PRIMARY KEY, target_table VARCHAR(60), source_file_date DATE, source_file_row NUMBER);

-- Country-agnostic view (used for joins). Regenerate if a country table is added.
CREATE OR REPLACE VIEW CORE.V_MEMBER_ALL AS
  SELECT * FROM CORE.TABLE_USA         UNION ALL SELECT * FROM CORE.TABLE_INDIA
  UNION ALL SELECT * FROM CORE.TABLE_PHILIPPINES UNION ALL SELECT * FROM CORE.TABLE_CANADA
  UNION ALL SELECT * FROM CORE.TABLE_AUSTRALIA;

-- ---------- CORE: flattened redemptions ----------
CREATE TABLE IF NOT EXISTS CORE.REDEMPTION_TXN (
  txn_id         VARCHAR(40) NOT NULL PRIMARY KEY,
  member_id      VARCHAR(18) NOT NULL,
  txn_date       DATE,
  feed_date      DATE,
  partner        VARCHAR(100),
  miles_redeemed NUMBER(12,0),
  status         VARCHAR(20),
  source_file    VARCHAR(500),
  source_file_row NUMBER,
  updated_ts     TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP()
);

CREATE TABLE IF NOT EXISTS STG.REDEMPTION_REJECT (txn_id VARCHAR, member_id VARCHAR, errors ARRAY, payload VARIANT, batch_id VARCHAR, ts TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP());

-- ---------- DQ audit ----------
CREATE TABLE IF NOT EXISTS DQ.DQ_RESULT (
  batch_id VARCHAR, check_name VARCHAR, severity VARCHAR, failed_rows NUMBER, total_rows NUMBER, run_ts TIMESTAMP_NTZ DEFAULT CURRENT_TIMESTAMP());

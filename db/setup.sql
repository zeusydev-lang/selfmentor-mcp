-- One-time setup for a native Postgres server (this machine: Postgres 18 on port 5433).
-- Creates the pulsar login role, the pulsar and pulsar_test databases, and pg_trgm in both.
-- Safe to run again: it skips anything that already exists.
--
-- Run as the postgres superuser, choosing a password for the pulsar role:
--   psql -h localhost -p 5433 -U postgres -v pulsar_password='choose-a-password' -f db/setup.sql
-- Then put the same password in DATABASE_URL and TEST_DATABASE_URL in .env.

\set ON_ERROR_STOP on

-- psql won't expand variables inside a DO block, so stash the password in a setting first.
-- \gset keeps the password off the screen.
SELECT set_config('pulsar.password', :'pulsar_password', false) AS stashed \gset

DO $$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'pulsar') THEN
    EXECUTE format('CREATE ROLE pulsar LOGIN PASSWORD %L', current_setting('pulsar.password'));
  END IF;
END
$$;

-- CREATE DATABASE can't run inside DO, so build the statements and run them with \gexec.
SELECT 'CREATE DATABASE pulsar OWNER pulsar'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'pulsar') \gexec
SELECT 'CREATE DATABASE pulsar_test OWNER pulsar'
WHERE NOT EXISTS (SELECT 1 FROM pg_database WHERE datname = 'pulsar_test') \gexec

-- Enable pg_trgm now, while connected as the superuser. (It's a trusted extension, so the
-- migration's CREATE EXTENSION IF NOT EXISTS would also work as the database owner.)
\connect pulsar
CREATE EXTENSION IF NOT EXISTS pg_trgm;
\connect pulsar_test
CREATE EXTENSION IF NOT EXISTS pg_trgm;

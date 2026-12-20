-- Runs once, the first time the Docker volume is created, as the pulsar superuser.
-- The pulsar database already exists (POSTGRES_DB); add the test database and pg_trgm in both.
CREATE DATABASE pulsar_test OWNER pulsar;
CREATE EXTENSION IF NOT EXISTS pg_trgm;
\connect pulsar_test
CREATE EXTENSION IF NOT EXISTS pg_trgm;

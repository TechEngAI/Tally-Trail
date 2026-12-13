-- Runs once, on the first start of an empty pgdata volume.
-- Creates the application database and the test database used by pytest.
-- Idempotent: Postgres may already have created a database named after POSTGRES_USER.
SELECT 'CREATE DATABASE tallytrail'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'tallytrail')\gexec

SELECT 'CREATE DATABASE tallytrail_test'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'tallytrail_test')\gexec

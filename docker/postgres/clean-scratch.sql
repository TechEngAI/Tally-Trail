-- Drop scratch databases left by migration drafts and old schema-test runs.
-- Used by `make db-clean-scratch`. Never matches tallytrail, tallytrail_test or tallytrail_schema_*.
SELECT format('DROP DATABASE %I WITH (FORCE)', datname)
FROM pg_database
WHERE datname = 'tt_autogen' OR datname ~ '^tt_(spec|migrated)_'
ORDER BY datname
\gexec
SELECT count(*) AS scratch_databases_left
FROM pg_database
WHERE datname = 'tt_autogen' OR datname ~ '^tt_(spec|migrated)_';

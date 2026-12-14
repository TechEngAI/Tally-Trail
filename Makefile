# TallyTrail developer commands. Requires Docker Compose and uv.
.PHONY: up down logs test test-image test-fast lint fmt migrate load-units db-clean-scratch generate generator-test

# Stop Git Bash on Windows from rewriting container paths such as /data into Windows paths.
export MSYS_NO_PATHCONV := 1

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

# Runs pytest against tallytrail_test in the api-test container (Dockerfile "dev" stage, dev
# dependencies baked in). The source is volume-mounted, so code changes need no rebuild.
# After changing dependencies (pyproject.toml / uv.lock) or the Dockerfile, run `make test-image`.
test:
	docker compose --profile test run --rm -T api-test pytest $(PYTEST_ARGS)

test-image:
	docker compose --profile test build api-test

# Quick local loop: pytest on the host (uv) against the Compose db on localhost:5433, skipping
# tests marked slow (schema comparisons). `make test` and CI still run everything.
# Credentials come from .env (POSTGRES_USER / POSTGRES_PASSWORD).
-include .env
FAST_TEST_DATABASE_URL = postgresql+asyncpg://$(POSTGRES_USER):$(POSTGRES_PASSWORD)@localhost:5433/tallytrail_test

# The recipe is not echoed (@) because the URL contains the database password.
test-fast:
	@cd backend && TEST_DATABASE_URL="$(FAST_TEST_DATABASE_URL)" uv run pytest -m "not slow" $(PYTEST_ARGS)

lint:
	cd backend && uv run ruff check . && uv run ruff format --check . && uv run mypy

fmt:
	cd backend && uv run ruff format . && uv run ruff check --fix .

migrate:
	docker compose run --rm -T api alembic upgrade head

# Load the 900 synthetic polling units into the app database (idempotent).
load-units:
	docker compose run --rm -T -v ./data:/data:ro api python -m app.cli load-units /data/polling_units_synthetic.csv

# Drop leftover scratch databases (tt_autogen, tt_spec_*, tt_migrated_*). DROP DATABASE forces a
# checkpoint, which can take a while on Docker Desktop.
db-clean-scratch:
	docker compose exec -T db sh -c 'psql -v ON_ERROR_STOP=1 -U "$$POSTGRES_USER" -d postgres' < docker/postgres/clean-scratch.sql

# Synthetic result sheets (AI-01) into generated/ (git-ignored).
GEN_ARGS ?= --units SIM-00001..SIM-00050 --copies INEC,PARTY_A,PARTY_B,OBSERVER,IREV --scenario scenarios/demo.json --seed 42 --out generated/
generate:
	uv run --project generator python -m generator $(GEN_ARGS)

generator-test:
	cd generator && uv run ruff check . && uv run ruff format --check . && uv run mypy && uv run pytest

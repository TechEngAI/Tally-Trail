# TallyTrail developer commands. Requires Docker Compose and uv.
.PHONY: up down logs test lint fmt migrate load-units db-clean-scratch

# Stop Git Bash on Windows from rewriting container paths such as /data into Windows paths.
export MSYS_NO_PATHCONV := 1

up:
	docker compose up -d --build

down:
	docker compose down

logs:
	docker compose logs -f

# Runs pytest against tallytrail_test in the api-test container (Dockerfile "dev" stage,
# dev dependencies baked in). --build picks up code changes; the dependency layer stays cached.
test:
	docker compose --profile test run --rm -T --build api-test pytest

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

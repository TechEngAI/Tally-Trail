# TallyTrail

TallyTrail is a result-sheet integrity platform built by Team Prime Logic for the #AI4Elections
Hackathon (Track 2). INEC officers, party agents and observers each upload a photo of the same
polling unit's result sheet (Form EC8A). Uploads are sealed: no organisation can see another's
figures until the unit is revealed. TallyTrail reads each sheet (OCR), runs exact arithmetic rules,
compares the copies, explains every discrepancy in plain language, and records every action in a
tamper-evident ledger that anyone can verify offline. It never declares results, shows totals by
party, predicts winners, or accuses anyone. All data is synthetic.

## Quick start

Requires Docker (with Compose), GNU make and [uv](https://docs.astral.sh/uv/).

```sh
cp .env.example .env
make up
curl localhost:8000/api/v1/health   # {"status":"ok"}
curl localhost:8100/health          # mock IReV
```

Then create the schema and load the synthetic polling units: `make migrate` and `make load-units`.

Other commands: `make down`, `make logs`, `make test`, `make lint`, `make fmt`, `make db-clean-scratch`.

**Database from the host:** Postgres is published on **localhost:5433** (not 5432, to avoid a
native Postgres install), e.g. `psql -h localhost -p 5433 -U tallytrail tallytrail`. Containers
reach it as `db:5432`.

## Status

The backend is in progress: services start under Docker Compose, and only a temporary health
endpoint exists so far.

## Licence

Apache-2.0. See [LICENSE](LICENSE).

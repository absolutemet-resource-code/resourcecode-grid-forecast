# Odisha Grid Forecasting System (dashboard)

A secure web dashboard for TPCODL load in Odisha. It shows actual and forecast load from district down to
substation on a map, raises alerts, and checks every dataset before use.

* **Backend**: FastAPI (`backend/app`), SQLAlchemy (PostgreSQL in Docker, SQLite on a single PC)
* **Frontend**: React + TypeScript + Tailwind, ECharts / ECharts-GL, Leaflet (`frontend/`)
* **Forecasts**: seasonal-naive baseline, linear (ridge), tuned gradient boosting (XGBoost, or LightGBM where
  XGBoost cannot load) and an ensemble (average of ridge and boosting). The best model is chosen per location on
  July 2026 and scored on Aug–Sep 2026. The settings were tuned on rolling months May–Jul 2026 only, never on
  the test months. Outage blocks (below 30% of the usual level) are left out of training and scores.

## Data

| Source | Used for |
|---|---|
| `data/statement_1/` TPCODL 11 kV feeder load survey (hackathon) | actual load, voltage, quality report |
| `data/store/load15/weather_hist_full.parquet` (Open-Meteo, CC BY 4.0) | weather factors |
| `backend/app/resources/odisha_districts.geojson` (geoBoundaries, ODbL) | district map |

The hackathon data may only be used for the challenge. Never put it, `backend/var/` or a database dump
into a public repository, a public AI tool or a public server. No demo data is used anywhere.

## Run on this PC (Windows)

```
dashboard.bat setup      first time: install, build, ingest, train, alerts, create admin (about 10 minutes)
dashboard.bat            start, then open http://localhost:8000
dashboard.bat refresh    re-ingest, retrain and re-check alerts after new data
dashboard.bat test       backend tests (made-up data only)
```

## Run with Docker Compose (PostgreSQL)

```
cd dashboard
copy .env.example .env          # fill in POSTGRES_PASSWORD and OGFS_SECRET_KEY
docker compose up -d --build
docker compose exec api python -m app.cli all
docker compose exec api python -m app.cli create-admin
```

The API listens on 127.0.0.1:8000 only. Put an HTTPS reverse proxy in front before anyone else uses it, and keep
`OGFS_COOKIE_SECURE=true`.

## Commands (`backend/`)

| Command | What it does |
|---|---|
| `python -m app.cli init-db` | create tables and default alert thresholds |
| `python -m app.cli ingest` | validate the feeder data and write cleaned series to `var/series/` (originals are not changed) |
| `python -m app.cli train` | back-test the 3 models per location, pick the best, write 24 h and 7 day forecasts |
| `python -m app.cli alerts` | evaluate alerts (no duplicates for an ongoing event) |
| `python -m app.cli all` | the three steps above |
| `python -m app.cli create-admin` | first admin (uses `OGFS_ADMIN_EMAIL` / `OGFS_ADMIN_PASSWORD` or asks) |

Admins can run the same steps from **Administration > Operations**.

## Security

* Argon2id password hashes. Sessions are random tokens kept as SHA-256 hashes, in HttpOnly SameSite=Strict
  cookies, and every change is protected by a CSRF token.
* Roles: Admin, Operator and Viewer, checked on every API route.
* An account is locked for 15 minutes after 5 failed sign-ins. Sign-ins and every change are written to the
  audit log.
* Every secret comes from an environment variable (`.env.example`). On a single PC the key is random and stored
  in `backend/var/`.
* The CSP allows `unsafe-eval`, because the 3D charts (echarts-gl / claygl) need it. Scripts still load only
  from this site.

## Known limits

* The data has no capacity or coordinates. Admins enter capacity per location; until then the map is coloured
  by MW and the capacity alerts stay off. Locations sit at their district's centroid.
* Division to district is mapped from division names (approximate). See each location's mapping note.
* Feeders in a reporting gap (absent, then back later in the data or in the Oct 2026 test list) still count in
  the expected load, so a gap makes a block estimated or missing instead of silently lowering the total. Feeders
  that never return (closed or replaced) are not counted. About 400 feeders are silent after 1 Sep 2026: TPCODL's
  September is estimated, and Angul's and Talcher's September is missing.
* Dhenkanal (district and division) is Rejected: about 20% of its feeders are silent in a typical month (39% of
  blocks complete), so it is left out of charts and training.
* Substation p10–p90 ranges hold about 62–68% of actual values in testing, below the 80% target; districts and
  divisions are close to target.

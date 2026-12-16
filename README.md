# Enterprise Flight Data Aggregation Platform

A high-performance, enterprise-grade flight data aggregation system built with **FastAPI**, **SQLAlchemy 2.0**, **Pydantic v2**, **Redis**, **Playwright**, and an asynchronous worker queue.

The platform collects structured flight and fare data from authorized sources, preserves immutable raw response payloads for auditability and retroactive reprocessing, executes strict validation/normalization (timezones to UTC, currency exchange, IATA code verification, deduplication), and provides rich REST APIs protected by API Key / JWT authentication with sliding-window rate limiting.

---

## Architecture Overview

```
Client Requests
      │
      ▼
┌──────────────┐      Cache Hit (< TTL)
│ FastAPI App  │──────────────────────────► Return Cached JSON (sub-ms)
└──────┬───────┘
       │ Cache Miss
       ▼
┌──────────────────┐  Fresh DB Hit
│ PostgreSQL/SQLite│──────────────────────► Return DB Records & Update Cache
└──────┬───────────┘
       │ DB Miss / Expired
       ▼
┌───────────────────────┐
│ Async Worker Queue    │
└──────┬────────────────┘
       ▼
┌───────────────────────┐
│ Flight Source Adapter │ (Playwright / Mock Fixture / Airline NDC)
└──────┬────────────────┘
       ▼
┌───────────────────────┐
│ Raw Data Archive      │ (Immutable JSON + SHA-256 Checksum)
└──────┬────────────────┘
       ▼
┌───────────────────────┐
│ Validation & Normaliz.│ (UTC Normalization, Currency, IATA, Deduplication)
└──────┬────────────────┘
       ▼
┌───────────────────────┐
│ PostgreSQL / SQLite   │ & Redis / In-Memory Cache
└───────────────────────┘
```

---

## Key Features

1. **Dual Database Architecture (SQLite WAL & PostgreSQL)**:
   - Zero-dependency local development on Windows via `sqlite+aiosqlite` with Write-Ahead Logging (`WAL` mode).
   - Enterprise production support for PostgreSQL (`postgresql+asyncpg`) with connection pooling and Alembic migrations.
2. **Pluggable Caching & Worker Queue**:
   - Redis cache and Celery broker for distributed Docker environments.
   - Automatic fallback to high-throughput In-Memory cache and `AsyncIOJobQueue` when running locally without Redis.
3. **Data Quality & Normalization Pipeline**:
   - Timezone conversion to UTC.
   - ISO currency normalization to INR/USD.
   - IATA 3-letter airport and 2-3 letter airline code validation.
   - Intra-batch and historical duplicate flight detection.
   - Data quality confidence scoring (0.0 – 1.0).
4. **Strict Compliance & Anti-Bot Adherence**:
   - Playwright browser adapter built for authorized feeds without CAPTCHA bypassing, IP rotators, or proxy spoofing.
   - Includes high-fidelity `MockFlightSource` for offline development, CI, and load testing.
5. **Configurable Client Rate Limiting**:
   - Sliding-window rate limiting middleware (`RATE_LIMIT_ENABLED` can be set to `false` for unlimited client traffic).
6. **Enterprise Security**:
   - Header authentication via `X-API-Key` or Bearer JWT token.

---

## Directory Structure

```
Makemytrip/
├── backend/                    # FastAPI Application & Business Logic
│   ├── src/
│   │   └── flight_aggregator/
│   │       ├── core/           # Config, logging, engine, security
│   │       ├── models/         # SQLAlchemy 2.0 ORM models (16 tables)
│   │       ├── schemas/        # Pydantic v2 schemas and DTOs
│   │       ├── pipeline/       # Normalizer, validator, deduplicator, storage
│   │       ├── sources/        # Flight, Train, and Bus source adapters
│   │       ├── cache/          # RedisCache & MemoryCache fallback
│   │       ├── workers/        # AsyncIOJobQueue & Celery worker
│   │       ├── services/       # MultiModal, Flight, Train, Bus services
│   │       └── api/            # Routers (trips, flights, trains, buses, admin)
│   ├── tests/                  # Automated test suite (30 passing tests)
│   ├── scripts/                # Database seed & test scripts
│   ├── docker/                 # Container deployment files
│   ├── requirements.txt        # Python backend dependencies
│   └── pytest.ini              # Backend test runner configuration
│
├── database/                   # Database Engine & Migrations
│   ├── flight_aggregator.db    # Active SQLite Database (WAL mode)
│   ├── flight_aggregator.db-wal# SQLite Write-Ahead Log
│   ├── flight_aggregator.db-shm# SQLite Shared-Memory index
│   ├── alembic/                # Migration scripts & version tracking
│   ├── alembic.ini             # Alembic migration configuration
│   └── README.md               # Database schema & setup documentation
│
├── frontend/                   # Modern Web Application (MakeMyTrip UI)
│   ├── hotels.html, buses.html # Pages served by the backend (with the other *.html files)
│   ├── css/style.css           # Design system tokens, responsive grid
│   ├── js/app.js               # Client API integration, autocomplete, filters
│   └── README.md               # Frontend run guide
│
├── docs/                       # Project documentation & PDF sources
├── Frontend_API_Documentation.pdf   # Complete API contracts & schemas PDF
├── UI_UX_Design_Specification.pdf   # Complete wireframes & UI/UX design PDF
├── requirements.txt            # Root dependencies pointer
└── pytest.ini                  # Root test runner configuration
```

---

## Quickstart (Local Development)

### 1. Install Backend Dependencies
```powershell
pip install -r backend/requirements.txt
playwright install chromium
```

### 2. Seed Baseline Reference Data
Populates top airlines (IndiGo, Air India, etc.), airports (DEL, BOM, BLR), railway stations (NDLS, MMCT, SBC), and bus operators:
```powershell
$env:PYTHONPATH="backend/src;backend;."
python backend/scripts/seed_data.py
```

### 3. Run Automated Tests (30 Tests)
```powershell
python -m pytest backend/tests/ -v
```

### 4. Start Backend Server
```powershell
cd backend
$env:PYTHONPATH="src;."
uvicorn flight_aggregator.api.app:app --host 127.0.0.1 --port 8000 --reload
```
* **Interactive Swagger UI**: [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs)
* **ReDoc Documentation**: [http://127.0.0.1:8000/redoc](http://127.0.0.1:8000/redoc)

### 5. Open the Website
The backend serves the frontend, so no separate web server is needed. With the server from step 4 running, open [http://localhost:8000](http://localhost:8000) in your browser.

---

## API Endpoints Reference

All data endpoints require the `X-API-Key` header (e.g., `X-API-Key: dev-api-key-123`).

| Method | Endpoint | Description |
| :--- | :--- | :--- |
| `GET` | `/health` | System health check (DB, cache, latency) |
| `GET` | `/metrics` | Operational settings and worker metrics |
| `GET` | `/trips/search` | **Multi-Modal Comparison**: Side-by-side Flights, Trains & Buses with cheapest/fastest badges |
| `GET` | `/flights/search` | Search flights (origin, dest, date, pax, cabin, sort) |
| `GET` | `/flights/{id}` | Detailed flight information and fares |
| `GET` | `/trains/search` | Search trains (origin station/city, dest, date, class 1A/2A/3A/SL/CC/EC) |
| `GET` | `/stations` | Directory of railway stations with zone & city lookup |
| `GET` | `/buses/search` | Search buses (origin, destination, date, AC Sleeper, operator) |
| `GET` | `/bus-operators` | Directory of registered bus operators and fleet ratings |
| `GET` | `/airlines` | Directory of airlines with query filter |
| `GET` | `/airports` | Directory of airports with query filter |
| `GET` | `/routes` | Active route pairs |
| `GET` | `/flight-status` | Real-time flight status and delays |
| `GET` | `/fares` | Historical fare tracking for flight number |
| `GET` | `/search-history` | Audit log of previous search queries |
| `GET` | `/admin/scheduler-status` | Scheduled Fare Refresher operational status |
| `POST` | `/admin/refresh-fares` | Trigger immediate fare refresh cycle across top routes |

---

## Scheduled Fare Refresher (Option B)

The platform includes an automated background fare refresher that monitors high-demand routes (`DEL-BOM`, `BLR-DEL`, `DEL-BLR`, etc.) and continuously updates historical pricing and cache.

* **Automatic Loop**: Runs automatically in FastAPI lifespan every `SCHEDULER_INTERVAL_HOURS` (default: 2 hours).
* **On-Demand API Trigger**:
  ```bash
  curl -X POST "http://127.0.0.1:8000/admin/refresh-fares?days_ahead=3&run_in_background=true" \
       -H "X-API-Key: dev-api-key-123"
  ```
* **Status Check**:
  ```bash
  curl -X GET "http://127.0.0.1:8000/admin/scheduler-status" \
       -H "X-API-Key: dev-api-key-123"
  ```
* **Standalone CLI / Cron Execution**:
  ```powershell
  $env:PYTHONPATH="src"
  python scripts/run_refresher.py --days 3
  ```

---

## Example Requests

### 1. Multi-Modal Cross-Comparison (Flights + Trains + Buses)
```bash
curl -X GET "http://127.0.0.1:8000/trips/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20&sort_by=price" \
     -H "X-API-Key: dev-api-key-123"
```
*Returns ranked options with cheapest/fastest highlights, travel duration comparisons, and breakdown by mode.*

### 2. Search Flights
```bash
curl -X GET "http://127.0.0.1:8000/flights/search?origin=DEL&destination=BOM&departure_date=2026-10-25&cabin_class=ECONOMY&sort_by=price_asc" \
     -H "X-API-Key: dev-api-key-123"
```

### 3. Search Trains
```bash
curl -X GET "http://127.0.0.1:8000/trains/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20&travel_class=3A" \
     -H "X-API-Key: dev-api-key-123"
```

### 4. Search Intercity Buses
```bash
curl -X GET "http://127.0.0.1:8000/buses/search?origin=Delhi&destination=Mumbai&travel_date=2026-10-20&bus_type=AC_SLEEPER" \
     -H "X-API-Key: dev-api-key-123"
```

### 5. Check Flight Status
```bash
curl -X GET "http://127.0.0.1:8000/flight-status?flight_number=6E-100" \
     -H "X-API-Key: dev-api-key-123"
```

### 6. Get Historical Fares
```bash
curl -X GET "http://127.0.0.1:8000/fares?flight_number=6E-100" \
     -H "X-API-Key: dev-api-key-123"
```

---

## Forgotten Admin Password

The admin sign-in page has a "Forgot password?" link. It emails a one-time link when `SITE_BASE_URL`, `ADMIN_RECOVERY_EMAILS` and the `SMTP_*` settings are set (see `.env.example`). Without email, or if nobody else can sign in, create the link on the server:
```bash
python backend/scripts/reset_admin_password.py --username admin
```
Another admin can also set a user's password under Users in the admin panel.

---

## Database Migrations

Back up the database, then run from the project root, where the server's `.env` is read:
```bash
python -m alembic -c database/alembic.ini upgrade head
```
The hotel, city bus and railway tables (`hotels`, `bus_info`, `bus_route_info`, `rail_route`, `rail_stations`, `rail_time`) are imported, not created by migrations. On a new database, import them after the command above, then let the last migrations add their auto-increment ids and indexes:
```bash
python -m alembic -c database/alembic.ini stamp a7b3c9d1e402
python -m alembic -c database/alembic.ini upgrade head
```

---

## Clearing the Cache After a Direct SQL Import

Public pages keep their data in the cache: schedules, timetables and routes for 30 minutes, autocomplete for 5 minutes, sitemaps for 6 hours. Admin panel edits and uploads, and the AirLabs import script, clear the affected section themselves. After importing straight into MySQL, run:
```bash
python backend/scripts/clear_cache.py --all            # or only some: hotels flights trains buses
```
Use the same `REDIS_URL` as the server. If Redis cannot be reached, the clear is saved in `logs/pending_cache_clears` (`CACHE_PENDING_DIR`) and carried out when Redis is back, also after a restart; admin panel edits work the same way. If the server is using the in-memory cache, restart it instead.

---

## Docker Compose Deployment

To run the complete production stack (PostgreSQL, Redis, FastAPI, Celery Worker):
```bash
docker compose -f docker/docker-compose.yml up --build -d
```

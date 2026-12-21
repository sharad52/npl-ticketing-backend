# NPL Ticketing System — Backend

High-concurrency ticketing API and background worker service for the **Nepal Premier League (NPL)**. Built with **FastAPI**, **PostgreSQL (async SQLAlchemy)**, **Redis (ARQ)**, and **Amazon DynamoDB** to handle flash-sale seat locks, idempotent checkouts, and double-entry financial ledger entries.

---

## Architecture & Key Patterns

* **Layered / Domain-Driven Design:**
  * `src/core/` — 12-Factor config (`pydantic-settings`), Argon2id/bcrypt password hashing, JWT auth, and HMAC-SHA256 QR ticket signatures.
  * `src/domain/` — Pure domain entities, exceptions, and outbox event schemas.
  * `src/infrastructure/` — Async PostgreSQL engine/models, DynamoDB conditional seat-hold repository, and Redis client.
  * `src/application/` — Use-case orchestration (`AuthService`, `BookingService`) enforcing Redis mutexes, idempotency keys, and transactional outbox writes.
  * `src/api/v1/` — Thin REST endpoints and dependency injection.
  * `src/workers/arq/` — Asynchronous background workers and scheduled cron jobs (`arq` over Redis).
* **Concurrency & Reliability:**
  * **DynamoDB Conditional Writes:** Prevents double-booking during flash sales. A 5-minute hold lives in `hold_expires_at`; an expired hold is treated as available by the condition expressions, so no sweeper is needed. (It is deliberately *not* the table's TTL attribute `expires_at`: DynamoDB TTL deletes the whole item, which would remove the seat from inventory.)
  * **One hold per fan per match:** taking a new seat releases the previous one; `POST /bookings/release` frees it explicitly.
  * **Server-side pricing:** `/bookings/confirm` checks `amount_npr` against the seat's stored price and rejects a mismatch (409). The client never sets the price.
  * **Idempotency Keys (`X-Idempotency-Key`):** A `PENDING` marker is reserved with `SET NX` before any write, so concurrent retries can't double-sell; a replay returns the original booking (`ALREADY_PROCESSED`).
  * **Transactional Outbox & Double-Entry Ledger:** Persists `Booking`, `LedgerEntry` (debit/credit), and `OutboxEvent` rows in a single PostgreSQL transaction. If that commit fails after the seat was marked `SOLD`, the sale is reverted to a short hold for the buyer.
  * **DB-level guard:** a partial unique index allows only one `CONFIRMED` booking per `(match_id, seat_sk)`.

### API (prefix `/api/v1`)

| Method | Path | Auth | Purpose |
| --- | --- | --- | --- |
| POST | `/auth/register` | — | Create account (409 duplicate email, 422 weak password) |
| POST | `/auth/login` | — | Access + refresh tokens |
| POST | `/auth/refresh` | — | Rotate tokens (rejects inactive users) |
| GET | `/auth/me` | Bearer | Current profile |
| GET | `/matches/{match_id}` | — | Title, venue, start time |
| GET | `/matches/{match_id}/seats` | Bearer | Inventory with `held_by_me` / `hold_expires_at` for your own hold |
| POST | `/bookings/lock` | Bearer | Hold a seat (404 unknown seat, 409 taken) |
| POST | `/bookings/release` | Bearer | Release your hold |
| POST | `/bookings/confirm` | Bearer + `X-Idempotency-Key` | Pay and issue a signed pass |
| GET | `/bookings/me` | Bearer | Your bookings, newest first |

---

## Prerequisites

* **Python 3.12+**
* **[`uv`](https://docs.astral.sh/uv/)** (package & virtual environment manager)
* **PostgreSQL 16+** & **Redis 7+** (running locally or via Docker)
* **AWS Credentials / Local DynamoDB** (configured for `ap-south-1` or local endpoint)

---

## Local Setup & Onboarding

1. **Install dependencies into `.venv`:**
   ```bash
   uv sync --group dev

2. **Configure environment variables:**
    ```bash
    cp .env.example .env

3. **Create or run database migrations(Alembic):**
   ```bash
   # Check current migration revision
    uv run alembic current

    # Generate a new migration after changing SQLAlchemy models (first time / model edits)
    uv run alembic revision --autogenerate -m "schema update"

    # Apply all pending migrations
    uv run alembic upgrade head

   **Seed the match and seat inventory (DynamoDB):**
   ```bash
   # Local DynamoDB: create the table too. Safe to re-run; --reset frees every seat.
   uv run python -m scripts.seed_inventory --create-table
   ```

4. **Start the FastAPI server:**
    ```bash
    PYTHONPATH=. uv run uvicorn src.main:app --reload --host 0.0.0.0 --port 8000

5. **Start the ARQ background worker (in a separate terminal):**
    ```bash
    PYTHONPATH=. uv run arq src.workers.arq.settings.WorkerSettings

6. **Export OpenAPI schema for frontend type generation(optional):**
    ```bash
    uv run python -c "import json; from src.main import app; print(json.dumps(app.openapi(), indent=2))" > openapi.json

7. **Testing and Code Quality:**
    ```bash
    # Run pytest suite (asyncio_mode = "auto")
    uv run pytest -v

    # Run tests with coverage report
    uv run pytest -v --cov=src --cov-report=term-missing

    # Lint and format checks (Ruff)
    uv run ruff check .
    uv run ruff format --check .

    # Static type checking (Mypy)
    uv run mypy src

    # Pre-commit hooks (if installed)
    uv run pre-commit run --all-files

8. **Docker, Terraform and AWS Fargate Deployment:**

    1. **Local docker Build and run:**

       ```bash
       docker build -t npl-ticketing-backend:local .
       docker run --rm -p 8000:8000 --env-file .env npl-ticketing-backend:local
       ```

    2. **Infrastructure(infra/terraform/):**

       ```bash
       terraform -chdir=infra/terraform init
       terraform -chdir=infra/terraform fmt -check
       terraform -chdir=infra/terraform validate
       terraform -chdir=infra/terraform plan -var="db_password=CHANGE_ME"
       ```

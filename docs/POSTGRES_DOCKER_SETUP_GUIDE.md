# CardLyze V2 — First-Time PostgreSQL & Docker Setup Guide (Windows)

This guide walks you step-by-step through setting up **PostgreSQL** and **Docker Desktop** on Windows for the first time and running **CardLyze V2**.

> **Port Layout on Your Machine:**
> - **Windows PostgreSQL 19 (`postgresql-x64-19`)** is running on **`localhost:5432`** (already configured & loaded for CardLyze V2!).
> - **Windows PostgreSQL 17 (`postgresql-x64-17`)** is running on **`localhost:5433`**.
> - **Docker PostgreSQL (`cardlyze-postgres`)** is mapped to **`localhost:5434`** (`5434:5432` in `docker-compose.yml`), so you can run **both** native Windows PostgreSQL and Docker at the same time with zero port conflicts!

---

## Understanding "PostgreSQL Not Opening from Start Menu"

PostgreSQL is a **background Windows Service**, not a desktop window you double-click to open. Both `postgresql-x64-19` (`5432`) and `postgresql-x64-17` (`5433`) are already set to **Automatic** and **Running**.

To view or manage your databases visually:
- Open Start Menu → **`PostgreSQL 17`** folder → **`pgAdmin 4`** (installed at `C:\Program Files\PostgreSQL\17\pgAdmin 4\runtime\pgAdmin4.exe`).
- Or open **Services** (`Win + R` → type `services.msc` → Enter) to Start / Stop / Restart `postgresql-x64-19` or `postgresql-x64-17`.

---

## Option A: Run Everything with Docker Desktop (Recommended & Easiest)

With Docker, you do not need to manually create databases or install PostgreSQL drivers—`docker-compose.yml` starts **PostgreSQL 17** and **CardLyze V2** together and automatically runs `sql/v2_schema.sql`.

### Step 1: Install & Start Docker Desktop
1. Run the **Docker Desktop Installer** (`Docker Desktop Installer.exe`).
2. Leave **"Use WSL 2 instead of Hyper-V"** checked (recommended).
3. Restart Windows if prompted.
4. Open **Docker Desktop** from the Start Menu (or `C:\Program Files\Docker\Docker\Docker Desktop.exe`) and wait until the bottom-left status says **Engine running** (green).
   > *Because `docker-compose.yml` maps Docker Postgres to host port `5434:5432`, you do NOT need to stop Windows PostgreSQL 19 on `5432`.*

### Step 2: Start PostgreSQL + CardLyze V2
Open PowerShell in the `CardLyze` repository folder and run:

```powershell
docker compose up --build -d
```

- `--build` builds the CardLyze container image.
- `-d` runs both `cardlyze-postgres` and `cardlyze-tms` in the background.
- On first startup, PostgreSQL automatically executes `sql/v2_schema.sql` to create all enriched tables, TMS state tables, and views.

Check that both containers are healthy:

```powershell
docker compose ps
```

### Step 3: Load Enriched Excel Data & Backfill `tms_daily_flags`
Run the V2 loader inside the running container (this reads the mounted `data/downloaded_data/enriched_data/*_20261214.xlsx` files and populates `tms_daily_flags`):

```powershell
docker compose exec cardlyze python -m app.db.load_enriched --truncate --backfill
```

Expected baseline counts on the `20261214` enriched exports:
- **VISA**: `215,634` rows (`52` flagged account-days)
- **PineLabs**: `34,988` rows (`10` flagged account-days)
- **Vegapay**: `1,002` rows (`1` flagged account-day)
- **Total**: **`63`** flags upserted into `tms_daily_flags`.

### Step 4: Open CardLyze V2
Open your browser to:
- **V2 SQL Monitor**: [http://localhost:8000/v2.html](http://localhost:8000/v2.html)
- **V2 DB Health JSON**: [http://localhost:8000/api/v2/health](http://localhost:8000/api/v2/health)

### Useful Docker Commands
```powershell
# View live application & database logs
docker compose logs -f

# Stop containers (keeps your PostgreSQL data safe in the pgdata volume)
docker compose down

# Stop containers AND wipe the database volume completely (fresh reset)
docker compose down -v
```

---

## Option B: Run Native Windows PostgreSQL 19 (`postgresql-19.0-4-windows-x64`) + Local Python

Use this option if you prefer running PostgreSQL directly on Windows and running FastAPI from your local `.venv`.

### Step 1: Install PostgreSQL 19 on Windows
1. Run `postgresql-19.0-4-windows-x64.exe`.
2. Keep the default installation directory and components (**PostgreSQL Server**, **pgAdmin 4**, **Command Line Tools**).
3. Set a password for the `postgres` superuser (save this password—you will need it once to create the app user/database).
4. Keep the default port **`5432`** and default locale.
5. Finish the installer (you can uncheck Stack Builder at the end).

### Step 2: Create the `cardlyze` User & `cardlyze_v2` Database
You can do this using **pgAdmin 4** (GUI) **or** PowerShell (`psql`):

#### Using `psql` (Quickest)
Open PowerShell and run (replace the path if installed elsewhere, and enter your `postgres` password when prompted):

```powershell
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -p 5432 -c "CREATE USER cardlyze WITH PASSWORD 'cardlyze';"
& "C:\Program Files\PostgreSQL\19\bin\psql.exe" -U postgres -h localhost -p 5432 -c "CREATE DATABASE cardlyze_v2 OWNER cardlyze;"
```

*(Alternatively, in **pgAdmin 4**: expand **Servers → PostgreSQL 19**, right-click **Login/Group Roles → Create** to create user `cardlyze` with password `cardlyze` and **Can login = Yes**, then right-click **Databases → Create** to create `cardlyze_v2` owned by `cardlyze`.)*

### Step 3: Configure `.env`
Copy `.env.example` to `.env` (if not already created) and verify these lines are set:

```env
CARDLYZE_PG_HOST=localhost
CARDLYZE_PG_PORT=5432
CARDLYZE_PG_DB=cardlyze_v2
CARDLYZE_PG_USER=cardlyze
CARDLYZE_PG_PASSWORD=cardlyze
```

### Step 4: Initialize Schema, Load Enriched Data & Backfill
Activate `.venv` and run the V2 loader:

```powershell
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
python -m app.db.load_enriched --init-schema --truncate --backfill
```

### Step 5: Start the FastAPI Server
```powershell
uvicorn app.main:app --reload --host 127.0.0.1 --port 8000 --workers 1
```

Open [http://127.0.0.1:8000/v2.html](http://127.0.0.1:8000/v2.html) — the top-right badge should turn green and show **PostgreSQL Connected**.

---

## Anything Else You Should Know & Next Steps

1. **Test Analyst Verification (`Yes`/`No` + `Remark`)**:
   - In `v2.html` (**Alerts & Verification**), click **`Verify`** on any row (or **`History`** to open the slide-over transaction drawer and click **`Verify / Remark`**), choose `Yes (Verified Legitimate)`, add a remark, and click **Save Decision**.
   - The cardholder disappears from active alerts and moves to **Watchlist & Verified → Verified Cardholders Directory**.
2. **Showcase SQL Directly in `pgAdmin 4` or `psql`**:
   - Open the **TMS Logic SQL Queries** sidebar section in `v2.html` and click **Copy SQL** on any card provider query (`VISA`, `PineLabs`, `Vegapay`, `Unified Cross-Card`, or `Watchlist`).
   - Open **pgAdmin 4** (Start Menu → **PostgreSQL 17** → **pgAdmin 4**), connect to **Windows PostgreSQL 19** (`localhost:5432`, database `cardlyze_v2`, user `cardlyze`, password `cardlyze`), open **Query Tool**, paste, and run.
   - *(For Docker PostgreSQL when running, connect to `localhost:5434` with the same database/user/password.)*
3. **Troubleshooting**:
   - **`port is already allocated` / `connection refused` on `5432`**: Either Docker Postgres or Windows `postgresql-x64-19` is already using port `5432`, or the service is stopped. Run only one of them.
   - **`password authentication failed for user "cardlyze"`**: Check `CARDLYZE_PG_PASSWORD` in `.env` matches the password created in Step 2.
   - **Docker Desktop says WSL 2 needs update**: Run `wsl --update` in an Administrator PowerShell and restart Docker Desktop.

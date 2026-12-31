![V-Peak Banner](app/static/banner.svg)

# V-Peak

[![Tests](https://github.com/VascoDaniel5/v-peak/actions/workflows/tests.yml/badge.svg)](https://github.com/VascoDaniel5/v-peak/actions/workflows/tests.yml)

A personal, privacy-first, self-hosted strength and cardio tracker built with FastAPI, SQLModel, SQLite, and pure modular CSS. Designed for fast, distraction-free logging on both desktop browsers and iPhone Safari / Home Screen PWA—with zero third-party tracking, full ownership of your data, offline gym logging, and clean progression analytics.

## Features

### Dual-Device Design & Pure CSS System
* **Zero Runtime CSS Framework:** Built with modular pure CSS (`tokens`, `base`, `layout`, `components`, `pages`) linked in parallel via a shared `head_common.html` partial, featuring a cohesive neutral obsidian/slate palette with both **Dark** and **Light** modes (green & red reserved strictly for stat deltas, warm gold for PRs).
* **Desktop & iPhone Ergonomics:** Fixed left sidebar with wide multi-column layouts on desktop; compact top bar, fixed iOS safe-area bottom tab bar, slide-up **More** drawer, 16px+ inputs (preventing Safari auto-zoom), and numeric/decimal mobile keypads (`inputmode`) on iPhone.

### Workout Logging
* **Live & Past Sessions:** Start a live workout at the gym with just a title and location, resume it anytime from the dashboard banner, and wrap up at the end with auto-calculated duration, avg/max BPM, bodyweight, and notes. Past workouts can also be logged upfront.
* **No-Reload Set Tracking:** Log, edit, and delete sets asynchronously via Pydantic-validated JSON APIs with inline network/auth error feedback, European comma-decimal support, and clearly labeled set columns on both desktop and mobile.
* **Advanced Set Types:** Supports **Warmup**, **Feeder**, **Failure**, and **Cluster** sets (with individual sub-cluster rep tracking).
* **Bodyweight & Weighted Bodyweight Progress:** For `Bodyweight` exercises (e.g., Pull-ups, Dips, Leg Raises), effective load automatically computes `BW + added_weight` (supporting pure `BW (68kg)`, weighted `BW (68kg) + 10`, and assisted `BW (68kg) - 15`). If a workout has no bodyweight entered, V-Peak carries forward the most recent prior logged bodyweight and recalculates PRs when you update your session bodyweight.
* **Automatic PR & 1RM Detection:** Estimates 1RM using the Epley formula on working sets, highlights new all-time records with a gold `★ PR` badge, and surfaces the `★ PR` indicator directly on collapsed exercise cards so you can spot PRs at a glance.
* **View & Edit Modes:** Saved workouts open in a clean, collapsed view with a **Collapse All** button and an **Edit Workout** toggle.

### Exercise Library
* **Instant Search, 6 Sort Modes & Filter Panel:** Filter exercises live as you type (matching name, muscles, machine type, or brand), sort by **Newest**, **Oldest**, **Name (A–Z / Z–A)**, or **Muscle Group (A–Z / Z–A)**, and refine via a collapsible **Filters & Sort** panel (Muscle Group, Machine Type, Machine Make/Brand) with URL state syncing.
* **Grouped Variants:** Exercises sharing the same name (e.g., *Leg Extension — Discs* vs. *Leg Extension — Bricks*) are grouped under a single card in the library, with variant switcher tabs on the detail page.
* **Touch-Friendly Cards & Full Stats:** Every library card displays Best 1RM, Heaviest load, and Sessions directly (no hover-only tooltips), linking through to full charts, **Best Reps** (on Bodyweight exercises), session history, and inline editing that updates across all workout logs.

### History, Cardio & Progress Analytics
* **Cardio Hub:** Log treadmill cooldowns, outdoor runs, walks, and more with duration, distance (km), auto-calculated pace (`min/km`), optional BPM/notes, distance/duration charts, CSV export (`/export/cardio/csv`), and a **+ Cardio** shortcut inside any workout. Activity filter tabs appear dynamically only for cardio types you have logged, and the Dashboard **Log Cardio** button opens the new-session form automatically.
* **Interactive Calendar & Live Session Search:** Includes a Mon–Sun **This Week** strip on the Dashboard and a full monthly calendar on the **History** tab with clickable **Workout** / **Cardio** legend filters, a live session-name search bar that highlights matching days on the calendar in real time, and a **last-5 sessions** view with an expand/collapse toggle.
* **Training Division Progress:** Tracks mean 1RM variation vs. previous session (%), working volume, working sets, average duration, and per-exercise 1RM progression grouped by workout split name (e.g., *Push*, *Pull*, *Legs*, *Upper*).

### Offline-First Gym Logging (PWA + Auto-Sync)
* **Log Even When Your PC Is Off:** When installed to your iPhone Home Screen over HTTPS (e.g., Tailscale Serve), a Service Worker caches the app shell and `/offline` logger while your Exercise Library is synced into IndexedDB.
* **Idempotent Auto-Sync & Queue Control:** Workouts and cardio logged offline are stored safely on-device with client UUIDs (`client_sync_id`), can be reviewed or deleted before syncing, and sync automatically to `/api/sync` without duplicates once your PC is online.

### Security, Performance & Data Ownership
* **Single-User Authentication & Hardening:** Protected by `bcrypt` password hashing, constant-time username checks, 30-day signed `HttpOnly` (`SameSite=Lax`) session cookies, IP-based login rate limiting with automatic stale-IP pruning (5 failed attempts per 15 minutes), and standard HTTP security headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`).
* **SQLite Performance & Integrity:** Configured with WAL mode, 5s busy timeout, `PRAGMA foreign_keys=ON`, foreign-key indexes, `selectinload` eager loading (eliminating N+1 queries), and non-destructive startup migrations.
* **Safe One-Click Backups:** Export workouts (`/export/csv`) or cardio (`/export/cardio/csv`) with spreadsheet formula-injection protection, or download a consistent live SQLite snapshot (`/export/db`) using SQLite's online backup API.

---

## Tech Stack

* **Backend:** Python 3.11+, FastAPI (modular `APIRouter`s + Pydantic validation), SQLModel / SQLAlchemy, Uvicorn
* **Database:** SQLite (`workouts.db`, WAL mode + FK indexes)
* **Frontend:** Jinja2, Pure Modular CSS (Dark & Light themes), Alpine.js, Chart.js
* **Offline / PWA:** Service Worker (`sw.js`), Web App Manifest, IndexedDB
* **Security:** `bcrypt`, Starlette `SessionMiddleware` (`itsdangerous`), `python-dotenv`
* **Testing & CI:** Python `unittest` with isolated in-memory SQLite (`tests/`), automated via GitHub Actions (`.github/workflows/tests.yml`)

---

## Project Structure

```text
v-peak/
├── .github/
│   └── workflows/
│       └── tests.yml                # GitHub Actions CI workflow (auto-runs unit tests)
├── app/
│   ├── main.py                      # FastAPI entrypoint, middleware & router wiring
│   ├── auth.py                      # Session auth guard, security headers, bcrypt & rate limiting
│   ├── config.py                    # Environment variables & timezone config
│   ├── database.py                  # SQLite WAL engine, FK indexes & safe migrations
│   ├── models.py                    # SQLModel tables (Exercise, Workout, Set, Cardio)
│   ├── schemas.py                   # Pydantic request validation schemas
│   ├── templating.py                # Jinja2 setup, local_dt filter & asset version
│   ├── utils.py                     # Shared parsers, timezone helpers & serializers
│   ├── routers/
│   │   ├── auth.py                  # /login, /logout, /health
│   │   ├── dashboard.py             # /, /history
│   │   ├── workouts.py              # /workouts/*, /api/workout-exercises/*, /api/sets/*
│   │   ├── exercises.py             # /exercises/*
│   │   ├── cardio.py                # /cardio/*
│   │   ├── progress.py              # /progress, /api/progress/*
│   │   ├── exports.py               # /export/csv, /export/cardio/csv, /export/db
│   │   └── offline.py               # /sw.js, /offline, /api/offline/bootstrap, /api/sync
│   ├── services/
│   │   ├── exercise_service.py      # Shared find-or-create exercise logic
│   │   ├── pr_calculator.py         # 1RM, bodyweight load, PR checks & division stats
│   │   └── io_handler.py            # Formula-safe CSV export builders
│   ├── static/
│   │   ├── manifest.json            # PWA manifest
│   │   ├── icon.svg                 # App & Home Screen icon
│   │   ├── banner.svg               # Repository header banner
│   │   ├── banner_stretch.svg       # Wide Overview page banner
│   │   ├── sw.js                    # Offline Service Worker
│   │   ├── css/
│   │   │   ├── tokens.css           # Dark & Light theme tokens
│   │   │   ├── base.css             # Reset, typography, tabular-nums
│   │   │   ├── layout.css           # Desktop sidebar & iPhone bottom tab bar shell
│   │   │   ├── components.css       # Cards, buttons, 16px forms, badges, modals
│   │   │   └── pages.css            # Calendar, set rows, exercise grid, charts
│   │   └── js/
│   │       ├── app.js               # Theme switcher & local timestamp helper
│   │       ├── charts.js            # Theme-aware Chart.js factory
│   │       ├── offline.js           # IndexedDB cache, auto-sync & offline logger
│   │       ├── workout.js           # Workout detail & async set logger
│   │       ├── exercises.js         # Live search, 6-mode sort & filter controller
│   │       ├── history.js           # Monthly calendar, legend filters & live search
│   │       ├── progress.js          # Division analytics controller
│   │       ├── cardio.js            # Cardio hub controller
│   │       └── exercise_detail.js   # Exercise detail charts controller
│   └── templates/
│       ├── partials/
│       │   └── head_common.html     # Shared meta tags, theme init & parallel CSS links
│       ├── base.html                # Dual-device shell & navigation
│       ├── macros.html              # Reusable UI macros
│       ├── login.html
│       ├── index.html               # Data-first dashboard & weekly strip
│       ├── new_workout.html         # Live vs. Past workout starter
│       ├── workout_detail.html      # Async set logger, PR badges & modals
│       ├── cardio.html              # Cardio quick-logger, dynamic filter tabs & charts
│       ├── history.html             # Full monthly calendar with filters & search
│       ├── exercises.html           # Instant-search grouped exercise library
│       ├── exercise_detail.html     # Variant switcher, charts, Best Reps & edit form
│       ├── progress.html            # Training division analytics
│       └── offline.html             # Cached offline gym logger
├── tests/
│   └── test_app.py                  # Isolated in-memory unittest suite
├── requirements.txt
├── .env                             # Local secrets (gitignored)
├── .gitignore
└── workouts.db                      # SQLite database (gitignored)
```

---

## Local Setup

### 1. Clone & Install Dependencies

```bash
git clone https://github.com/VascoDaniel5/v-peak.git
cd v-peak

python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Generate Credentials & Configure `.env`

Generate a random `SECRET_KEY` and a `bcrypt` password hash:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
python3 -c "import bcrypt, getpass; pw = getpass.getpass('Password: '); print(bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode())"
```

Create `.env` in the project root:

```env
APP_ENV=development
SECRET_KEY=your-generated-secret-key
ADMIN_USERNAME=your-username
ADMIN_PASSWORD_HASH=your-generated-bcrypt-hash
DATABASE_URL=sqlite:///./workouts.db
APP_TIMEZONE=Europe/Lisbon
HTTPS_ONLY=false
```

### 3. Run the Server

```bash
uvicorn app.main:app --host 127.0.0.1 --port 8000 --reload
```

Open `http://127.0.0.1:8000` in your browser and sign in.

### 4. Run Tests

The test suite uses an isolated in-memory SQLite database and never modifies `workouts.db`. It runs automatically on GitHub Actions for every push and Pull Request to `main`, or locally with:

```bash
./.venv/bin/python -m unittest discover -s tests -v
```

---

## Self-Hosting (systemd + Tailscale HTTPS + iPhone PWA)

For private, self-hosted access across your devices over HTTPS using Tailscale (with zero public internet exposure or open router ports):

1. Set `APP_ENV=production` and `HTTPS_ONLY=true` in `.env` (this hides `/docs` & `/redoc` and enforces HTTPS-only session cookies).
2. Run Uvicorn behind a `systemd` user service with proxy headers enabled:
   ```ini
   ExecStart=/path/to/.venv/bin/uvicorn app.main:app --host 127.0.0.1 --port 8000 --proxy-headers --forwarded-allow-ips="127.0.0.1"
   ```
3. In the [Tailscale Admin Console](https://login.tailscale.com/admin/dns), ensure **MagicDNS** and **HTTPS Certificates** are enabled for your tailnet.
4. Expose the local app over HTTPS exclusively to your Tailscale devices using `tailscale serve`:
   ```bash
   tailscale serve --bg 8000
   ```
   Verify the active route and get your private `https://<machine-name>.<tailnet-name>.ts.net` URL with:
   ```bash
   tailscale serve status
   ```
5. Open your Tailscale HTTPS URL in iPhone Safari, sign in, and tap **Share → Add to Home Screen**. This installs V-Peak as a full-screen PWA and caches your exercise library so you can log workouts offline even when your PC is turned off.

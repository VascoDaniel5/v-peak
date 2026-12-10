# V-Peak

A personal, privacy-first, self-hosted workout tracker built with FastAPI, SQLModel, and SQLite. Designed for fast mobile logging at the gym with zero third-party tracking, full ownership of your data, and clean progression analytics.

## Features

### Workout Logging
* **Live & Past Sessions:** Start a live workout at the gym with just a title and location, resume it anytime from the dashboard banner, and wrap up at the end with auto-calculated duration, avg/max BPM, bodyweight, and notes. Past workouts can also be logged upfront.
* **No-Reload Set Tracking:** Log, edit, and delete sets asynchronously without page refreshes or scroll jumps.
* **Advanced Set Types:** Supports **Warmup**, **Feeder**, **Failure**, and **Cluster** sets (with individual sub-cluster rep tracking).
* **Automatic PR & 1RM Detection:** Estimates 1RM using the Epley formula on working sets and flags new all-time personal records automatically.
* **View & Edit Modes:** Saved workouts open in a clean, collapsed View Mode with a **Collapse All** button and an **Edit Workout** toggle.

### Exercise Library
* **Grouped Variants:** Exercises sharing the same name (e.g., *Leg Extension — Discs* vs. *Leg Extension — Bricks*) are grouped under a single card in the library, with variant switcher tabs on the detail page.
* **Muscle Organization:** Filter and organize exercises by **Muscle Group** (`Chest`, `Back`, `Legs`, `Bicep`, `Tricep`, `Shoulders`, `Abdomen`) alongside detailed **Muscles Trained** notes.
* **Hover Previews & Full Stats:** Hover over any library card for quick stats (Best 1RM, heaviest weight, sessions, working sets), or click through for full charts, session history, and inline editing that updates across all workout logs.

### History, Cardio & Progress Analytics
* **Cardio Hub:** Log treadmill cooldowns, outdoor runs, walks, and more with duration, distance (km), auto-calculated pace (`min/km`), optional BPM/notes, activity filters, distance/duration charts, CSV export (`/export/cardio/csv`), and a **+ Add Cardio** shortcut directly inside any workout session.
* **Interactive Calendar:** Includes a Mon–Sun **This Week** strip on the Dashboard and a full monthly calendar on the **History** tab, color-coding lifting sessions (green) and cardio sessions (blue).
* **Training Division Progress:** Tracks volume, working sets, average duration, and per-exercise 1RM progression grouped by workout split name (e.g., *Push*, *Pull*, *Legs*, *Arms*, *Chest & Back*, *Upper*).

### Security & Data Ownership
* **Single-User Authentication:** Protected by `bcrypt` password hashing, 30-day signed `HttpOnly` session cookies, and IP-based login rate limiting (5 failed attempts per 15 minutes, with reverse-proxy header support).
* **SQLite Hardening:** Configured with WAL mode, busy timeouts, and non-destructive startup migrations.
* **One-Click Backups:** Export your full workout log to CSV (`/export/csv`) or download a live SQLite snapshot (`/export/db`) using SQLite's online backup API.

---

## Tech Stack

* **Backend:** Python 3.11+, FastAPI, SQLModel / SQLAlchemy, Uvicorn
* **Database:** SQLite (`workouts.db`)
* **Frontend:** Jinja2, Tailwind CSS, Alpine.js, Chart.js
* **Security:** `bcrypt`, Starlette `SessionMiddleware` (`itsdangerous`), `python-dotenv`

---

## Project Structure

```text
my-workout-app/
├── app/
│   ├── main.py                  # FastAPI routes, auth middleware, JSON APIs
│   ├── config.py                # Environment variables & timezone config
│   ├── database.py              # SQLite engine, WAL pragmas, safe migrations
│   ├── models.py                # SQLModel schemas (Exercise, Workout, Set)
│   ├── services/
│   │   ├── pr_calculator.py     # 1RM estimation, PR checks, division stats
│   │   └── io_handler.py        # CSV export builder
│   ├── static/
│   │   └── css/
│   │       └── style.css        # V-Peak theme & component styles
│   └── templates/
│       ├── base.html
│       ├── login.html
│       ├── index.html           # Dashboard, active banner, weekly strip
│       ├── new_workout.html     # Live vs. Past workout starter
│       ├── workout_detail.html  # Async set logger, post-workout cardio & wrap-up modal
│       ├── cardio.html          # Cardio quick-logger, charts & history
│       ├── history.html         # Full monthly calendar (workouts & cardio)
│       ├── exercises.html       # Grouped library with hover previews
│       ├── exercise_detail.html # Variant switcher, charts, edit form
│       └── progress.html        # Training division analytics
├── .env                         # Local secrets (gitignored)
├── .env.example                 # Template for environment variables
├── .gitignore
└── workouts.db                  # SQLite database (gitignored)
```

---

## Local Setup

### 1. Clone & Install Dependencies

```bash
git clone [https://github.com/](https://github.com/)<your-username>/<your-repo>.git
cd <your-repo>

python3 -m venv .venv
source .venv/bin/activate
pip install fastapi uvicorn sqlmodel jinja2 python-multipart python-dotenv itsdangerous bcrypt
```

### 2. Generate Credentials & Configure `.env`

Generate a random `SECRET_KEY` and a `bcrypt` password hash:

```bash
python3 -c "import secrets; print(secrets.token_urlsafe(32))"
python3 -c "import bcrypt, getpass; pw = getpass.getpass('Password: '); print(bcrypt.hashpw(pw.encode(), bcrypt.gensalt()).decode())"
```

Copy `.env.example` to `.env` and fill in your values:

```bash
cp .env.example .env
```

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

---

## Self-Hosting (systemd + Tailscale HTTPS)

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
5. Access V-Peak over HTTPS from any device signed into your tailnet, and use `/health` for uptime checks.

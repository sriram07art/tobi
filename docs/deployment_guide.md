# Deployment Guide — StudyFlow (Student Study Planner)

This guide covers environment configuration, choosing a host that **preserves your SQLite file across restarts and redeploys**, step-by-step setup, backups, and troubleshooting.

---

## 1. Environment Variables Checklist

Copy `.env.example` to `.env` locally (never commit `.env`), or configure these in your hosting dashboard:

| Variable | Local Development | Production | Notes |
|---|---|---|---|
| `FLASK_ENV` | `development` | `production` | Turns `DEBUG` **off** and requires a strong `SECRET_KEY`. |
| `SECRET_KEY` | dev fallback allowed | **Required** random 64-char hex | Generate via `python3 -c "import secrets; print(secrets.token_hex(32))"`. |
| `DATABASE_PATH` | `instance/studyflow.db` | Persistent disk path (e.g. `/var/data/studyflow.db`) | Must live on **persistent storage**, not ephemeral container disk. |
| `SESSION_COOKIE_SECURE` | `false` | `true` | Sends cookies over HTTPS only and enables HSTS. |
| `PORT` | `5000` | Set by host | Read automatically by `gunicorn.conf.py`. |

---

## 2. Hosting Comparison (Checked December 2026)

> **Important:** Hosting prices and free-tier limits change often. Always re-verify on the provider’s official pricing page before subscribing.

| Host | Entry Plan (Dec 2026) | SQLite Persists Across Restarts & Redeploys? | Beginner Ease | Trade-offs |
|---|---|---|---|---|
| **[PythonAnywhere](https://www.pythonanywhere.com/pricing/)** *(Recommended for free college demo)* | **Beginner `$0/mo`** (100 CPU-sec/day, 1 web app, free HTTPS) · Developer `$10/mo` (`$100/yr`) | **Yes** — persistent home filesystem on all plans (including free) | Easiest for Python/Flask beginners (built-in console & WSGI UI) | Uses PythonAnywhere’s WSGI server rather than Gunicorn; no MySQL on new free accounts (SQLite works on all accounts); manual `git pull` + reload. |
| **[Railway](https://railway.com/pricing)** *(Best Git-push Gunicorn option)* | Free `$0` · **Hobby `$5/mo`** (includes `$5` usage credit) + Volumes `$0.15/GB/mo` | **Yes** — attach a persistent Volume (e.g. mounted at `/var/data`) | Easy GitHub push deploy | Metered CPU/RAM/volume billing above `$5` credit; requires card for Hobby. |
| **[Render](https://render.com/pricing)** | Free `$0` (**no persistent disk!**) · Paid Web Service **`$7/mo`** (512 MB) + Disk `$0.25/GB/mo` | **Free: NO** (SQLite wiped on restart/redeploy) · **Paid + Disk: YES** | Easy GitHub push deploy | Must pay for both web service and disk to keep SQLite data; zero-downtime deploys disabled when a disk is attached. |
| **[Fly.io](https://fly.io/pricing/)** | Free personal plan (`$5/mo` usage credit, added Nov 2026) · Pay-as-you-go + Volumes `$0.15/GB/mo` | **Yes** — mount persistent NVMe Volume | Moderate (requires CLI + Dockerfile) | More setup steps than PythonAnywhere/Railway for first-time deployers. |

**Recommendation:**
- For a **\$0 college project submission / viva**: **PythonAnywhere Beginner** keeps SQLite files safely across reloads and includes free HTTPS.
- For a **Git-push Gunicorn production setup** with persistent SQLite: **Railway Hobby** (`$5/mo`) with a Volume mounted at `/var/data` (or **Render Paid** + Persistent Disk).

---

## 3. Option A — Deploy on PythonAnywhere (Free, Persistent SQLite)

1. Create a free account at <https://www.pythonanywhere.com>.
2. Open a **Bash console** and clone your repo:
   ```bash
   git clone https://github.com/<your-username>/<your-repo>.git studyflow
   cd studyflow
   python3.12 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
3. Create `.env` (generate your own key!):
   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_hex(32))"
   nano .env
   ```
   Set:
   ```ini
   FLASK_ENV=production
   SECRET_KEY=<paste-generated-hex>
   DATABASE_PATH=/home/<your-username>/studyflow/instance/studyflow.db
   SESSION_COOKIE_SECURE=true
   ```
4. Initialize the SQLite database (with foreign keys enabled):
   ```bash
   python init_db.py
   ```
5. In the **Web** tab → **Add a new web app** → **Manual configuration** → **Python 3.12**.
6. Set **Virtualenv** to `/home/<your-username>/studyflow/.venv`.
7. Open the **WSGI configuration file** and replace its contents with:
   ```python
   import sys
   from pathlib import Path
   from dotenv import load_dotenv

   project_root = Path("/home/<your-username>/studyflow")
   sys.path.insert(0, str(project_root))
   load_dotenv(project_root / ".env")

   from app import create_app
   application = create_app("production")
   ```
8. Click **Reload** on the Web tab and open `https://<your-username>.pythonanywhere.com/health`.
   Expected JSON:
   ```json
   {"database": "sqlite", "foreign_keys": true, "status": "ok", "tables": 6}
   ```

---

## 4. Option B — Deploy with Gunicorn on Railway or Render (Persistent Volume)

1. Push the repository to GitHub (confirm `.env` and `instance/*.db` are **not** committed).
2. Create a new Web Service from the repo:
   - **Build command:** `pip install -r requirements.txt`
   - **Start command:** `gunicorn -c gunicorn.conf.py "run:app"` (also in `Procfile`)
   - **Health check path:** `/health`
3. Attach a **Persistent Volume / Disk** mounted at **`/var/data`**.
4. Set environment variables:
   - `FLASK_ENV=production`
   - `SECRET_KEY=<output of python3 -c "import secrets; print(secrets.token_hex(32))">`
   - `DATABASE_PATH=/var/data/studyflow.db`
   - `SESSION_COOKIE_SECURE=true`
5. Deploy! `create_app()` automatically runs idempotent `init_schema()` on startup, creating `/var/data/studyflow.db` on the mounted disk if it doesn't exist yet.
6. Verify persistence (`TC-09`): register a test student, add a subject, **restart/redeploy** the service, and confirm the subject is still present.

---

## 5. Database Backup & Restore

Never copy a live WAL-mode SQLite file with plain `cp` while requests are running. Use the included safe online backup script:

```bash
python3 scripts/backup_db.py --dest backups --keep 14
```

- Uses SQLite’s `.backup()` API and immediately runs `PRAGMA integrity_check;`.
- Keeps the newest 14 backups automatically.
- On PythonAnywhere, add it under the **Tasks** tab to run daily.

**Restore from backup:**
1. Stop the web app / reload pause.
2. Replace the active DB file with the verified backup:
   ```bash
   cp backups/studyflow_backup_YYYYMMDD_HHMMSS.db /path/to/studyflow.db
   rm -f /path/to/studyflow.db-wal /path/to/studyflow.db-shm
   ```
3. Start / reload the web app and check `/health`.

---

## 6. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `RuntimeError: SECRET_KEY environment variable must be set...` | Running with `FLASK_ENV=production` and missing/placeholder `SECRET_KEY` | Generate a 64-char hex secret and set `SECRET_KEY` in `.env` or host env vars. |
| Logged out immediately after login | `SESSION_COOKIE_SECURE=true` while testing over plain `http://` | Set `SESSION_COOKIE_SECURE=false` locally; keep `true` on HTTPS production. |
| Data disappears after restart/redeploy | SQLite stored on ephemeral disk (e.g. Render Free) | Mount a persistent disk / use PythonAnywhere and point `DATABASE_PATH` to it. |
| `sqlite3.OperationalError: database is locked` | Too many concurrent writers or high worker count | Keep `GUNICORN_WORKERS=1` or `2`; verify `journal_mode = WAL` and `busy_timeout = 5000`. |
| `"Form session expired"` on POST | Stale tab, missing CSRF token, or `SECRET_KEY` changed across workers | Refresh the form and ensure every Gunicorn worker shares the exact same `SECRET_KEY`. |
| Charts blank on `/progress` | CDN blocked or JS error | Exact-data HTML tables below the charts stay readable; check DevTools Network/Console for `cdn.jsdelivr.net`. |

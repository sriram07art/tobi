# Deployment Guide — StudyFlow (Student Study Planner)

This beginner-friendly guide explains how to deploy **StudyFlow** from GitHub (`sriram07art/tobi`, branch `main`) as a live HTTPS website while **keeping your SQLite database safe across restarts and redeploys**.

---

## 1. Environment Variables Checklist

Never commit a real `.env` file or secret key to GitHub. Set these variables in your hosting dashboard (**Variables** tab on Railway):

| Variable | Local Development | Production (Railway) | Purpose |
|---|---|---|---|
| `FLASK_ENV` | `development` | `production` | Turns `DEBUG` **off** and enforces strict production settings. |
| `SECRET_KEY` | dev fallback allowed | **Required** random 64-char hex | Signs session cookies & CSRF tokens. Generate with `python3 -c "import secrets; print(secrets.token_hex(32))"`. |
| `DATABASE_PATH` | `instance/studyflow.db` | `/var/data/studyflow.db` | Must point inside your **mounted persistent volume** so student data survives restarts and redeploys. |
| `SESSION_COOKIE_SECURE` | `false` | `true` | Sends cookies over HTTPS only and enables HSTS. |
| `GUNICORN_WORKERS` | — | `1` | Keeps memory low and avoids SQLite write locks on a small server. |
| `GUNICORN_THREADS` | — | `4` | Handles multiple concurrent student requests smoothly with 1 worker. |
| `PORT` | `5000` | *(injected automatically by Railway)* | Read automatically by `gunicorn.conf.py`. |

---

## 2. Hosting Comparison (Verified December 2026)

> **Note:** Cloud pricing and free tiers change periodically. Re-check the official pricing page before upgrading.

| Host | Free Tier (Dec 2026) | Card Required? | SQLite Persists Across Restarts & Redeploys? | Best Use |
|---|---|---|---|---|
| **[Railway](https://docs.railway.com/pricing/free-plan)** *(Recommended)* | **Free `$0/mo`** (`$5/mo` recurring usage credit, sleeps after 5–10 min idle, wakes on next request) · Hobby `$5/mo` always-on | **No** (for Free) | **Yes** — Free includes **1 persistent volume (`0.5 GB`)** | Easiest GitHub → Gunicorn HTTPS deploy with persistent SQLite. |
| **[PythonAnywhere](https://help.pythonanywhere.com/pages/FreeAccountsFeatures/)** | **Free `$0/mo`** (100 CPU-sec/day, `512 MiB` disk, 1 web app, 1 worker, **1-month expiry**) | **No** | **Yes** — persistent home filesystem | Simple browser-console WSGI hosting (manual monthly renewal click; no MySQL/scheduled task on free accounts created after Jan 2026). |
| **[Fly.io](https://fly.io/changelog/introducing-the-free-plan/)** | `$5/mo` usage credit with card (`$1` / 7 days without card) | Yes (for ongoing free) | **Yes** — persistent NVMe volumes (`$0.15/GB/mo`) | Needs a `Dockerfile`, `fly.toml`, and CLI. |
| **[Render](https://render.com/docs/free)** | Free `$0/mo` web service | No | **NO** — ephemeral filesystem wipes SQLite on restart/redeploy | Only safe for SQLite on **Paid + Persistent Disk** plans. |

---

## 3. Recommended: Step-by-Step Deployment on Railway

Railway automatically reads:
- **`.python-version`** (`3.12`) for the Python runtime
- **`requirements.txt`** to install Flask, Flask-WTF, Gunicorn, etc.
- **`Procfile`** (`web: gunicorn -c gunicorn.conf.py "run:app"`) to start the production server
- **`gunicorn.conf.py`** to bind `0.0.0.0:$PORT` and stream logs cleanly

### Step 1 — Confirm GitHub Is Up to Date
Make sure `sriram07art/tobi` (`main`) has the latest commits (including Focus Mode and this guide) and contains **no** `.env`, `instance/*.db`, or `logs/` files.

### Step 2 — Create Your Railway Project
1. Go to <https://railway.com> and sign in with **GitHub** (no credit card needed for the Free plan).
2. Click **New Project** → **Deploy from GitHub repo**.
3. Select **`sriram07art/tobi`** (branch `main`).
4. Wait for Railway to detect Python and create the service card.

### Step 3 — Attach Persistent Storage (CRITICAL for SQLite!)
> Do **this before** adding real users, otherwise data will live on the temporary container disk and be erased on redeploy.

1. Click your **StudyFlow service card** on the Railway canvas.
2. Open **Settings** → **Volumes** (or right-click canvas → **Volume** and attach it to your service).
3. Set **Mount Path** to:
   ```text
   /var/data
   ```
4. Save the volume.

### Step 4 — Set Environment Variables
1. On your service card, click the **Variables** tab.
2. Generate a strong secret key locally (never share it publicly):
   ```bash
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
3. Add these variables:
   - `FLASK_ENV` = `production`
   - `SECRET_KEY` = *(paste the 64-character hex string you generated)*
   - `DATABASE_PATH` = `/var/data/studyflow.db`
   - `SESSION_COOKIE_SECURE` = `true`
   - `GUNICORN_WORKERS` = `1`
   - `GUNICORN_THREADS` = `4`
4. Optional health check: Under **Settings** → **Deploy** → **Healthcheck Path**, enter `/health`.

### Step 5 — Generate Your Public HTTPS URL
1. Go to **Settings** → **Networking** → **Public Networking**.
2. Click **Generate Domain**.
3. Railway gives you a free HTTPS URL like `https://<your-app>.up.railway.app`.

### Step 6 — Redeploy & Verify Health
1. Click **Deploy** (if not already triggered automatically after variable/volume changes).
2. Open **Deploy Logs** — confirm you see Gunicorn listening on `0.0.0.0:<PORT>` with no `RuntimeError` or permission errors.
3. Open `https://<your-app>.up.railway.app/health`. Expected JSON:
   ```json
   {"database": "sqlite", "foreign_keys": true, "status": "ok", "tables": 7}
   ```
   *(StudyFlow automatically creates all 7 tables and 14 indexes on `/var/data/studyflow.db` on first startup.)*

### Step 7 — Test Real Data Persistence
1. Register a test student on your live URL.
2. Add 1 subject and complete 1 Focus Mode session or task.
3. In Railway, **Restart** (or **Redeploy**) the service.
4. Refresh and log back in — confirm your test subject and session are **still there**.

> **Note about migrating local data:** Your local `instance/studyflow.db` is intentionally kept out of GitHub for privacy. New live users register cleanly on the deployed site.

---

## 4. Alternative: Free Deployment on PythonAnywhere

1. Create a free account at <https://www.pythonanywhere.com>.
2. Open a **Bash console**, clone `sriram07art/tobi`, create a Python 3.12 virtualenv, and run `pip install -r requirements.txt`.
3. Create `.env` with `FLASK_ENV=production`, a generated `SECRET_KEY`, `DATABASE_PATH=/home/<your-username>/studyflow/instance/studyflow.db`, and `SESSION_COOKIE_SECURE=true`.
4. Run `python init_db.py`.
5. On the **Web** tab → **Add a new web app** → **Manual configuration** → **Python 3.12** → set Virtualenv path.
6. Point the WSGI configuration file to `from app import create_app; application = create_app("production")` (loading `.env` first with `dotenv`).
7. Click **Reload** and open `https://<your-username>.pythonanywhere.com/health` — expect `"tables": 7` and `"foreign_keys": true`.
8. Remember to renew free PythonAnywhere web apps before their **1-month expiry** notice.

---

## 5. Database Backup & Restore

Never copy a live WAL-mode SQLite file with plain `cp` while requests are running — that can miss committed data still sitting in `-wal` or produce a corrupted file. Use the included safe online backup script:

```bash
python3 scripts/backup_db.py --db /var/data/studyflow.db --dest /var/data/backups --keep 14
```

What the script guarantees:
- Opens the live database in **read-only URI mode** (`?mode=ro`) so it never modifies production data.
- Uses SQLite's online `.backup()` API into a temporary file on the same mount.
- Verifies **both** `PRAGMA integrity_check;` and `PRAGMA foreign_key_check;` before atomically moving the file into place.
- Applies restrictive `0600` permissions, removes incomplete temp files on any failure, and uses collision-resistant UTC microsecond filenames (`studyflow_backup_YYYYMMDD_HHMMSS_ffffffZ.db`).
- Keeps the newest `14` backups deterministically (by filename) so the `0.5 GB` volume does not fill up. Local `backups/` files are ignored by `.gitignore` so user data cannot be accidentally committed.

### Important: Same-Volume Backups vs. Off-Volume Backups

> **Warning:** Storing backups in `/var/data/backups` places them on the **same Railway volume** as `/var/data/studyflow.db`. Same-volume backups help recover from accidental row deletions or bad app updates, **NOT** from volume deletion, disk corruption, or account loss.

Periodically download an **off-volume copy** to your own secure computer or encrypted storage:
1. Open a terminal connected to your Railway project via the [Railway CLI](https://docs.railway.com/guides/cli):
   ```bash
   railway ssh -- "cat /var/data/backups/<backup-filename>.db" > ./<backup-filename>.db
   ```
   *(Or copy the verified backup out through your hosting console / SFTP if using a VPS or PythonAnywhere.)*
2. Store off-volume backups privately (they contain student accounts and hashed passwords) — **never** commit them to GitHub.

### Safe Restore Procedure

Follow these steps in order — **never overwrite a live, running database**:

1. **Stop / pause the web service** (or scale replicas to `0`) so Gunicorn closes all SQLite connections cleanly.
2. **Verify the backup file BEFORE touching the live database** (must print `ok` and zero foreign-key rows):
   ```bash
   BACKUP="/var/data/backups/studyflow_backup_YYYYMMDD_HHMMSS_ffffffZ.db"
   test -f "$BACKUP"
   python3 -c "import sqlite3, sys; c = sqlite3.connect(f'file:{sys.argv[1]}?mode=ro', uri=True); ic = c.execute('PRAGMA integrity_check;').fetchone()[0]; fk = c.execute('PRAGMA foreign_key_check;').fetchall(); c.close(); print('integrity:', ic, 'fk_errors:', len(fk)); sys.exit(0 if ic == 'ok' and not fk else 1)" "$BACKUP"
   ```
3. **Preserve a rollback copy** of the existing live database (and its `-wal`/`-shm` sidecars if present) while the service is stopped:
   ```bash
   ROLLBACK="/var/data/studyflow.rollback_$(date -u +%Y%m%d_%H%M%SZ).db"
   cp -p /var/data/studyflow.db "$ROLLBACK"
   [ -f /var/data/studyflow.db-wal ] && cp -p /var/data/studyflow.db-wal "${ROLLBACK}-wal" || true
   [ -f /var/data/studyflow.db-shm ] && cp -p /var/data/studyflow.db-shm "${ROLLBACK}-shm" || true
   ```
4. **Replace the database and clear stale WAL/SHM sidecar files** (old sidecars must never be replayed onto a restored database):
   ```bash
   cp "$BACKUP" /var/data/studyflow.db.restore_tmp
   chmod 600 /var/data/studyflow.db.restore_tmp
   rm -f /var/data/studyflow.db-wal /var/data/studyflow.db-shm
   mv -f /var/data/studyflow.db.restore_tmp /var/data/studyflow.db
   ```
5. **Verify ownership & permissions** match the user running Gunicorn (e.g., `ls -la /var/data/studyflow.db` — if running non-root, ensure the app UID owns the file and has read/write access; avoid leaving stale `-wal`/`-shm` files).
6. **Restart the service.**
7. **Verify `/health` immediately** at `https://<your-app>.up.railway.app/health`:
   ```json
   {"database": "sqlite", "foreign_keys": true, "status": "ok", "tables": 7}
   ```
   Confirm you can log in and view expected records before deleting `"$ROLLBACK"`.

### Rollback Procedure (If Restoration Fails)

1. Stop the web service again.
2. Restore the saved rollback copy and its sidecar files:
   ```bash
   rm -f /var/data/studyflow.db-wal /var/data/studyflow.db-shm
   cp -p "$ROLLBACK" /var/data/studyflow.db
   [ -f "${ROLLBACK}-wal" ] && cp -p "${ROLLBACK}-wal" /var/data/studyflow.db-wal || true
   [ -f "${ROLLBACK}-shm" ] && cp -p "${ROLLBACK}-shm" /var/data/studyflow.db-shm || true
   chmod 600 /var/data/studyflow.db
   ```
3. Restart the service and confirm `/health` returns `"status": "ok"`, `"foreign_keys": true`, and `"tables": 7`.

---

## 6. Troubleshooting

| Symptom | Likely Cause | Fix |
|---|---|---|
| `RuntimeError: SECRET_KEY environment variable must be set...` | `FLASK_ENV=production` without a real `SECRET_KEY` | Generate a 64-char hex secret and save it in **Variables**. |
| `sqlite3.OperationalError: attempt to write a readonly database` or `unable to open database file` | Mounted volume path mismatch or directory permissions | Confirm Volume Mount Path is `/var/data` (no trailing space) and `DATABASE_PATH=/var/data/studyflow.db`. If running non-root, check Railway's volume write access docs (`RAILWAY_RUN_UID=0`). |
| Logged out immediately after logging in | `SESSION_COOKIE_SECURE=true` over plain `http://` | Always open your live site via `https://` (`*.up.railway.app`). |
| Data resets after redeploy | `DATABASE_PATH` is not inside `/var/data` | Set `DATABASE_PATH=/var/data/studyflow.db` and verify `/var/data` is mounted as a persistent Volume. |
| `sqlite3.OperationalError: database is locked` | Too many concurrent writers | Keep `GUNICORN_WORKERS=1` and `GUNICORN_THREADS=4`. |
| `"Form session expired"` on POST | Stale tab, or `SECRET_KEY` changed between deploys | Refresh the page and keep a single fixed `SECRET_KEY`. |
| App takes ~3–5 seconds to wake up | Normal Railway Free sleep after 5–10 min idle | Data is safe on the volume; upgrade to Hobby (`$5/mo`) only if you want always-on responses. |
| Charts blank on `/progress` | CDN blocked in browser | Exact-data HTML tables below both charts remain readable; check DevTools Network tab for `cdn.jsdelivr.net`. |

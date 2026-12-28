# StudyFlow — Student Study Planner

A calm, beginner-friendly full-stack college web application built with **Python Flask, SQLite, Jinja2, Bootstrap 5, and Chart.js**. Students can register, log in, and manage their subjects, daily/weekly study timetables, assignments, exams, daily tasks, in-app deadline reminders, and academic progress in one private workspace.

---

## Features

- **Secure Accounts & Privacy**: Registration, login, logout (POST + CSRF), salted `scrypt` password hashing, `HttpOnly` / `SameSite=Lax` / `Secure` session cookies, strict per-user ownership checks (404 on other students’ records), password-verified email changes, and password updates.
- **Subjects**: Create, edit, delete, search, and sort courses with codes, accessible color dots, and weekly hour targets. Delete confirmation clearly explains cascading removals while preserving personal daily tasks (`ON DELETE SET NULL`).
- **Study Planner & Timetable**: Daily and weekly (Monday–Sunday) views, date navigation, completion checkboxes, `end_time > start_time` validation, and non-blocking overlap warnings.
- **Assignments**: Full CRUD with priority, status (`Not started`, `In progress`, `Completed`), dynamic `Overdue` badges (icon + text + color), search, subject/status/overdue filtering, and safe sorting.
- **Exams**: Upcoming and Past tabs with chronological ordering, live countdown badges, venue, and optional syllabus notes.
- **Daily Tasks**: Quick-add dated to-do checklist with optional subject tags, completion counts, edit modals, and deletion.
- **Live Dashboard & In-App Reminders**: Today’s sessions (inline completion toggle) and tasks, overdue items, upcoming deadlines, next exam countdown, computed deadline reminders (overdue, assignments due within 3 days, exams within 7 days), `+ Add` quick actions, and weekly progress bar — all driven strictly by stored database records.
- **Progress Analytics**: Weekly KPI cards, week switcher, subject filter, two **Chart.js** bar charts (`Daily study hours` and `4-week trend`) fed by `GET /progress/data`, exact-data accessible HTML tables underneath each chart, and per-subject target progress bars.
- **Responsive Design & Security**: Matches the **StudyFlow** design system across mobile (`360 px` bottom nav + `More` sheet), tablet (`768 px`), and desktop (`>= 992 px` persistent sidebar). Strict CSP (no inline scripts), security headers, `no-store` caching on private pages, custom 400/CSRF/403/404/413/500 pages, and sensitive-data log redaction.

---

## Folder Structure

```text
studyflow/
├── app/
│   ├── __init__.py          # Flask app factory, CSP/headers, CSRF, logging, error handlers
│   ├── config.py            # Base / Development / Testing / Production config classes
│   ├── db.py                # SQLite connection helper (foreign keys ON, WAL, Row factory)
│   ├── schema.sql           # Normalized 6-table schema, CHECK constraints, cascades, 11 indexes
│   ├── auth_utils.py        # @login_required, validators, safe redirect & ownership helpers
│   ├── validators.py        # Shared date/time/ID/color validators and formatters
│   ├── routes/              # Modular Blueprints (main, auth, dashboard, subjects, planner,
│   │                          assignments, exams, tasks, progress, profile)
│   ├── services/
│   │   └── analytics.py     # Real-data dashboard, reminder, and progress calculations
│   ├── templates/           # Jinja2 templates (base, app_base, auth, modules, errors)
│   └── static/
│       ├── css/style.css    # StudyFlow design tokens layered on Bootstrap 5
│       └── js/              # app.js (toggles, confirm, auto-submit), progress.js (Chart.js)
├── docs/
│   ├── database_design.md   # Mermaid ER diagram, cascade rules, indexes, assumptions
│   ├── manual_qa_checklist.md # Mobile/tablet/desktop manual checklist (TC-01..TC-16)
│   └── deployment_guide.md  # Verified host comparison, setup, backup & troubleshooting
├── scripts/
│   └── backup_db.py         # Safe online SQLite backup using .backup() + integrity check
├── tests/                   # 55 automated pytest checks (Phases 1–6)
├── init_db.py               # Standalone DB initialization/verification script
├── run.py                   # Dev runner and Gunicorn WSGI entry point (`run:app`)
├── gunicorn.conf.py         # Production Gunicorn config tuned for SQLite WAL
├── Procfile                 # PaaS start command
├── pytest.ini               # Configures pythonpath for easy pytest runs
├── requirements.txt         # Pinned dependencies
└── .env.example             # Environment variable template
```

---

## Local Setup

1. **Create and activate a virtual environment** (Python 3.12+ recommended):
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate        # Windows PowerShell: .venv\Scripts\Activate.ps1
   ```
2. **Install dependencies**:
   ```bash
   pip install -r requirements.txt
   ```
3. **Configure environment variables**:
   ```bash
   cp .env.example .env
   python3 -c "import secrets; print(secrets.token_hex(32))"
   ```
   Paste the generated value into `SECRET_KEY` inside `.env`. Keep `SESSION_COOKIE_SECURE=false` for local `http://127.0.0.1:5000`.
4. **Initialize the SQLite database** (enables foreign keys & creates all 6 tables + 11 indexes):
   ```bash
   python init_db.py
   ```
   Expected output: `Foreign keys enabled: True`, `Tables (6)`, `Indexes (11)`.
5. **Run the development server**:
   ```bash
   python run.py
   ```
   Open <http://127.0.0.1:5000> and register your first student account!

---

## Database Design

Six normalized tables with `PRAGMA foreign_keys = ON` and `PRAGMA journal_mode = WAL`:

- `users` (`id`, `full_name`, `email` unique case-insensitive, `password_hash`, `academic_label`, `created_at`)
- `subjects` (`id`, `user_id` FK, `name` unique per user, `code`, `color`, `weekly_target_hours`, `created_at`)
- `study_sessions` (`id`, `user_id` FK, `subject_id` FK, `topic`, `start_at`, `end_at > start_at`, `status`, `created_at`)
- `assignments` (`id`, `user_id` FK, `subject_id` FK, `title`, `description`, `due_at`, `priority`, `status`, `completed_at`, `created_at`)
- `exams` (`id`, `user_id` FK, `subject_id` FK, `title`, `exam_at`, `venue`, `syllabus_notes`, `created_at`)
- `tasks` (`id`, `user_id` FK, `subject_id` FK nullable `ON DELETE SET NULL`, `title`, `task_date`, `is_completed`, `completed_at`, `created_at`)

See [docs/database_design.md](docs/database_design.md) for the complete Mermaid ER diagram, cascade rules, index list, and reconciled assumptions.

---

## Routes Overview

All `POST` routes require a valid CSRF token. All private routes enforce `@login_required` and scope every query to `g.user["id"]` (returning `404` for another user’s record IDs).

| Method | URL | Access | Purpose |
|---|---|---|---|
| `GET` | `/` | Public | Landing page (redirects signed-in students to `/dashboard`) |
| `GET` | `/health` | Public | Readiness check JSON (`status`, `foreign_keys`, `tables`) |
| `GET, POST` | `/register` | Public | Register a student account |
| `GET, POST` | `/login` | Public | Sign in and start a secure session |
| `POST` | `/logout` | Private | Clear session and redirect to `/login` |
| `GET` | `/dashboard` | Private | Today’s plan, overdue items, deadlines, next exam, reminders, weekly bar |
| `GET` / `POST` | `/subjects` | Private | List (search/sort) and create subjects |
| `POST` | `/subjects/<id>/edit` · `/delete` | Private | Edit or cascade-delete owned subject |
| `GET` | `/planner` | Private | Daily and weekly (Mon–Sun) timetable |
| `POST` | `/planner/sessions` · `/<id>/edit` · `/toggle` · `/delete` | Private | Manage study sessions & completion (overlap warning) |
| `GET` / `POST` | `/assignments` | Private | List (search, filter, sort) and create assignments |
| `POST` | `/assignments/<id>/edit` · `/status` · `/delete` | Private | Edit, update status, or delete owned assignment |
| `GET` / `POST` | `/exams` | Private | Upcoming/Past exam list with countdowns & create |
| `POST` | `/exams/<id>/edit` · `/delete` | Private | Edit or delete owned exam |
| `GET` / `POST` | `/tasks` | Private | Date-filtered daily to-do checklist & quick-add |
| `POST` | `/tasks/<id>/edit` · `/toggle` · `/delete` | Private | Edit, toggle, or delete owned daily task |
| `GET` | `/progress` | Private | KPI cards, Chart.js charts, accessible tables, subject bars |
| `GET` | `/progress/data` | Private | JSON endpoint feeding Chart.js (`?date=&subject_id=`) |
| `GET` | `/profile` | Private | Account details & change password page |
| `POST` | `/profile/details` · `/password` | Private | Update profile (password required for email change) / rotate password |

---

## Testing & Verification

Run the full automated suite:
```bash
pytest -v
```
- **55 automated tests** across `tests/test_phase1.py` through `tests/test_phase6_performance.py` cover the app factory, schema/constraints/cascades, auth & password hashing, CSRF, open-redirect defense, XSS escaping, strict CSP, friendly error pages, sensitive-data log redaction, full CRUD, cross-user isolation, `TC-05`/`TC-06` analytics calculations, `EXPLAIN QUERY PLAN` index checks, static asset caching, and 530-record latency budgets.
- For manual device and cross-browser testing (`360 px`, `768 px`, `1366 px`, keyboard navigation `TC-14`, restart persistence `TC-09`), follow [docs/manual_qa_checklist.md](docs/manual_qa_checklist.md).

---

## Deployment & Backups

See [docs/deployment_guide.md](docs/deployment_guide.md) for:
- Up-to-date hosting comparison (**PythonAnywhere** free persistent SQLite vs. **Railway Hobby** / **Render Paid + Disk** with Gunicorn; noting Render Free does **not** persist SQLite).
- Step-by-step setup and troubleshooting.
- Safe online backups using:
  ```bash
  python3 scripts/backup_db.py --dest backups --keep 14
  ```

> **Note:** External hosting deployment has **not** been executed from this local environment — follow `docs/deployment_guide.md` to deploy to your chosen host and run the final live-site check.

---

## Known Limitations (Version 1.0)

- **SQLite single writer**: Ideal for small/college usage; not intended for heavy concurrent write traffic.
- **Internet required**: No offline mode or service worker caching.
- **In-app reminders only**: Students must open the dashboard to see overdue/upcoming alerts (no email, SMS, or push notifications).
- **No self-service password reset**: Forgotten passwords require developer assistance in version 1.0.
- **Single server time zone**: All scheduled dates/times use the server’s local time zone.
- **No external calendar/LMS sync**: Subjects, sessions, assignments, and exams are entered manually.
- **CDN dependencies**: Bootstrap 5, Bootstrap Icons, Inter font, and Chart.js load from public CDNs (data tables on `/progress` remain readable even if Chart.js cannot load).

## Future Enhancements

- Email or web push deadline reminders.
- Self-service password reset via signed expiring email tokens.
- `.ics` calendar export and Google Calendar synchronization.
- Progressive Web App (PWA) support for offline viewing.
- Migration path to PostgreSQL for large multi-user deployments.
- Light/dark theme toggle and multi-language (i18n) support.

-- StudyFlow — Student Study Planner
-- Normalized SQLite Database Schema (Version 1.0)
--
-- Important SQLite note:
--   Foreign key enforcement is OFF by default per connection in SQLite.
--   Both `app/db.py` and `init_db.py` run `PRAGMA foreign_keys = ON;` on
--   every connection so ON DELETE CASCADE / SET NULL and references work.
--
-- Date / time convention (ISO 8601 TEXT, SRS 6.1):
--   - Timestamps (created_at, completed_at): UTC ISO 8601 'YYYY-MM-DDTHH:MM:SSZ'
--   - Local scheduled datetimes (start_at, end_at, due_at, exam_at): 'YYYY-MM-DDTHH:MM'
--   - Dates (task_date): 'YYYY-MM-DD'
--   Because these formats are zero-padded ISO 8601 strings, lexicographical
--   comparison (e.g. `end_at > start_at`) matches chronological order safely.

PRAGMA foreign_keys = ON;

-- ---------------------------------------------------------------------------
-- 1. users: Registered student accounts
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS users (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    full_name       TEXT    NOT NULL CHECK (length(trim(full_name)) BETWEEN 1 AND 50),
    email           TEXT    NOT NULL COLLATE NOCASE UNIQUE
                            CHECK (length(trim(email)) BETWEEN 3 AND 254 AND instr(email, '@') > 1),
    password_hash   TEXT    NOT NULL CHECK (length(password_hash) > 0),
    -- Optional short label shown under the student's name in the sidebar (e.g. "Final Year · CS").
    academic_label  TEXT    CHECK (academic_label IS NULL OR length(trim(academic_label)) <= 60),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now'))
);

-- ---------------------------------------------------------------------------
-- 2. subjects: Academic courses belonging to one student
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS subjects (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id             INTEGER NOT NULL,
    -- Case-insensitive uniqueness per student prevents "DBMS" and "dbms" duplicates.
    name                TEXT    NOT NULL COLLATE NOCASE
                                CHECK (length(trim(name)) BETWEEN 1 AND 60),
    code                TEXT    CHECK (code IS NULL OR length(trim(code)) <= 15),
    -- Six-digit hex color used for dots/bars in cards and charts.
    color               TEXT    NOT NULL DEFAULT '#4338CA'
                                CHECK (color GLOB '#[0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f][0-9A-Fa-f]'),
    -- Weekly study goal in hours from the StudyFlow frontend (0 to 40, step 0.5).
    weekly_target_hours REAL    NOT NULL DEFAULT 0
                                CHECK (weekly_target_hours >= 0 AND weekly_target_hours <= 40),
    created_at          TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    UNIQUE (user_id, name),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- 3. study_sessions: Planned and completed study blocks (Timetable / Planner)
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS study_sessions (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id     INTEGER NOT NULL,
    subject_id  INTEGER NOT NULL,
    topic       TEXT    CHECK (topic IS NULL OR length(topic) <= 120),
    start_at    TEXT    NOT NULL CHECK (length(start_at) >= 16),
    end_at      TEXT    NOT NULL CHECK (length(end_at) >= 16),
    status      TEXT    NOT NULL DEFAULT 'Planned'
                        CHECK (status IN ('Planned', 'Completed')),
    created_at  TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    CHECK (end_at > start_at),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects (id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- 4. assignments: Coursework items and deadlines
--    Note: "Overdue" is NOT stored; it is computed dynamically as:
--          due_at < current_local_datetime AND status != 'Completed'
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS assignments (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    subject_id    INTEGER NOT NULL,
    title         TEXT    NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
    description   TEXT    CHECK (description IS NULL OR length(description) <= 2000),
    due_at        TEXT    NOT NULL CHECK (length(due_at) >= 16),
    priority      TEXT    NOT NULL DEFAULT 'Medium'
                          CHECK (priority IN ('Low', 'Medium', 'High')),
    status        TEXT    NOT NULL DEFAULT 'Not started'
                          CHECK (status IN ('Not started', 'In progress', 'Completed')),
    completed_at  TEXT,
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects (id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- 5. exams: Examination schedule and optional syllabus notes
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS exams (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id         INTEGER NOT NULL,
    subject_id      INTEGER NOT NULL,
    title           TEXT    NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
    exam_at         TEXT    NOT NULL CHECK (length(exam_at) >= 16),
    venue           TEXT    CHECK (venue IS NULL OR length(venue) <= 100),
    syllabus_notes  TEXT    CHECK (syllabus_notes IS NULL OR length(syllabus_notes) <= 1000),
    created_at      TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects (id) ON DELETE CASCADE
);

-- ---------------------------------------------------------------------------
-- 6. tasks: Small daily to-do items (SRS Request FR-16, FR-17)
--    Deleting a subject sets subject_id to NULL so personal tasks are kept.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS tasks (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id       INTEGER NOT NULL,
    subject_id    INTEGER,
    title         TEXT    NOT NULL CHECK (length(trim(title)) BETWEEN 1 AND 120),
    task_date     TEXT    NOT NULL CHECK (length(task_date) = 10),
    is_completed  INTEGER NOT NULL DEFAULT 0 CHECK (is_completed IN (0, 1)),
    completed_at  TEXT,
    created_at    TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects (id) ON DELETE SET NULL
);

-- ---------------------------------------------------------------------------
-- 7. focus_sessions: Completed Focus Mode (Pomodoro) & break sessions
--    Deleting a subject sets subject_id to NULL so focus history is preserved.
-- ---------------------------------------------------------------------------
CREATE TABLE IF NOT EXISTS focus_sessions (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    user_id          INTEGER NOT NULL,
    subject_id       INTEGER,
    mode             TEXT    NOT NULL DEFAULT 'focus'
                             CHECK (mode IN ('focus', 'short_break', 'long_break')),
    duration_minutes INTEGER NOT NULL CHECK (duration_minutes BETWEEN 1 AND 180),
    completed_date   TEXT    NOT NULL CHECK (length(completed_date) = 10),
    started_at       TEXT,
    completed_at     TEXT    NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%SZ', 'now')),
    notes            TEXT    CHECK (notes IS NULL OR length(notes) <= 200),
    FOREIGN KEY (user_id) REFERENCES users (id) ON DELETE CASCADE,
    FOREIGN KEY (subject_id) REFERENCES subjects (id) ON DELETE SET NULL
);

-- ---------------------------------------------------------------------------
-- Indexes for frequent ownership, date-range, and foreign-key lookups (NFR-02)
-- ---------------------------------------------------------------------------

-- subjects
CREATE INDEX IF NOT EXISTS idx_subjects_user_id
    ON subjects (user_id);

-- study_sessions
CREATE INDEX IF NOT EXISTS idx_study_sessions_user_start
    ON study_sessions (user_id, start_at);
CREATE INDEX IF NOT EXISTS idx_study_sessions_user_status_start
    ON study_sessions (user_id, status, start_at);
CREATE INDEX IF NOT EXISTS idx_study_sessions_subject_id
    ON study_sessions (subject_id);

-- assignments
CREATE INDEX IF NOT EXISTS idx_assignments_user_due
    ON assignments (user_id, due_at);
CREATE INDEX IF NOT EXISTS idx_assignments_user_status_due
    ON assignments (user_id, status, due_at);
CREATE INDEX IF NOT EXISTS idx_assignments_subject_id
    ON assignments (subject_id);

-- exams
CREATE INDEX IF NOT EXISTS idx_exams_user_exam_at
    ON exams (user_id, exam_at);
CREATE INDEX IF NOT EXISTS idx_exams_subject_id
    ON exams (subject_id);

-- tasks
CREATE INDEX IF NOT EXISTS idx_tasks_user_date
    ON tasks (user_id, task_date);
CREATE INDEX IF NOT EXISTS idx_tasks_subject_id
    ON tasks (subject_id);

-- focus_sessions
CREATE INDEX IF NOT EXISTS idx_focus_sessions_user_date
    ON focus_sessions (user_id, completed_date);
CREATE INDEX IF NOT EXISTS idx_focus_sessions_user_mode_date
    ON focus_sessions (user_id, mode, completed_date);
CREATE INDEX IF NOT EXISTS idx_focus_sessions_subject_id
    ON focus_sessions (subject_id);

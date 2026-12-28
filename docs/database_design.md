# Database Design — StudyFlow (Student Study Planner)

This document describes the normalized SQLite schema implemented in [`app/schema.sql`](../app/schema.sql), reconciling the Software Requirements Specification (`Student_Study_Planner_SRS.pdf`) with the Stitch frontend design export (`StudyFlow`).

## 1. Entity-Relationship (ER) Diagram

```mermaid
erDiagram
    users ||--o{ subjects : "owns"
    users ||--o{ study_sessions : "owns"
    users ||--o{ assignments : "owns"
    users ||--o{ exams : "owns"
    users ||--o{ tasks : "owns"

    subjects ||--o{ study_sessions : "groups (CASCADE)"
    subjects ||--o{ assignments : "groups (CASCADE)"
    subjects ||--o{ exams : "groups (CASCADE)"
    subjects |o--o{ tasks : "optional tag (SET NULL)"

    users {
        INTEGER id PK
        TEXT full_name "NOT NULL, 1..50"
        TEXT email "UNIQUE NOCASE, NOT NULL"
        TEXT password_hash "NOT NULL"
        TEXT academic_label "nullable, max 60"
        TEXT created_at "UTC ISO 8601"
    }

    subjects {
        INTEGER id PK
        INTEGER user_id FK "ON DELETE CASCADE"
        TEXT name "UNIQUE with user_id, NOCASE"
        TEXT code "nullable, max 15"
        TEXT color "HEX #RRGGBB"
        REAL weekly_target_hours "0..40"
        TEXT created_at "UTC ISO 8601"
    }

    study_sessions {
        INTEGER id PK
        INTEGER user_id FK "ON DELETE CASCADE"
        INTEGER subject_id FK "ON DELETE CASCADE"
        TEXT topic "nullable, max 120"
        TEXT start_at "ISO YYYY-MM-DDTHH:MM"
        TEXT end_at "ISO, CHECK end_at > start_at"
        TEXT status "Planned | Completed"
        TEXT created_at "UTC ISO 8601"
    }

    assignments {
        INTEGER id PK
        INTEGER user_id FK "ON DELETE CASCADE"
        INTEGER subject_id FK "ON DELETE CASCADE"
        TEXT title "NOT NULL, 1..120"
        TEXT description "nullable, max 2000"
        TEXT due_at "ISO YYYY-MM-DDTHH:MM"
        TEXT priority "Low | Medium | High"
        TEXT status "Not started | In progress | Completed"
        TEXT completed_at "UTC ISO 8601, nullable"
        TEXT created_at "UTC ISO 8601"
    }

    exams {
        INTEGER id PK
        INTEGER user_id FK "ON DELETE CASCADE"
        INTEGER subject_id FK "ON DELETE CASCADE"
        TEXT title "NOT NULL, 1..120"
        TEXT exam_at "ISO YYYY-MM-DDTHH:MM"
        TEXT venue "nullable, max 100"
        TEXT syllabus_notes "nullable, max 1000"
        TEXT created_at "UTC ISO 8601"
    }

    tasks {
        INTEGER id PK
        INTEGER user_id FK "ON DELETE CASCADE"
        INTEGER subject_id FK "nullable, ON DELETE SET NULL"
        TEXT title "NOT NULL, 1..120"
        TEXT task_date "ISO YYYY-MM-DD"
        INTEGER is_completed "0 | 1"
        TEXT completed_at "UTC ISO 8601, nullable"
        TEXT created_at "UTC ISO 8601"
    }
```

## 2. Cascade Rules Summary

| Parent Table | Child Table | Cardinality | On Delete Rule | Why |
|---|---|---|---|---|
| `users` | `subjects` | 1 : N | `CASCADE` | Removing an account deletes all its subjects. |
| `users` | `study_sessions` | 1 : N | `CASCADE` | Removing an account deletes all its study sessions. |
| `users` | `assignments` | 1 : N | `CASCADE` | Removing an account deletes all its assignments. |
| `users` | `exams` | 1 : N | `CASCADE` | Removing an account deletes all its exams. |
| `users` | `tasks` | 1 : N | `CASCADE` | Removing an account deletes all its daily tasks. |
| `subjects` | `study_sessions` | 1 : N | `CASCADE` | Sessions require a subject (`FR-07`). |
| `subjects` | `assignments` | 1 : N | `CASCADE` | Assignments require a subject (`FR-07`). |
| `subjects` | `exams` | 1 : N | `CASCADE` | Exams require a subject (`FR-07`). |
| `subjects` | `tasks` | 0..1 : N | `SET NULL` | Personal to-dos remain intact without a subject (`FR-07`). |

> **Security invariant (SRS 6.3):** A foreign key alone does not guarantee that `subject_id` belongs to the same `user_id`. Every write and read query in Phases 2–4 MUST filter by `user_id = current_user_id` AND verify ownership of any referenced `subject_id`.

## 3. Indexes

| Table | Index | Columns | Query Purpose |
|---|---|---|---|
| `subjects` | `idx_subjects_user_id` | `(user_id)` | List student's subjects |
| `study_sessions` | `idx_study_sessions_user_start` | `(user_id, start_at)` | Daily/weekly timetable views |
| `study_sessions` | `idx_study_sessions_user_status_start` | `(user_id, status, start_at)` | Completed study-hours aggregations |
| `study_sessions` | `idx_study_sessions_subject_id` | `(subject_id)` | Fast `ON DELETE CASCADE` & subject counts |
| `assignments` | `idx_assignments_user_due` | `(user_id, due_at)` | Upcoming deadlines & default sorting |
| `assignments` | `idx_assignments_user_status_due` | `(user_id, status, due_at)` | Overdue alerts & completion stats |
| `assignments` | `idx_assignments_subject_id` | `(subject_id)` | Fast `ON DELETE CASCADE` & subject counts |
| `exams` | `idx_exams_user_exam_at` | `(user_id, exam_at)` | Upcoming/past exam schedule & countdown |
| `exams` | `idx_exams_subject_id` | `(subject_id)` | Fast `ON DELETE CASCADE` & subject counts |
| `tasks` | `idx_tasks_user_date` | `(user_id, task_date)` | Daily task checklist |
| `tasks` | `idx_tasks_subject_id` | `(subject_id)` | Fast `ON DELETE SET NULL` |

## 4. Documented Assumptions & Reconciliations (SRS vs. Stitch Frontend)

1. **Branding**: Named **StudyFlow — Student Planner** to match the Stitch design system.
2. **Weekly target hours on `subjects`**: Added `weekly_target_hours REAL` (`0..40`) because both `subjects_desktop` and `progress_desktop` display per-subject weekly hour targets.
3. **Assignment status values**: Standardized to `'Not started'`, `'In progress'`, `'Completed'` to match the Stitch UI dropdowns and badges (`Overdue` is always computed dynamically, never stored).
4. **Exam syllabus notes**: Added optional `syllabus_notes TEXT` (`max 1000`) because `exams_mobile` includes the textarea and `exams_desktop` renders syllabus notes.
5. **Daily tasks table (`tasks`)**: Included from SRS (`FR-16`, `FR-17`, "SRS request") with `ON DELETE SET NULL` on `subject_id`.
6. **Optional `academic_label` on `users`**: Added nullable `academic_label TEXT` (`max 60`) to support the subtitle under the student's name in the sidebar/More menu (e.g. `Final Year · CS`). Left blank until the user enters it — never faked.
7. **Date/time storage**: ISO 8601 text (`YYYY-MM-DDTHH:MM` for local schedule items; `YYYY-MM-DDTHH:MM:SSZ` for UTC audit timestamps; `YYYY-MM-DD` for task dates). Zero-padded ISO strings sort chronologically and support `CHECK (end_at > start_at)`.
8. **Single time zone & Monday–Sunday week**: Matches SRS assumptions `[A]` (Section 2.6).

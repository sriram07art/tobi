"""Real-data analytics and reminder calculations for Dashboard & Progress.

All figures are computed directly from SQLite records owned by `user_id`.
No fake or hardcoded demo values are ever returned.
"""

from datetime import date, datetime, timedelta

from app.validators import (
    format_date_part,
    format_human_datetime,
    format_time_part,
    local_now,
    parse_local_datetime,
)


def monday_of(target: date) -> date:
    """Return the Monday starting the ISO week containing `target` (SRS 2.6 [A])."""
    return target - timedelta(days=target.weekday())


def session_duration_hours(start_at: str, end_at: str) -> float:
    """Return exact duration in hours between two ISO `YYYY-MM-DDTHH:MM` strings."""
    start_dt = parse_local_datetime(start_at)
    end_dt = parse_local_datetime(end_at)
    if not start_dt or not end_dt or end_dt <= start_dt:
        return 0.0
    seconds = (end_dt - start_dt).total_seconds()
    return seconds / 3600.0


def _deadline_label(due_at: str, today: date) -> str:
    dt = parse_local_datetime(due_at)
    if not dt:
        return ""
    days = (dt.date() - today).days
    if days < 0:
        return "Overdue"
    if days == 0:
        return "Due today"
    if days == 1:
        return "Due tomorrow"
    return f"Due in {days} days"


def _exam_countdown_label(exam_at: str, today: date) -> tuple[int | None, str]:
    dt = parse_local_datetime(exam_at)
    if not dt:
        return None, ""
    days = (dt.date() - today).days
    if days < 0:
        return days, "Past"
    if days == 0:
        return days, "Today"
    if days == 1:
        return days, "1 day left"
    return days, f"{days} days left"


def _completion_rate(completed: int, total: int) -> int:
    """Compute integer percentage safely without dividing by zero."""
    if total <= 0:
        return 0
    return round((completed / total) * 100)


def get_dashboard_data(db, user_id: int, now: datetime | None = None) -> dict:
    """Aggregate all live dashboard sections for a single student."""
    now = now or local_now()
    today = now.date()
    today_iso = today.isoformat()
    now_iso = now.strftime("%Y-%m-%dT%H:%M")

    week_start = monday_of(today)
    week_end = week_start + timedelta(days=6)
    week_start_dt = f"{week_start.isoformat()}T00:00"
    week_end_dt = f"{week_end.isoformat()}T23:59"

    # 1. Today's study sessions
    today_session_rows = db.execute(
        """
        SELECT ss.id, ss.topic, ss.start_at, ss.end_at, ss.status,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM study_sessions ss
        JOIN subjects s ON s.id = ss.subject_id
        WHERE ss.user_id = ? AND ss.start_at >= ? AND ss.start_at <= ?
        ORDER BY ss.start_at ASC;
        """,
        (user_id, f"{today_iso}T00:00", f"{today_iso}T23:59"),
    ).fetchall()

    today_sessions = []
    for r in today_session_rows:
        item = dict(r)
        item["start_time"] = format_time_part(r["start_at"])
        item["end_time"] = format_time_part(r["end_at"])
        today_sessions.append(item)

    sessions_done_today = sum(1 for s in today_sessions if s["status"] == "Completed")

    # 2. Today's daily tasks
    today_tasks = db.execute(
        """
        SELECT t.id, t.title, t.task_date, t.is_completed,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM tasks t
        LEFT JOIN subjects s ON s.id = t.subject_id
        WHERE t.user_id = ? AND t.task_date = ?
        ORDER BY t.is_completed ASC, t.created_at ASC;
        """,
        (user_id, today_iso),
    ).fetchall()
    tasks_done_today = sum(1 for t in today_tasks if t["is_completed"])

    # 3. Overdue assignments & past incomplete daily tasks
    overdue_rows = db.execute(
        """
        SELECT a.id, a.title, a.due_at, a.priority,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM assignments a
        JOIN subjects s ON s.id = a.subject_id
        WHERE a.user_id = ? AND a.status != 'Completed' AND a.due_at < ?
        ORDER BY a.due_at ASC;
        """,
        (user_id, now_iso),
    ).fetchall()
    overdue_assignments = [
        {**dict(r), "due_display": format_human_datetime(r["due_at"])}
        for r in overdue_rows
    ]

    overdue_task_rows = db.execute(
        """
        SELECT id, title, task_date
        FROM tasks
        WHERE user_id = ? AND is_completed = 0 AND task_date < ?
        ORDER BY task_date ASC;
        """,
        (user_id, today_iso),
    ).fetchall()

    # 4. Upcoming assignment deadlines (next 5 incomplete)
    upcoming_rows = db.execute(
        """
        SELECT a.id, a.title, a.due_at, a.priority, a.status,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM assignments a
        JOIN subjects s ON s.id = a.subject_id
        WHERE a.user_id = ? AND a.status != 'Completed' AND a.due_at >= ?
        ORDER BY a.due_at ASC
        LIMIT 5;
        """,
        (user_id, now_iso),
    ).fetchall()
    upcoming_deadlines = []
    for r in upcoming_rows:
        due_dt = parse_local_datetime(r["due_at"])
        upcoming_deadlines.append(
            {
                **dict(r),
                "due_display": format_human_datetime(r["due_at"]),
                "due_label": _deadline_label(r["due_at"], today),
                "days_until": (due_dt.date() - today).days if due_dt else None,
            }
        )

    # 5. Next upcoming exam & exams within 7 days (for reminders)
    upcoming_exam_rows = db.execute(
        """
        SELECT e.id, e.title, e.exam_at, e.venue,
               s.name AS subject_name, s.code AS subject_code, s.color AS subject_color
        FROM exams e
        JOIN subjects s ON s.id = e.subject_id
        WHERE e.user_id = ? AND e.exam_at >= ?
        ORDER BY e.exam_at ASC;
        """,
        (user_id, now_iso),
    ).fetchall()

    next_exam = None
    if upcoming_exam_rows:
        r = upcoming_exam_rows[0]
        days_left, countdown = _exam_countdown_label(r["exam_at"], today)
        next_exam = {
            **dict(r),
            "days_left": days_left,
            "countdown": countdown,
            "exam_display": format_human_datetime(r["exam_at"]),
        }

    # 6. Computed in-app reminders (FR-19: overdue, assignments due <= 3 days, exams <= 7 days)
    reminders: list[dict] = []
    for a in overdue_assignments[:5]:
        reminders.append(
            {
                "kind": "danger",
                "icon": "bi-exclamation-circle",
                "title": a["title"],
                "detail": f"Overdue · {a['subject_code'] or a['subject_name']} · Due {a['due_display']}",
                "endpoint": "assignments.index",
                "params": {"status": "overdue"},
            }
        )
    for t in overdue_task_rows[:3]:
        reminders.append(
            {
                "kind": "danger",
                "icon": "bi-list-check",
                "title": t["title"],
                "detail": f"Overdue task from {t['task_date']}",
                "endpoint": "tasks.index",
                "params": {"date": t["task_date"]},
            }
        )
    for a in upcoming_deadlines:
        if a["days_until"] is not None and 0 <= a["days_until"] <= 3:
            reminders.append(
                {
                    "kind": "warning",
                    "icon": "bi-clock",
                    "title": a["title"],
                    "detail": f"{a['due_label']} · {a['subject_code'] or a['subject_name']}",
                    "endpoint": "assignments.index",
                    "params": {},
                }
            )
    for r in upcoming_exam_rows:
        days_left, countdown = _exam_countdown_label(r["exam_at"], today)
        if days_left is not None and 0 <= days_left <= 7:
            reminders.append(
                {
                    "kind": "primary",
                    "icon": "bi-file-earmark-text",
                    "title": r["title"],
                    "detail": f"Exam in {countdown.replace(' left', '')} · {r['subject_code'] or r['subject_name']}"
                    if countdown != "Today"
                    else f"Exam today · {r['subject_code'] or r['subject_name']}",
                    "endpoint": "exams.index",
                    "params": {"scope": "upcoming"},
                }
            )

    # 7. Weekly progress summary (current Mon–Sun week)
    week_sessions = db.execute(
        """
        SELECT subject_id, start_at, end_at, status
        FROM study_sessions
        WHERE user_id = ? AND start_at >= ? AND start_at <= ?;
        """,
        (user_id, week_start_dt, week_end_dt),
    ).fetchall()
    logged_by_subject: dict[int, float] = {}
    weekly_hours_raw = 0.0
    sessions_completed = 0
    for r in week_sessions:
        if r["status"] == "Completed":
            sessions_completed += 1
            hrs = session_duration_hours(r["start_at"], r["end_at"])
            weekly_hours_raw += hrs
            logged_by_subject[r["subject_id"]] = logged_by_subject.get(r["subject_id"], 0.0) + hrs
    weekly_study_hours = round(float(weekly_hours_raw), 1)
    sessions_total = len(week_sessions)

    week_assignments = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS done
        FROM assignments
        WHERE user_id = ? AND due_at >= ? AND due_at <= ?;
        """,
        (user_id, week_start_dt, week_end_dt),
    ).fetchone()
    asgn_total = week_assignments["total"] or 0
    asgn_done = week_assignments["done"] or 0

    week_tasks = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN is_completed = 1 THEN 1 ELSE 0 END) AS done
        FROM tasks
        WHERE user_id = ? AND task_date >= ? AND task_date <= ?;
        """,
        (user_id, week_start.isoformat(), week_end.isoformat()),
    ).fetchone()
    task_total = week_tasks["total"] or 0
    task_done = week_tasks["done"] or 0

    total_weekly_items = sessions_total + asgn_total + task_total
    completed_weekly_items = sessions_completed + asgn_done + task_done
    completion_rate = _completion_rate(completed_weekly_items, total_weekly_items)

    # Fetch subjects once to compute total count, weekly target sum, and chart breakdown.
    subject_rows = db.execute(
        "SELECT id, name, code, color, weekly_target_hours FROM subjects "
        "WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()
    total_subjects = len(subject_rows)
    weekly_target_hours = round(
        float(sum(float(s["weekly_target_hours"] or 0.0) for s in subject_rows)), 1
    )
    subject_breakdown = []
    for s in subject_rows:
        logged = round(logged_by_subject.get(s["id"], 0.0), 1)
        target = round(float(s["weekly_target_hours"] or 0.0), 1)
        pct = round((logged / target) * 100) if target > 0 else 0
        subject_breakdown.append(
            {
                "id": s["id"],
                "name": s["name"],
                "code": s["code"],
                "color": s["color"],
                "logged_hours": logged,
                "target_hours": target,
                "pct": pct,
                "bar_pct": min(pct, 100),
            }
        )

    # 8. Overall KPI totals for the dashboard stat cards (all real SQL counts)
    asgn_totals = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS done
        FROM assignments
        WHERE user_id = ?;
        """,
        (user_id,),
    ).fetchone()
    task_totals = db.execute(
        """
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN is_completed = 1 THEN 1 ELSE 0 END) AS done
        FROM tasks
        WHERE user_id = ?;
        """,
        (user_id,),
    ).fetchone()
    total_assignments = asgn_totals["total"] or 0
    done_assignments = asgn_totals["done"] or 0
    total_tasks_all = task_totals["total"] or 0
    done_tasks_all = task_totals["done"] or 0
    pending_tasks = (total_assignments - done_assignments) + (total_tasks_all - done_tasks_all)
    completed_tasks = done_assignments + done_tasks_all

    has_any_subjects = total_subjects > 0

    return {
        "today_label": today.strftime("%A, %d %B %Y"),
        "week_number": today.isocalendar()[1],
        "week_range_label": f"{week_start.strftime('%a %d %b')} – {week_end.strftime('%a %d %b')}",
        "today_sessions": today_sessions,
        "sessions_done_today": sessions_done_today,
        "today_tasks": today_tasks,
        "tasks_done_today": tasks_done_today,
        "overdue_assignments": overdue_assignments,
        "overdue_count": len(overdue_assignments) + len(overdue_task_rows),
        "upcoming_deadlines": upcoming_deadlines,
        "next_exam": next_exam,
        "reminders": reminders,
        "weekly": {
            "study_hours": weekly_study_hours,
            "target_hours": weekly_target_hours,
            "completed_items": completed_weekly_items,
            "total_items": total_weekly_items,
            "completion_rate": completion_rate,
        },
        "totals": {
            "total_subjects": total_subjects,
            "total_assignments": total_assignments,
            "pending_tasks": pending_tasks,
            "completed_tasks": completed_tasks,
        },
        "subject_breakdown": subject_breakdown,
        "has_any_subjects": has_any_subjects,
    }


def get_progress_data(
    db,
    user_id: int,
    selected_date: date | None = None,
    subject_id: int | None = None,
    now: datetime | None = None,
) -> dict:
    """Compute weekly study hours, 4-week trend, completion rate, and subject breakdown."""
    now = now or local_now()
    anchor = selected_date or now.date()
    week_start = monday_of(anchor)
    week_end = week_start + timedelta(days=6)
    week_start_dt = f"{week_start.isoformat()}T00:00"
    week_end_dt = f"{week_end.isoformat()}T23:59"

    # Fetch 4-week window (3 previous weeks + selected week).
    trend_start = week_start - timedelta(days=21)
    trend_start_dt = f"{trend_start.isoformat()}T00:00"

    session_params: list = [user_id, trend_start_dt, week_end_dt]
    subject_clause = ""
    if subject_id is not None:
        subject_clause = " AND subject_id = ?"
        session_params.append(subject_id)

    window_sessions = db.execute(
        f"""
        SELECT subject_id, start_at, end_at, status
        FROM study_sessions
        WHERE user_id = ? AND start_at >= ? AND start_at <= ? {subject_clause}
        ORDER BY start_at ASC;
        """,
        session_params,
    ).fetchall()

    # Daily study hours (Mon–Sun of selected week)
    daily_totals = {
        (week_start + timedelta(days=i)).isoformat(): 0.0 for i in range(7)
    }
    # 4-week trend buckets
    trend_buckets = []
    for i in range(4):
        w_s = trend_start + timedelta(days=i * 7)
        w_e = w_s + timedelta(days=6)
        trend_buckets.append(
            {
                "label": f"W{w_s.isocalendar()[1]}",
                "range_label": f"{w_s.strftime('%d %b')} – {w_e.strftime('%d %b')}",
                "start": w_s.isoformat(),
                "end": w_e.isoformat(),
                "hours": 0.0,
            }
        )

    logged_by_subject: dict[int, float] = {}
    selected_week_sessions_total = 0
    selected_week_sessions_done = 0

    for row in window_sessions:
        day_iso = format_date_part(row["start_at"])
        if not day_iso:
            continue
        hours = session_duration_hours(row["start_at"], row["end_at"])

        if week_start.isoformat() <= day_iso <= week_end.isoformat():
            selected_week_sessions_total += 1
            if row["status"] == "Completed":
                selected_week_sessions_done += 1

        if row["status"] != "Completed":
            continue

        # Add to 4-week trend bucket
        for bucket in trend_buckets:
            if bucket["start"] <= day_iso <= bucket["end"]:
                bucket["hours"] += hours
                break

        # Add to daily breakdown and per-subject totals for selected week
        if day_iso in daily_totals:
            daily_totals[day_iso] += hours
            logged_by_subject[row["subject_id"]] = (
                logged_by_subject.get(row["subject_id"], 0.0) + hours
            )

    daily_hours = []
    for i in range(7):
        d = week_start + timedelta(days=i)
        daily_hours.append(
            {
                "day": d.strftime("%a"),
                "date": d.isoformat(),
                "hours": round(daily_totals[d.isoformat()], 1),
            }
        )

    for bucket in trend_buckets:
        bucket["hours"] = round(bucket["hours"], 1)

    total_study_hours = round(sum(d["hours"] for d in daily_hours), 1)

    # Completion items for selected week (assignments due + daily tasks dated + sessions)
    asgn_params: list = [user_id, week_start_dt, week_end_dt]
    task_params: list = [user_id, week_start.isoformat(), week_end.isoformat()]
    if subject_id is not None:
        asgn_params.append(subject_id)
        task_params.append(subject_id)

    asgn_row = db.execute(
        f"""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN status = 'Completed' THEN 1 ELSE 0 END) AS done
        FROM assignments
        WHERE user_id = ? AND due_at >= ? AND due_at <= ? {subject_clause};
        """,
        asgn_params,
    ).fetchone()

    task_row = db.execute(
        f"""
        SELECT COUNT(*) AS total,
               SUM(CASE WHEN is_completed = 1 THEN 1 ELSE 0 END) AS done
        FROM tasks
        WHERE user_id = ? AND task_date >= ? AND task_date <= ? {subject_clause};
        """,
        task_params,
    ).fetchone()

    total_items = (
        selected_week_sessions_total
        + (asgn_row["total"] or 0)
        + (task_row["total"] or 0)
    )
    completed_items = (
        selected_week_sessions_done
        + (asgn_row["done"] or 0)
        + (task_row["done"] or 0)
    )
    completion_rate = _completion_rate(completed_items, total_items)

    # Subject breakdown (logged vs weekly target)
    subject_rows = db.execute(
        "SELECT id, name, code, color, weekly_target_hours FROM subjects "
        "WHERE user_id = ? ORDER BY name COLLATE NOCASE ASC;",
        (user_id,),
    ).fetchall()

    subject_breakdown = []
    for s in subject_rows:
        if subject_id is not None and s["id"] != subject_id:
            continue
        logged = round(logged_by_subject.get(s["id"], 0.0), 1)
        target = round(float(s["weekly_target_hours"] or 0.0), 1)
        pct = round((logged / target) * 100) if target > 0 else 0
        subject_breakdown.append(
            {
                "id": s["id"],
                "name": s["name"],
                "code": s["code"],
                "color": s["color"],
                "logged_hours": logged,
                "target_hours": target,
                "pct": pct,
                "bar_pct": min(pct, 100),
            }
        )

    return {
        "week_label": (
            f"Week {week_start.isocalendar()[1]} · "
            f"{week_start.strftime('%d %b')} – {week_end.strftime('%d %b')}"
        ),
        "selected_date": week_start.isoformat(),
        "prev_week": (week_start - timedelta(days=7)).isoformat(),
        "next_week": (week_start + timedelta(days=7)).isoformat(),
        "study_hours": total_study_hours,
        "completed_items": completed_items,
        "total_items": total_items,
        "completion_rate": completion_rate,
        "daily_hours": daily_hours,
        "weekly_trend": trend_buckets,
        "subject_breakdown": subject_breakdown,
        "subjects": [dict(s) for s in subject_rows],
        "selected_subject_id": subject_id,
    }

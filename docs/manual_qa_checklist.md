# Manual QA Checklist — StudyFlow (Mobile, Tablet & Desktop)

Test every page at **360 px** (mobile), **768 px** (tablet), and **1366 px** (desktop) in current Chrome, Firefox, Edge, and Safari (`SRS TC-13`–`TC-16`).

## 1. Public & Authentication Pages

| Page / Check | Mobile (360px) | Tablet (768px) | Desktop (1366px) | Expected Result |
|---|---|---|---|---|
| Landing (`/`) | [ ] | [ ] | [ ] | Brand, hero copy, and `Log in` / `Create account` buttons fit with no horizontal scroll. |
| Register (`/register`) | [ ] | [ ] | [ ] | Empty/invalid fields show inline red errors; weak password rejected; duplicate email rejected (`TC-01`); password eye toggle works. |
| Login (`/login`) | [ ] | [ ] | [ ] | Wrong password shows generic `"Invalid email or password."` (`TC-02`); valid login redirects to `/dashboard`. |
| Logout (`POST /logout`) | [ ] | [ ] | [ ] | Clears session; clicking browser Back does not show cached private data; opening `/dashboard` redirects to `/login`. |

## 2. Core Modules & Dashboard

| Page / Check | Mobile (360px) | Tablet (768px) | Desktop (1366px) | Expected Result |
|---|---|---|---|---|
| Dashboard (`/dashboard`) | [ ] | [ ] | [ ] | Empty state guides new student; `+ Add` menu links work; today's session checkbox toggles live; overdue, deadlines, next exam, reminders, and weekly progress bar match stored records (`TC-05`, `TC-06`). |
| Subjects (`/subjects`) | [ ] | [ ] | [ ] | Add/edit modal works; duplicate name blocked (`TC-08`); search & sort work; delete modal states exact cascade counts and preserves tasks (`TC-07`). |
| Study Planner (`/planner`) | [ ] | [ ] | [ ] | Day/Week switcher and Prev/Today/Next work; end before start rejected (`TC-04`); overlap flashes warning but saves; weekly columns scroll inside container (no page-level overflow). |
| Assignments (`/assignments`) | [ ] | [ ] | [ ] | Desktop renders table; mobile renders stacked cards; overdue shows icon + text + red badge; search (`' OR 1=1 --`, `TC-12`), filters, sort, Clear, edit, complete toggle, and delete work. |
| Exams (`/exams`) | [ ] | [ ] | [ ] | Upcoming/Past tabs switch cleanly; countdown shows `Today` / `N days left` / `Past`; syllabus notes card renders for upcoming exam with notes. |
| Daily Tasks (`/tasks`) | [ ] | [ ] | [ ] | Date navigation, quick-add with/without subject, edit modal, completion checkbox, and `X / Y done` counter update accurately. |
| Progress (`/progress`) | [ ] | [ ] | [ ] | Both Chart.js bars load from `/progress/data` (zero CSP console errors); exact data tables appear below charts; week navigation & subject filter update KPIs and bars. |
| Profile (`/profile`) | [ ] | [ ] | [ ] | Name/label update succeeds; changing email without current password fails cleanly; changing password works and allows re-login. |

## 3. Navigation, Errors, Accessibility & Persistence

- [ ] **Mobile bottom nav (`360px–991px`)**: `Home`, `Planner`, `Tasks`, `Exams`, `More` highlight active tab; `More` sheet opens `Subjects`, `Daily Tasks`, `Progress`, `Profile & Settings`, and `Log out`.
- [ ] **Desktop sidebar (`>= 992px`)**: Persistent sidebar shows all 7 private links with active highlight and real user name/label in footer.
- [ ] **Keyboard-only navigation (`TC-14`)**: Every link, button, checkbox, modal, and filter is reachable via `Tab`/`Enter`/`Space` with visible indigo focus ring.
- [ ] **Custom error pages**: Visiting `/nonexistent-page` renders the StudyFlow `404` page; submitting a form with a modified/missing CSRF token renders `"Form session expired"`.
- [ ] **Browser console**: Zero JS errors or Content-Security-Policy violations on every page (especially `/progress` charts and delete confirmation dialogs).
- [ ] **Usability (`TC-13`)**: A first-time student can register, add a subject, and add an assignment within 3 minutes.
- [ ] **Persistence (`TC-09`)**: Stop and restart the server; log back in and verify all created records remain intact.

# CHERITH SCHOOLS

Offline school result management for Nigerian schools: one Windows server on the
school LAN, one database, and a mobile teacher portal that works on cheap
Android phones without internet.

Built by Storytellers Nigeria. Version 1.2.2.

## What is inside

- **Desktop administrator dashboard** (Django) for students, staff, sessions,
  classes, assessment components, score review and publication, remarks, report
  cards, analytics, backups and activity audit.
- **Bulk entry grids** for adding a whole class (10, 20 or 30 students) and many
  teachers on one screen, with row-by-row validation, a downloadable blank
  Excel template and clear per-row problems. Valid rows are saved and listed on
  the done page; rejected rows are named there so only they need re-entering.
- **Logo gallery**: upload several school logos, rotate any logo, switch the
  active one, or remove it. The sign-in page, administrator navigation and
  report cards follow the active logo.
- **Mobile teacher portal** at `/m/` as a Progressive Web App: keyboard-friendly
  score entry, server-confirmed "Saved", IndexedDB retry queue, idempotent saves
  and version-conflict protection.
- **Autosave everywhere a teacher types**: scores, attendance, the form
  teacher's remark and the principal's remark save about a second after typing,
  and an offline queue retries them until the server confirms each one.
- **Offline work that survives a dead server**: pages a teacher has opened stay
  on her phone (capped cache), so she can reopen her sheet, class folder or a
  student's result sheet while the Wi-Fi or the school server is down, keep
  typing, and let the queue sync when the server returns.
- **Teacher self-registration**: a teacher opens the portal, picks the class and
  subject they teach, and immediately receives a record sheet (on screen and as
  a printable PDF) with the registered students in roll order.
- **Teacher sign-up and one-screen setup**: with a school sign-up code the
  teacher creates her own account, ticks every class and subject she teaches on
  one screen, and receives one record sheet per subject at once.
- **Form teacher class folders**: a form teacher claims a class with the class
  code (or is assigned by the administrator), sees every subject's results and
  writes the attendance, form teacher's remark and principal's remark. Subject
  scores flow into each student's result sheet automatically.
- **Teaching aids inside the app**: a first-run guided tour, a setup checklist
  on the dashboard, a staff help centre at `/help/` and a teacher help page on
  the phone portal.
- **Calculation engine** that treats a missing score as missing, supports
  absent/excused/zero states, configurable weighted assessment components and
  non-overlapping grade bands.
- **Approval workflow**: Draft → Submitted → Under review → Approved → Published
  → Locked, with reasons, returns and permanent audit history.
- **ReportLab PDF report cards** with dynamic assessment columns, logo, photo,
  attendance, remarks, optional position, individual or class ZIP download,
  published-only access.
- **Backups** as verified ZIP files (PostgreSQL custom dump + media + SHA-256
  manifest), daily task, manual runs, restore with a pre-restore safety copy.
- **LAN server** built on Waitress behind a local TLS proxy, with a locally
  generated CA, certificates containing the school hostname and LAN IPs, QR
  connection page and honest phone-trust instructions.
- **Windows control panel** (Tkinter) for status, address, QR, start/stop/
  restart, backup, restore, data folder, logs and auto-start.

## What is new in 1.2.2

- Product renamed to **CHERITH SCHOOLS** in full capitals everywhere users
  see it, with the school crest as the app logo (favicon, phone/PWA icons,
  Windows icon, sign-in, sidebar and setup). Internal names (data folder,
  PostgreSQL service, hostname, installer AppId) are unchanged so upgrades
  keep existing school data; a migration updates the stored school name.
- Teacher phone flow simplified to the school's daily routine: **Score
  Sheet → What class?** (only the teacher's own classes) → her subjects →
  student names with one assessment at a time (First CA, Second CA,
  Classwork, Project, Examination). Typing a score autosaves to the host
  and straight into the student's result; no Submit step for teachers.
- Form teachers can print report cards from their phone class folder
  (whole class ZIP or one student) whenever the class is ready, with
  incomplete results named first.
- The school's website profile is built in: first-run setup shows the
  school name, contacts, motto, principal and crest as already set up,
  and creates Nursery 1–SS 3 classes, the website grading bands and
  starter assessments automatically. The school only completes session
  and term dates and creates the administrator account.

## What is new in 1.2.1

- The form teacher's attendance and remarks screen now autosaves to the phone
  first and to the server moments later, with a visible save state and a
  "Save now" button. It uses the same write-ahead queue as score entry, so it
  keeps working with the Wi-Fi off or the server stopped.
- The phone keeps a capped copy of teacher pages that teacher has opened, so a
  dead server no longer locks her out of her own sheet. "Clear offline page
  copies" on the Pending page removes them on a shared phone.
- Last-second typing is flushed when the app is backgrounded or the tab closes,
  and the browser is asked to keep the stored drafts instead of evicting them.
- The remarks endpoint refuses JSON requests with 401 instead of redirecting to
  the login page, so a signed-out autosave is retried after signing in rather
  than being treated as saved.

## What is new in 1.2.0

- Teacher sign-up with a school code created in Settings. The code and every
  class code are stored only as salted hashes and are shown once.
- One-screen subject setup: a teacher ticks every class and subject she teaches
  and receives a record sheet for each immediately; subjects held by another
  teacher are refused.
- Form teacher role with a per-class folder. Subject scores arrive in each
  student's result sheet automatically; the form teacher writes attendance,
  the form teacher's remark and the principal's remark. Examinations officers
  can read folders but cannot write remarks.
- Administrators assign form teachers and create or clear class codes on the
  Classes page; the connection page shows whether sign-up is on.
- Shared remark and attendance validation in the results service, with every
  remark change recorded in the activity log.
- Upgrade-safe: the data folder (`C:\ProgramData\SchoolResult`), the PostgreSQL
  service (`SchoolResultPostgreSQL`), the scheduled tasks, the firewall rule,
  the hostname and the installer AppId keep their names, so 1.2.0 installs over
  an older release in place and keeps all school data.

## What was new in 1.1.0

- Product renamed from SchoolResult to **CHERITH SCHOOLS** across the
  interface, PDFs, installer, control panel and documentation.
- Bulk student and teacher entry with validation and Excel templates.
- Logo gallery with rotation and switching.
- Teacher self-registration that hands over a record sheet immediately.
- Guided tour, dashboard setup checklist, staff help centre, phone help page.
- Upgrade-safe rename: the data folder (`C:\ProgramData\SchoolResult`), the
  PostgreSQL service (`SchoolResultPostgreSQL`), the scheduled tasks and the
  firewall rule keep their 1.0 names, and the installer keeps the same AppId,
  so running 1.1.0 over 1.0.0 replaces it in place and keeps all school data.

## Where it lives

| Purpose | Path |
| --- | --- |
| Source | `C:\Users\EZEKIEL DAWAH\Documents\Qoder\2026-11-17\da3c9515\SchoolResult` |
| Installed program | `C:\Program Files\CHERITH SCHOOLS` (new installs; an upgrade keeps the existing folder) |
| Data, database, backups, logs, certificates | `C:\ProgramData\SchoolResult` |
| Teacher portal | `https://schoolresult.local/m/` (IP fallback shown in the control panel) |
| Control panel | Start Menu → CHERITH SCHOOLS Control Panel |

The data folder and hostname keep the original names on purpose: an upgrade
reuses the existing database, certificates and phones that are already set up.

## Layout

```
backend/        Django project and apps (accounts, school, academics, students,
                teachers, assessments, scoring, results, reports, analytics,
                audit, backups, api, mobile)
frontend/       Templates, CSS, JS, PWA assets and the vendored Chart.js
desktop/        Windows control panel and the single frozen entry point
tools/          Server runner, TLS proxy, certificate and provisioning tools
build/          PyInstaller spec and build workspace (generated)
installer/      Inno Setup script, PostgreSQL/windows setup scripts, build script
documentation/  Installation, administrator, teacher, security, troubleshooting,
                testing report and licence
storage/        Development data directory (not used by an installed server)
.dev/           Development smoke scripts and visual test artefacts
```

## Development

Requirements: Python 3.12+, PostgreSQL 14+ (tested with PostgreSQL 18), Node is
not required. Install Python dependencies with:

```
pip install -r requirements.txt
```

Create a development database and configure `backend/configuration.local.json`:

```json
{
  "debug": true,
  "data_dir": "C:/path/to/SchoolResult/storage",
  "database": {
    "name": "schoolresult",
    "user": "schooladmin",
    "password": "change-me",
    "host": "127.0.0.1",
    "port": 5432
  }
}
```

Then:

```
python backend/manage.py migrate
python backend/manage.py collectstatic --noinput
python backend/manage.py runserver 127.0.0.1:8000
```

The first-run wizard opens on `/setup/`. Never create a public default
administrator account.

For the production-style server (Waitress + HTTPS proxy):

```
python tools/make_certs.py
python tools/run_server.py
```

`tools/run_server.py` also exposes the maintenance modes used by the control
panel and installer: `--provision`, `--migrate`, `--collect-static`,
`--make-certs`, `--backup`, `--restore`, `--check`, `--wait-health`.

Tests: `python backend/manage.py test school.tests` (50 tests covering bulk
entry, the logo gallery, teacher sign-up and one-screen subject setup, the form
teacher folder, remarks autosave and offline save rules, phone password changes,
help pages, the connection page and first-run guidance).

## Build the Windows installer

On a Windows build machine with PyInstaller, PostgreSQL 18 and Inno Setup 6:

```powershell
powershell -ExecutionPolicy Bypass -File installer\build_installer.ps1 `
  -Python "C:\path\to\python.exe" `
  -PostgresRoot "C:\Program Files\PostgreSQL\18"
```

This produces `release\CHERITHSCHOOLS_Setup.exe`. The Setup bundles the
private PostgreSQL runtime; it does not download anything during installation.

Current deliverables in `release\`:

- `CHERITHSCHOOLS_Setup.exe` — installer, about 61 MB, unsigned
- `CHERITHSCHOOLS_Source_1.2.2.zip` — backend, frontend, desktop panel,
  tools, installer scripts, build spec and all guides

Older 1.0.0 files may still be present in `release\` as history.

The executable is unsigned. Windows SmartScreen will warn until a commercial
code-signing certificate is applied.

## Documentation

- `documentation/INSTALLATION_GUIDE.txt`
- `documentation/ADMINISTRATOR_GUIDE.txt`
- `documentation/TEACHER_GUIDE.txt`
- `documentation/TROUBLESHOOTING.txt`
- `documentation/SECURITY.txt`
- `documentation/INSTALL_NOTES.txt`
- `documentation/TESTING_REPORT.txt`
- `documentation/LICENSE.txt`

## Non-negotiables

- A teacher enters a score once; the application stores, calculates, distributes
  and displays it in the correct student's report card.
- A missing score is never silently treated as zero.
- A save is never confirmed before the server stores it.
- Published reports are never downloadable before publication.
- A restore always creates a safety backup first.
- The application never claims a feature works when it was not tested.

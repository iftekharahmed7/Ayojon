# Ayojon

Wedding planning and vendor marketplace for Bangladesh. CSE471 project, Group 2.

Built with Flask (Blueprints, Jinja2), SQLAlchemy + Flask-Migrate, Flask-Login, HTMX and Bootstrap 5.
SQLite in development, PostgreSQL in production.

## What is built so far

| Requirement | Status | Code |
| --- | --- | --- |
| Common 1: Registration, login, logout (couple / vendor, 3-step vendor form) | Done | `app/auth/`, `app/vendor/routes.py` (apply steps) |
| Common 2: Role management and admin panel | Done | `app/admin/` |
| Module 1.1: Vendor Profile & Package Management | Done | `app/vendor/` |
| Module 1.2: Wedding Project Setup & Auto Checklist | Done | `app/couple/project.py`, `app/couple/checklist.py`, `app/services/checklist.py` |
| Module 1.3: Guest List Management | Done | `app/couple/guests.py` |
| Module 1.4: Ceremony Templates & Timeline | Done | `app/couple/ceremonies.py` |
| Module 2.1: Vendor Search & Discovery with Maps | Done | `app/main/search.py`, `app/couple/my_wedding.py`, `app/static/js/maps.js`, `app/api/search.py` |
| Module 2.2: Custom Package Builder | Done | `app/couple/builder.py`, `app/api/builder.py` |
| Module 2.3: Package Comparison | Done | `app/couple/package_comparison.py` |
| Module 2.4: AI Wedding Chatbot | Done (needs `GEMINI_API_KEY` in `.env`) | `app/couple/chat.py`, `app/services/ai_chat.py` |
| Module 3.1a: Vendor Plans & Featured Listings | Done | `app/vendor/plans.py`, `app/services/plans.py`, `app/plan_models.py` |
| Module 3.1b: Verified Reviews & Ratings | Done | `app/couple/reviews.py`, `app/services/reviews.py`, `app/review_models.py` |
| Module 3.2a: Notifications & Email Reminders | Done | `app/notifications/`, `app/services/notification_events.py`, `mailer.py`, `reminders.py` |
| Module 3.2b: Calendar Sync & Reminders | Done (needs Google keys) | `app/couple/calendar_sync.py`, `app/services/google_calendar.py`, `calendar_watch.py` |
| Module 3.3: Quote Requests & Messaging, Deposit Payment & Commission | Done (Zinia's branch `member3-quote-payment-integration`) | `app/couple/quote_requests.py`, `app/couple/payments.py`, `app/vendor/quote_requests.py` |
| Module 3.4: Budget Optimiser, Availability Calendar & Booking Requests | Done | `app/couple/budget.py`, `app/couple/bookings.py`, `app/vendor/bookings.py`, `app/services/bookings.py` |
| Module 4: bKash (plan fees and deposits) | Done (demo page without keys) | `app/services/payment_gateway.py`, `app/couple/bkash_deposit.py`, `app/api/bkash.py` |
| Module 4: Gmail (Flask-Mail) | Done (outbox without keys) | `app/services/mailer.py` |
| Module 4: Google Calendar API | Done (needs Google keys) | see 3.2b |
| Module 4: Google Maps | Done (OpenStreetMap without a key) | `app/static/js/maps.js`, `app/templates/main/_map_files.html` |
| Module 4: AI planner and vendor matching with the Gemini API (Claude / OpenAI also supported) | Done (simple rules without a key) | `app/couple/planner.py`, `app/services/ai_planner.py`, `app/services/ai_chat.py` |

Extra pieces that the requirements imply:

- The admin can edit the checklist task templates and wedding function templates ("common templates").
- The timeline has a view-only family link, so both families can see the schedule without an account.
- The admin settings page stores the commission rate and the plan prices (used by Module 3).
- Ratings come only from reviews of completed bookings. The old demo numbers were removed by the Module 3 migration.
- Admin pages: **Emails** (every email sent or not sent, "Send due reminders now") and **Plans** (plan payments).
- Push notifications (Firebase) moved from the nav bar to the Notifications page.

## Run it on your computer

You need Python 3.11 or newer (built and tested on Python 3.13).

**Windows (PowerShell)**

```
python -m venv venv
venv\Scripts\activate
pip install -r requirements.txt
flask db upgrade
flask seed --demo
flask run
```

**macOS / Linux**

```
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
flask db upgrade
flask seed --demo
flask run
```

Open http://127.0.0.1:5000

`flask db upgrade` creates the database (`instance/ayojon.db`).
After pulling Module 3, run `flask db upgrade` and `flask seed --demo` again (it adds demo reviews and two featured vendors).
`flask seed --demo` adds the categories, templates and demo accounts.

### Demo accounts

Password for all of them: `demo12345` (local development only; `--demo` refuses to run in production).

| Role | Email | Log in at |
| --- | --- | --- |
| Couple (project, guests and timeline ready) | couple@ayojon.test | /login |
| Approved vendor | shapla@ayojon.test (also rupali@, alokchitro@, phoolbari@, mayabi@) | /login |
| Vendor waiting for approval | rongin@ayojon.test, chitrolekha@ayojon.test | /login |
| Admin | admin@ayojon.test | /admin/login |
| Couples whose wedding already happened (they wrote the demo reviews) | pastcouple1@ayojon.test to pastcouple6@ayojon.test | /login |

Demo plans: Lens & Lace is on Premium and Gulshan Lake View on Standard, so the search shows the "Ad" box.

To make a real admin: `flask create-admin`

## Run the tests

```
pytest
```

The tests cover every feature above, including who is allowed to see what.

## Project layout

```
app/
  __init__.py        create_app(): settings, database, login, blueprints
  config.py          settings from environment variables
  constants.py       site name, cities, traditions, guest groups
  models.py          all database tables
  utils.py           form parsing, formatting (taka, dates), settings, activity log
  seed.py, cli.py    `flask seed`, `flask create-admin`
  auth/              register, login, logout
  admin/             admin panel
  vendor/            vendor application + profile, packages, add-ons, photos
  couple/            project.py, checklist.py, guests.py, ceremonies.py, ... reviews.py, calendar_sync.py,
                     planner.py, bkash_deposit.py
  notifications/     the notifications page (every role)
  payments_demo/     the demo payment page (development only)
  main/              home, vendor list, vendor profile, family schedule link
  services/          checklist rules, photo uploads
  templates/         one folder per blueprint; files starting with _ are fragments
  static/            css/style.css (theme), js/app.js, vendor/ (Bootstrap, HTMX)
migrations/          database migrations (Flask-Migrate)
tests/               pytest tests
```

## How the pieces work

- **Roles.** Each blueprint has one `before_request` check (`couples_only`, `vendors_only`, `admins_only`).
  A page inside a blueprint is protected automatically. Routes that load a row by id also check the owner,
  so one couple or vendor gets a 404 for another's data.
- **Vendor approval.** `VendorProfile.status` goes `draft -> pending -> approved` or `rejected`.
  Only approved vendors appear on `/vendors`. A rejected vendor sees the reason and can apply again.
- **Auto checklist.** `app/services/checklist.py` copies the admin's task templates into a new project.
  Each task is due `wedding date - days_before`. If that day has passed, the task is due today.
  Changing the wedding date moves open auto tasks and the timeline with it.
- **Guest count.** `WeddingProject.guest_count` is the live headcount from the guest list.
  `expected_guest_count` is what the couple typed at setup and is never overwritten.
  Budget and package features should decide which of the two to use.
- **HTMX.** Used on the checklist (tick, add, delete) and the guest list (search, filter, add, delete).
  The route returns a fragment when `is_htmx()` is true and a normal redirect otherwise.
- **Forms.** Every POST form needs `{{ f.csrf() }}` (from `_forms.html`). HTMX sends the token in a header set in `base.html`.

## Changing the database

1. Edit `app/models.py`.
2. `flask db migrate -m "what changed"` then check the new file in `migrations/versions/`.
3. `flask db upgrade`.
4. Commit the migration file with your code.

One person should create migrations at a time. Two migrations made from the same starting point conflict.

## Outside services (Module 4)

Every service is optional. Without its keys the site still works and says what is missing.
The keys go in `.env` (see `.env.example`), then restart.

| Service | Keys | Without the keys |
| --- | --- | --- |
| Gmail (Flask-Mail) | `MAIL_USERNAME`, `MAIL_PASSWORD` (a Google app password) | emails are kept in Admin > Emails as "Not sent" |
| bKash sandbox | `BKASH_USERNAME`, `BKASH_PASSWORD`, `BKASH_APP_KEY`, `BKASH_APP_SECRET` | a demo payment page marked DEMO (development only) |
| SSLCOMMERZ sandbox | `SSLCOMMERZ_STORE_ID`, `SSLCOMMERZ_STORE_PASSWORD` | the SSLCOMMERZ button shows an error |
| Google Calendar | `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | the calendar page explains it is not set up |
| Google Maps | `GOOGLE_MAPS_API_KEY` | the free OpenStreetMap map |
| AI (the team uses Gemini) | `GEMINI_API_KEY` (free, Google AI Studio). `ANTHROPIC_API_KEY` or `OPENAI_API_KEY` also work; `AI_PROVIDER` picks | the chatbot says it is not connected; the planner uses simple rules |

- **Emails and calendar updates** run in a background thread right after the database is saved
  (`app/services/background.py`), so pages stay fast and nothing is sent for a change that was not saved.
- **Reminders** (checklist tasks due in 3 days, deposits due in 2 days, the wedding in 30/7/1 days) are sent
  once a day by themselves on the first page someone opens, or with `flask send-reminders`.
  `ReminderLog` makes sure nobody gets the same reminder twice.
- **Calendar sync** makes one "Ayojon wedding" calendar in the couple's Google account (scope
  `calendar.app.created`, so Ayojon cannot see their other calendars). Wedding day, functions, accepted
  bookings, deposit and balance due dates and open checklist tasks are added with reminders, and changed or
  removed by themselves when they change in Ayojon (`app/services/calendar_watch.py`).
- **bKash** is checked on the server: after bKash sends the user back, Ayojon calls execute (or status) and
  compares the amount before anything is marked paid.
- **AI planner**: Python picks the real options (approved vendors in the couple's city, free on the wedding
  date, real package prices); the AI only chooses among them by id and explains. Ids that were not offered
  are dropped, and prices always come from the database.

## Deploying to Render

`render.yaml` describes a free web service and a free PostgreSQL database.
In Render choose New > Blueprint, pick the repository, and enter `ADMIN_EMAIL` and `ADMIN_PASSWORD` when asked.
It is one website for everybody: couples and vendors log in at `/login`, the admin at `/admin/login`.

- **Build:** installs the packages and downloads the demo photos into `photo-cache/`.
- **Every start:** `flask prepare` updates the database and adds the base data, then gunicorn starts.
- **Demo site:** `DEMO_SITE=1` (set in `render.yaml`) adds the demo vendors, their photos and the DEMO payment page.
  The demo couple and vendors keep the public password `demo12345`, but there is no demo admin online: the admin is
  the one from `ADMIN_EMAIL` and `ADMIN_PASSWORD`. Take `DEMO_SITE` out for a real site.

Things to know about the free plan:

- The app refuses to start in production without a `SECRET_KEY` (Render generates one from `render.yaml`).
- Files are wiped at every restart. The demo photos come back by themselves, photos that a vendor uploads do not.
- Free web services cannot reach Gmail's mail ports, so leave `MAIL_USERNAME` and `MAIL_PASSWORD` empty there.
  Emails are then kept in Admin > Emails as "Not sent". In-app notifications work.
- The site sleeps after 15 quiet minutes, and the free database ends after 30 days.
- Google Calendar needs the new address in Google Cloud: `https://<your-site>.onrender.com/couple/calendar/callback`.

## REST API (Postman assignment)

Each student runs the server on the last four digits of their student ID. The port is set by
`FLASK_RUN_PORT` in `.flaskenv`; start with `python wsgi.py` or `flask run`.

| Student | Port | Feature 01 | Feature 02 | Postman collection |
|---|---|---|---|---|
| Iftekhar Ahmed (23101225) | 1225 | Vendor Profile & Package Management (`app/api/vendor.py`) | Vendor Search & Discovery with Maps (`app/api/search.py`) | `postman/Iftekhar_Ayojon_API_1225.postman_collection.json` |
| Dill Afrose Sultana (23301459) | 1459 | Wedding Project Setup & Auto Checklist (`app/api/wedding.py`) | Custom Package Builder (`app/api/builder.py`) | `postman/Dill_Ayojon_API_1459.postman_collection.json` |

`POST /api/login` (`app/api/auth.py`) returns a token; send it as `Authorization: Bearer <token>`.
Run each Postman folder from the top: its first request logs in and saves the token.

Fresh database (needed after pulling these APIs, and to start the demo over):
delete the `instance` folder, then `flask db upgrade` and `flask seed --demo`.
The demo couple's wedding is 120 days after the seed day; the collections compute the same date.

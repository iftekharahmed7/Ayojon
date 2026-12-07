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
| Module 3 | Not started | see "Where the next features go" |

Extra pieces that the requirements imply:

- The admin can edit the checklist task templates and wedding function templates ("common templates").
- The timeline has a view-only family link, so both families can see the schedule without an account.
- The admin settings page already stores the commission rate and plan prices for Module 3.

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
`flask seed --demo` adds the categories, templates and demo accounts.

### Demo accounts

Password for all of them: `demo12345` (local development only; `--demo` refuses to run in production).

| Role | Email | Log in at |
| --- | --- | --- |
| Couple (project, guests and timeline ready) | couple@ayojon.test | /login |
| Approved vendor | shapla@ayojon.test (also rupali@, alokchitro@, phoolbari@, mayabi@) | /login |
| Vendor waiting for approval | rongin@ayojon.test, chitrolekha@ayojon.test | /login |
| Admin | admin@ayojon.test | /admin/login |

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
  couple/            project.py, checklist.py, guests.py, ceremonies.py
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

## Where the next features go

| Feature | Suggested place |
| --- | --- |
| 3 Quotes, messaging, bookings, availability | new blueprint `app/bookings/` (couple and vendor routes) |
| 3 Payments + commission ledger | new blueprint `app/payments/`; read the rate with `get_setting("commission_rate")` |
| 3 Vendor plans | `app/vendor/`; prices from `get_setting("plan_price_standard")` |
| 3 Reviews | new file in `app/couple/`, shown on `main/vendor_detail.html` |
| 3 Notifications, calendar sync | new `app/services/` modules called from the routes |

To add a blueprint: create the folder with `__init__.py` and `routes.py` (copy `app/auth/`), then register it in
`_register_blueprints()` in `app/__init__.py`.

## Deploying to Render

`render.yaml` describes a free web service and a free PostgreSQL database.
In Render choose New > Blueprint, pick the repository, and enter `ADMIN_EMAIL` and `ADMIN_PASSWORD` when asked.

Things to know:

- The app refuses to start in production without a `SECRET_KEY` (Render generates one from `render.yaml`).
- Portfolio photos are saved on the server's disk. Render's free plan wipes that disk on every deploy or restart,
  so uploaded photos will disappear there. Use a Render disk (set `UPLOAD_FOLDER`) or cloud storage before a real launch.
- `render.yaml` has not been deployed yet. The app, migrations and tests were run on PostgreSQL 16 locally.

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

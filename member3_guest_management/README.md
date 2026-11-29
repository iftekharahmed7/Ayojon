# Ayyojon – Member 3, Module 1: Guest List Management

A focused, independently runnable extraction of **Guest List Management** from the original Ayyojon project.

## Included requirements

- Couple-only guest management.
- Add, edit and delete guests.
- Guest name, phone number and group.
- Search by guest name and filter by group.
- Live total headcount and group counts.
- Automatic synchronization of `WeddingProject.guest_count`.
- Project ownership protection: a couple cannot access another couple's guest records.
- Persistent SQLite database for local development.

Guest groups are retained from the source project: Family, Friends, Colleagues, Relatives, VIP and Neighbours.

## Requirements

- Python 3.10 or newer
- Windows PowerShell, macOS Terminal or Linux shell
- Internet connection for Bootstrap CDN assets (the Flask app itself runs locally)

## Run on Windows PowerShell

Open PowerShell inside this folder:

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
# If script activation is blocked:
# Set-ExecutionPolicy -Scope Process -ExecutionPolicy Bypass
# .\venv\Scripts\Activate.ps1

python -m pip install --upgrade pip
pip install -r requirements.txt
flask --app run.py init-db
python seed.py
python run.py
```

Open http://127.0.0.1:1208

Demo login:
- Email: `couple@ayyojon.local`
- Password: `AyyojonDemo123!`

Change the demo password before using this outside a local demonstration. The demo account is created by `seed.py`; the seed script does not overwrite an existing account.

## Database

The local database is generated automatically under:

`instance/ayyojon_guests.db`

The database is intentionally excluded from Git. Each developer creates their own local database using `init-db` and `seed.py`.

To reset local demo data, stop the server and delete `instance/ayyojon_guests.db`, then rerun the initialization and seed commands. This permanently deletes local demo records.

## Run tests

```powershell
pytest -q
```

Tests use a temporary in-memory database and do not alter your persistent local SQLite database.

## GitHub setup

1. Create a new repository on GitHub.
2. From this project folder, initialize and push:

```powershell
git init
git add .
git commit -m "Initial commit: guest management module"
git branch -M main
git remote add origin <your-repository-url>
git push -u origin main
```

The included GitHub Actions workflow runs the test suite automatically on pushes and pull requests to `main`.

## Routes

| Method | Route | Purpose |
|---|---|---|
| GET | `/login` | Sign in |
| GET | `/guests/` | Guest list, search and filter |
| POST | `/guests/add` | Add guest |
| POST | `/guests/<id>/edit` | Edit guest |
| POST | `/guests/<id>/delete` | Delete guest |
| GET | `/logout` | Sign out |

All POST forms use Flask-WTF CSRF protection.

## Project structure

```text
member3_guest_management/
├── app/
│   ├── models.py
│   ├── extensions.py
│   ├── routes/
│   │   ├── auth.py
│   │   └── guests.py
│   ├── services/
│   │   └── guest_service.py
│   ├── templates/
│   │   ├── base.html
│   │   ├── login.html
│   │   └── guests/
│   │       ├── index.html
│   │       └── _fields.html
│   └── static/css/guest.css
├── tests/
├── config.py
├── run.py
├── seed.py
├── requirements.txt
├── .env.example
└── .gitignore
```

## Integration into the team's shared Ayyojon application

**Important:** this folder is a standalone demo package. Do not copy its standalone `User` or `WeddingProject` classes over the team's shared models. Those classes are minimal local support models, not a replacement for the shared application schema.

When integrating:

1. Copy `app/services/guest_service.py` into the shared app's services package (or merge its functions into the existing service).
2. Merge the guest Blueprint from `app/routes/guests.py` into the shared routes package. Keep the shared project's existing login and role decorators.
3. Reuse the shared `Guest` and `WeddingProject` models from the original project. The source ZIP already defines `Guest` with `project_id`, `name`, `phone`, `group`, RSVP fields and `token`; `WeddingProject` already has `guest_count` and a `guests` relationship.
4. Register the guest Blueprint in the shared app factory: `app.register_blueprint(guests_bp)`.
5. Reuse the original Ayyojon guest templates and original `app_base.html` layout where possible. The standalone templates in this extraction are intentionally simplified so this module can run by itself.
6. Do not copy this package's standalone `models.py`, `auth.py`, `extensions.py`, `config.py` or `seed.py` into the shared project without merging against the existing shared definitions.
7. Add/retain the guest navigation link for couple users only.
8. Ensure the shared app registers its existing CSRF protection and that guest POST forms submit a valid CSRF token.
9. Run the shared project's complete test suite after integration.

### Shared model contract

The feature expects:
- `current_user.wedding_project` to return the logged-in couple's WeddingProject.
- `WeddingProject.id` and `WeddingProject.guest_count`.
- `Guest.id`, `Guest.project_id`, `Guest.name`, `Guest.phone`, `Guest.group`.
- `Guest.project` relationship to its WeddingProject.

The original source's `GUEST_GROUPS` values are `Family`, `Friends`, `Colleagues`, `Relatives`, `VIP`, and `Neighbours`. Preserve these values when integrating to avoid changing stored data or existing UI behavior.

## Source files reused / adapted

The extraction was based on the uploaded `ayyojon (4).zip`:
- `app/models/core.py`: Guest and WeddingProject schema contract; the standalone models are minimal equivalents for local execution.
- `app/services/guest_service.py`: validation, CRUD, headcount synchronization, search and group-count logic.
- `app/routes/guests.py`: ownership checks and couple-only route behavior.
- `app/templates/guests/index.html`, `_fields` and `_list`: functional layout and feature requirements, simplified into standalone templates.
- `tests/test_guests.py`: original expected behaviors informed the extracted test coverage.

The original feature also displayed RSVP and WhatsApp invitation details; those are outside the requested scope and were not carried into this focused extraction.

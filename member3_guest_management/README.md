
# Ayyojon – Guest List Management
**Member 3 | Module 1**

A Flask-based module for managing wedding guest lists, organizing guests, and tracking attendance.

## Features
- Add, edit, and delete guest records.
- Search guests by name and filter by group.
- Manage guest names, phone numbers, and groups.
- View total guest count and group-wise statistics.
- Automatically synchronize wedding guest counts.
- Enforce couple-only access and project ownership.

**Guest Groups:** Family, Friends, Colleagues, Relatives, VIP, Neighbours.

## Technology Stack
- Python 3.10+
- Flask
- SQLAlchemy
- Jinja2
- Bootstrap 5
- SQLite
- Pytest

## Installation & Setup

```powershell
py -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
flask --app run.py init-db
python seed.py
python run.py
```

Open: http://127.0.0.1:1208

### Demo Credentials
- **Email:** `couple@ayyojon.local`
- **Password:** `AyyojonDemo123!`

*Demo credentials are for local testing only. Change the password before deployment.*

## Testing

```powershell
pytest -q
```

Tests use a temporary database and do not modify local demo data.

## Project Structure

```text
member3_guest_management/
├── app/
│   ├── routes/
│   ├── services/
│   ├── templates/
│   ├── static/
│   ├── models.py
│   └── extensions.py
├── tests/
├── config.py
├── run.py
├── seed.py
└── requirements.txt
```

## Integration Notes

This package includes standalone `User` and `WeddingProject` models for demonstration purposes.

For integration into the main Ayyojon application:

1. Reuse the team's existing shared models.
2. Integrate the guest routes and service logic.
3. Register the Guest Management Blueprint.
4. Preserve existing authentication, authorization, and CSRF protection.
5. Run the complete project test suite after integration.

**Important:** Do not replace the team's shared models or authentication system with the standalone implementations included in this module.

"""Run small jobs after the database is saved (Module 3 notifications and calendar sync).

Sending an email or updating Google Calendar can take a second or two, and it must only happen
when the change it is about was really saved. So the code says:

    after_commit(send_email_job, email_row)

and the job runs in a background thread right after db.session.commit(). If the commit fails or
is rolled back, the job is dropped. A database row passed as an argument reaches the job as its id.
Tests set BACKGROUND_TASKS = False, which waits for the job to finish before carrying on.
"""
import logging
import threading

from flask import current_app
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from ..extensions import db

log = logging.getLogger("ayojon.background")
_KEY = "ayojon_after_commit_jobs"


def after_commit(func, *args, session=None):
    """Run func(*args) after the current database transaction is committed."""
    (session or db.session()).info.setdefault(_KEY, []).append((func, args))


def _as_plain_value(value):
    """A database row becomes its id (the row cannot be used in another thread)."""
    try:
        state = inspect(value)
    except Exception:          # not a database row
        return value
    identity = getattr(state, "identity", None)
    return identity[0] if identity else None


@event.listens_for(Session, "after_commit")
def _start_jobs(session):
    jobs = session.info.pop(_KEY, [])
    if not jobs:
        return
    try:
        app = current_app._get_current_object()
    except RuntimeError:
        log.warning("Dropped %d job(s): no Flask app", len(jobs))
        return
    jobs = [(func, tuple(_as_plain_value(arg) for arg in args)) for func, args in jobs]
    run_jobs(app, jobs)


@event.listens_for(Session, "after_rollback")
def _drop_jobs(session):
    session.info.pop(_KEY, None)


def run_jobs(app, jobs):
    """Run [(func, args), ...] in a thread with its own app context (and its own database session)."""
    def work():
        with app.app_context():
            for func, args in jobs:
                try:
                    func(*args)
                except Exception:              # a job must never break the page that started it
                    log.exception("Background job %s failed", getattr(func, "__name__", func))
                    db.session.rollback()
            db.session.remove()

    thread = threading.Thread(target=work, name="ayojon-job", daemon=True)
    thread.start()
    if not app.config.get("BACKGROUND_TASKS", True):
        thread.join()
    return thread

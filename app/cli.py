"""Command line helpers:  flask seed   |   flask seed --demo   |   flask create-admin"""
import os

import click

from .seed import DEMO_PASSWORD, create_admin, seed_base, seed_demo, seed_demo_extras


def admin_from_environment():
    """On a server with no shell (Render free plan) the admin comes from environment variables."""
    admin_email = os.environ.get("ADMIN_EMAIL")
    admin_password = os.environ.get("ADMIN_PASSWORD")
    if admin_email and admin_password:
        if len(admin_password) < 12:
            raise click.ClickException("ADMIN_PASSWORD must be at least 12 characters.")
        _user, created = create_admin("Admin", admin_email, admin_password)
        click.echo(f"Admin {admin_email}: {'created' if created else 'already exists'}.")


def demo_allowed(app):
    """The demo accounts use a public password: fine on your own computer and on a demo site (DEMO_SITE=1)."""
    return app.config["DEMO_SITE"] or not app.config["IS_PRODUCTION"]


def register_cli(app):
    @app.cli.command("seed")
    @click.option("--demo", is_flag=True, help="Also add demo accounts (local development only).")
    def seed_command(demo):
        """Add default categories, templates and settings. Safe to run again."""
        added = seed_base()
        click.echo(f"Base data ready ({added} new rows).")

        admin_from_environment()

        if demo:
            if not demo_allowed(app):
                raise click.ClickException("Demo data uses a public password. Not allowed in production.")
            created = seed_demo(with_admin=not app.config["IS_PRODUCTION"])
            created += seed_demo_extras()           # Module 3: reviews and featured vendors
            for role, email in created:
                click.echo(f"  {role:20} {email}")
            click.echo(f"Demo accounts ready. Password for all of them: {DEMO_PASSWORD}")

    @app.cli.command("create-admin")
    @click.option("--name", prompt="Admin name")
    @click.option("--email", prompt="Admin email")
    @click.option("--password", prompt=True, hide_input=True, confirmation_prompt=True)
    def create_admin_command(name, email, password):
        """Create an administrator account."""
        if len(password) < 12:
            raise click.ClickException("Use at least 12 characters for an admin password.")
        _user, created = create_admin(name.strip(), email, password)
        click.echo("Admin created." if created else "An account with this email already exists.")

    @app.cli.command("prepare")
    def prepare_command():
        """Get a server ready before it starts: update the database, add the base data, and on a demo site
        (DEMO_SITE=1) the demo vendors and photos. Safe to run at every start."""
        from flask_migrate import upgrade
        upgrade()
        seed_base()
        admin_from_environment()
        if app.config["DEMO_SITE"]:
            from .services.demo_photos import add_demo_photos
            seed_demo(with_admin=not app.config["IS_PRODUCTION"])
            seed_demo_extras()
            on_pages, _added, _kept, failed = add_demo_photos()
            click.echo(f"Demo site ready. Page photos: {on_pages}. Photos that could not be loaded: {len(failed)}.")
        click.echo("Ready.")

    @app.cli.command("demo-photos")
    @click.option("--download-only", is_flag=True, help="Only fetch the files (for the build step of a server).")
    def demo_photos_command(download_only):
        """Download free wedding photos for the pages and the demo vendors. Safe to run again."""
        from .services.demo_photos import add_demo_photos, fill_cache
        if download_only:
            click.echo(f"Photos ready for the server: {fill_cache()}.")
            return
        if not demo_allowed(app):
            raise click.ClickException("These photos are only for the demo vendors on your own computer.")
        click.echo("Downloading the photos. This can take a minute...")
        on_pages, added, kept, failed = add_demo_photos()
        click.echo(f"Pages: {on_pages} photos ready.")
        click.echo(f"Vendors that got photos ({len(added)}): {', '.join(added) or 'none'}")
        if kept:
            click.echo(f"Vendors who already had photos, left as they are: {', '.join(kept)}")
        if failed:
            click.echo(f"Could not download {len(failed)}: {', '.join(map(str, failed))}. Check the internet and run this again.")

    @app.cli.command("send-reminders")
    def send_reminders_command():
        """Module 3: send the checklist, deposit and wedding-date reminders that are due today."""
        from .services.reminders import send_due_reminders
        count = send_due_reminders()
        click.echo(f"{count} reminder{'s' if count != 1 else ''} sent.")

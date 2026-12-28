"""Command line helpers:  flask seed   |   flask seed --demo   |   flask create-admin"""
import os

import click

from .seed import DEMO_PASSWORD, create_admin, seed_base, seed_demo, seed_demo_extras


def register_cli(app):
    @app.cli.command("seed")
    @click.option("--demo", is_flag=True, help="Also add demo accounts (local development only).")
    def seed_command(demo):
        """Add default categories, templates and settings. Safe to run again."""
        added = seed_base()
        click.echo(f"Base data ready ({added} new rows).")

        # On a server with no shell (Render free plan) the admin comes from environment variables.
        admin_email = os.environ.get("ADMIN_EMAIL")
        admin_password = os.environ.get("ADMIN_PASSWORD")
        if admin_email and admin_password:
            if len(admin_password) < 12:
                raise click.ClickException("ADMIN_PASSWORD must be at least 12 characters.")
            _user, created = create_admin("Admin", admin_email, admin_password)
            click.echo(f"Admin {admin_email}: {'created' if created else 'already exists'}.")

        if demo:
            if app.config["IS_PRODUCTION"]:
                raise click.ClickException("Demo data uses a public password. Not allowed in production.")
            created = seed_demo()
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

    @app.cli.command("demo-photos")
    def demo_photos_command():
        """Download free wedding photos for the home page and the demo vendors. Safe to run again."""
        from .services.demo_photos import add_demo_photos
        if app.config["IS_PRODUCTION"]:
            raise click.ClickException("These photos are only for the demo vendors on your own computer.")
        click.echo("Downloading the photos. This can take a minute...")
        on_home, added, kept, failed = add_demo_photos()
        click.echo(f"Home page: {on_home} photos ready.")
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

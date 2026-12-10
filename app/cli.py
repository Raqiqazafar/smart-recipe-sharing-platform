import os
import click
from flask import Flask
from . import db
from .models import User


def register_cli_commands(app: Flask):
    """Register custom CLI commands with the Flask application."""

    @app.cli.command("create-admin")
    @click.option("--username", default=None, help="Admin username")
    @click.option("--email", default=None, help="Admin email (defaults to ADMIN_EMAIL env var or admin@example.com)")
    @click.option("--password", default=None, help="Admin password (defaults to ADMIN_PASSWORD env var or Admin1234!)")
    def create_admin(username, email, password):
        """Create or update an administrator account. Supports ADMIN_EMAIL and ADMIN_PASSWORD env vars."""
        create_or_update_admin(username, email, password)

    @app.cli.command("seed-recipes")
    def seed_recipes():
        """Add demo chefs and 16 approved sample recipes (safe to re-run)."""
        from .seed_data import seed_demo_content

        result = seed_demo_content(app.static_folder)
        click.echo(f"Recipes created: {result['created']} (already existed: {result['skipped']})")

    @app.cli.command("seed-admin")
    @click.option("--username", default="admin", help="Admin username")
    @click.option("--email", default="admin@example.com", help="Admin email")
    @click.option("--password", default="Admin1234!", help="Admin password")
    def seed_admin(username, email, password):
        """Seed or update an administrator account for local testing."""
        create_or_update_admin(username, email, password)


def create_or_update_admin(username=None, email=None, password=None):
    """Helper logic to create or update an administrator user."""
    env_email = os.environ.get("ADMIN_EMAIL")
    env_password = os.environ.get("ADMIN_PASSWORD")
    env_username = os.environ.get("ADMIN_USERNAME")

    final_email = email or env_email or "admin@example.com"
    final_password = password or env_password or "Admin1234!"
    final_username = username or env_username or (final_email.split("@")[0] if final_email else "admin")

    existing_user = User.query.filter(
        (User.username == final_username) | (User.email == final_email)
    ).first()

    if existing_user:
        existing_user.role = "admin"
        existing_user.is_active = True
        existing_user.set_password(final_password)
        db.session.commit()
        click.echo(f"Admin user '{existing_user.username}' ({existing_user.email}) updated successfully.")
        return existing_user
    else:
        admin_user = User(
            username=final_username,
            email=final_email,
            role="admin",
            is_active=True,
        )
        admin_user.set_password(final_password)
        db.session.add(admin_user)
        db.session.commit()
        click.echo(f"Admin user '{final_username}' ({final_email}) created successfully.")
        return admin_user

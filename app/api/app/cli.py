"""Flask CLI commands for local and production administration."""

import click
from flask import Flask

from .models.user import User
from .services.auth_service import create_spesialis


def register_cli_commands(app: Flask) -> None:
    """Attach management CLI commands to the Flask application."""

    @app.cli.command("create-specialist")
    @click.option("--email", required=True, help="Specialist login email.")
    @click.option("--username", required=True, help="Unique username.")
    @click.option(
        "--password",
        prompt=True,
        hide_input=True,
        confirmation_prompt=True,
        help="Specialist password.",
    )
    def create_specialist_cmd(email: str, username: str, password: str) -> None:
        """Provision a campus specialist account."""
        normalized = email.strip().lower()
        if User.query.filter(
            (User.email == normalized) | (User.username == username.strip())
        ).first():
            raise click.ClickException("A user with that email or username already exists.")

        user = create_spesialis(email=normalized, username=username, password=password)
        click.echo(f"Created specialist account: {user.email} ({user.id})")

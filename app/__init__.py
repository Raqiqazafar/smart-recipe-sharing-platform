import os
from flask import Flask, render_template
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_login import LoginManager
from flask_wtf.csrf import CSRFProtect

from .config import config_by_name

# Initialize Flask extensions
db = SQLAlchemy()
migrate = Migrate()
login_manager = LoginManager()
csrf = CSRFProtect()


def create_app(config_name: str | None = None) -> Flask:
    """Application factory for the Smart Recipe & Cookbook Sharing Platform."""
    app = Flask(__name__)

    # Determine configuration mode
    if config_name is None:
        config_name = os.environ.get("FLASK_ENV", "development").lower()

    config_class = config_by_name.get(config_name, config_by_name["default"])
    app.config.from_object(config_class)

    # Loud warning if production runs with the insecure default secret key
    if config_name == "production" and app.config.get("SECRET_KEY", "").startswith(
        "dev-insecure"
    ):
        app.logger.warning(
            "SECURITY WARNING: SECRET_KEY is not set. Set a long random SECRET_KEY "
            "in your environment / Azure App Settings."
        )

    # Initialize extensions with app instance
    db.init_app(app)
    migrate.init_app(app, db)
    csrf.init_app(app)

    # Configure Flask-Login
    login_manager.init_app(app)
    login_manager.login_view = "auth.login"
    login_manager.login_message = "Please log in to access this page."
    login_manager.login_message_category = "warning"

    @login_manager.user_loader
    def load_user(user_id: str):
        from .models import User

        return db.session.get(User, int(user_id))

    # Register Blueprints
    from .blueprints.main import main_bp
    from .blueprints.auth import auth_bp
    from .blueprints.recipes import recipes_bp
    from .blueprints.cookbook import cookbook_bp
    from .blueprints.admin import admin_bp

    app.register_blueprint(main_bp)
    app.register_blueprint(auth_bp, url_prefix="/auth")
    app.register_blueprint(recipes_bp, url_prefix="/recipes")
    app.register_blueprint(cookbook_bp, url_prefix="/cookbook")
    app.register_blueprint(admin_bp, url_prefix="/admin")

    # Register custom CLI commands
    from .cli import register_cli_commands

    register_cli_commands(app)

    @app.after_request
    def set_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(), microphone=(), geolocation=()"
        )
        return response

    @app.context_processor
    def inject_globals():
        from datetime import datetime

        return {"now_year": datetime.now().year}

    # Register HTTP Error Handlers
    @app.errorhandler(403)
    def forbidden_error(error):
        return render_template("errors/403.html"), 403

    @app.errorhandler(404)
    def not_found_error(error):
        return render_template("errors/404.html"), 404

    @app.errorhandler(500)
    def internal_error(error):
        db.session.rollback()
        return render_template("errors/500.html"), 500

    # Shell context for flask shell
    @app.shell_context_processor
    def make_shell_context():
        from . import models

        return {
            "db": db,
            "User": models.User,
            "Recipe": models.Recipe,
            "Ingredient": models.Ingredient,
            "RecipeIngredient": models.RecipeIngredient,
            "Cookbook": models.Cookbook,
            "CookbookItem": models.CookbookItem,
            "Comment": models.Comment,
            "Rating": models.Rating,
            "AdminAction": models.AdminAction,
        }

    return app

import os
from datetime import timedelta
from pathlib import Path
from dotenv import load_dotenv

# Base directory of the project
BASE_DIR = Path(__file__).resolve().parent.parent

# Load environment variables from .env if present
load_dotenv(BASE_DIR / ".env")


def get_bool_env(key: str, default: bool = False) -> bool:
    """Helper to parse boolean values from environment variables."""
    val = os.environ.get(key)
    if val is None:
        return default
    return val.strip().lower() in ("true", "1", "yes", "on")


def normalize_database_url(url: str) -> str:
    """Normalize database URL for SQLAlchemy compatibility."""
    if not url:
        return f"sqlite:///{BASE_DIR / 'recipe_platform.db'}"
    if url.startswith("postgres://"):
        return url.replace("postgres://", "postgresql://", 1)
    return url


class Config:
    """Base configuration loaded from environment variables with safe defaults."""

    SECRET_KEY = os.environ.get(
        "SECRET_KEY", "dev-insecure-secret-key-change-in-production"
    )

    # Database configuration
    DATABASE_URL = normalize_database_url(
        os.environ.get("DATABASE_URL", f"sqlite:///{BASE_DIR / 'recipe_platform.db'}")
    )
    SQLALCHEMY_DATABASE_URI = DATABASE_URL
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # Engine options tailored for both SQLite and Azure SQL Serverless
    _is_sqlite = DATABASE_URL.startswith("sqlite")
    _pool_pre_ping = get_bool_env("DB_POOL_PRE_PING", True)
    _pool_recycle = int(os.environ.get("DB_POOL_RECYCLE", 1800))
    _pool_timeout = int(os.environ.get("DB_POOL_TIMEOUT", 30))

    if _is_sqlite:
        SQLALCHEMY_ENGINE_OPTIONS = {
            "pool_pre_ping": _pool_pre_ping,
        }
    else:
        # Optimized for Azure SQL Serverless / PostgreSQL / MySQL
        _pool_size = int(os.environ.get("DB_POOL_SIZE", 10))
        _max_overflow = int(os.environ.get("DB_MAX_OVERFLOW", 20))
        _connect_timeout = int(os.environ.get("DB_CONNECT_TIMEOUT", 30))

        engine_opts = {
            "pool_pre_ping": _pool_pre_ping,
            "pool_recycle": _pool_recycle,
            "pool_timeout": _pool_timeout,
            "pool_size": _pool_size,
            "max_overflow": _max_overflow,
        }

        # Add connection timeout connect_args for SQL Server / pyodbc
        if "mssql" in DATABASE_URL or "azure" in DATABASE_URL:
            engine_opts["connect_args"] = {
                "timeout": _connect_timeout,
            }

        SQLALCHEMY_ENGINE_OPTIONS = engine_opts

    # Azure SQL Serverless Transient Error Retry Settings
    DB_MAX_RETRIES = int(os.environ.get("DB_MAX_RETRIES", 3))
    DB_RETRY_INTERVAL = float(os.environ.get("DB_RETRY_INTERVAL", 2.0))

    # Flask-WTF / CSRF settings
    WTF_CSRF_ENABLED = get_bool_env("WTF_CSRF_ENABLED", True)
    WTF_CSRF_TIME_LIMIT = None

    # Session & Cookie Security
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SAMESITE = "Lax"
    REMEMBER_COOKIE_DURATION = timedelta(
        days=int(os.environ.get("REMEMBER_COOKIE_DURATION_DAYS", 14))
    )

    # Azure Blob Storage & Local Upload Configuration
    AZURE_STORAGE_CONNECTION_STRING = os.environ.get("AZURE_STORAGE_CONNECTION_STRING")
    AZURE_STORAGE_CONTAINER_NAME = os.environ.get(
        "AZURE_STORAGE_CONTAINER_NAME", "recipe-images"
    )
    UPLOAD_FOLDER = os.environ.get(
        "UPLOAD_FOLDER", str(BASE_DIR / "app" / "static" / "uploads")
    )
    MAX_CONTENT_LENGTH = int(os.environ.get("MAX_CONTENT_LENGTH", 5 * 1024 * 1024))  # 5 MB
    ALLOWED_IMAGE_EXTENSIONS = {"jpg", "jpeg", "png", "webp"}

    # Outgoing email (password reset). If MAIL_SERVER is empty, the reset link
    # is only written to the server log (fine for local development).
    MAIL_SERVER = os.environ.get("MAIL_SERVER", "")
    MAIL_PORT = int(os.environ.get("MAIL_PORT", 587))
    MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
    MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")
    MAIL_USE_TLS = get_bool_env("MAIL_USE_TLS", True)
    MAIL_DEFAULT_SENDER = os.environ.get("MAIL_DEFAULT_SENDER", "") or os.environ.get("MAIL_USERNAME", "")
    PASSWORD_RESET_MAX_AGE = int(os.environ.get("PASSWORD_RESET_MAX_AGE", 3600))

    # Login brute-force protection (per IP + account identifier)
    LOGIN_MAX_ATTEMPTS = int(os.environ.get("LOGIN_MAX_ATTEMPTS", 5))
    LOGIN_LOCKOUT_SECONDS = int(os.environ.get("LOGIN_LOCKOUT_SECONDS", 900))

    # Application details
    APP_NAME = os.environ.get("APP_NAME", "Smart Recipe & Cookbook Platform")
    APP_VERSION = os.environ.get("APP_VERSION", "2.0.0")


class DevelopmentConfig(Config):
    """Development environment configuration."""

    DEBUG = get_bool_env("FLASK_DEBUG", True)
    TESTING = False
    SQLALCHEMY_ECHO = get_bool_env("SQLALCHEMY_ECHO", False)
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False


class ProductionConfig(Config):
    """Production environment configuration with strict security defaults."""

    DEBUG = False
    TESTING = False
    SQLALCHEMY_ECHO = False
    SESSION_COOKIE_SECURE = get_bool_env("SESSION_COOKIE_SECURE", True)
    REMEMBER_COOKIE_SECURE = get_bool_env("REMEMBER_COOKIE_SECURE", True)


class TestingConfig(Config):
    """Testing environment configuration."""

    TESTING = True
    DEBUG = False
    SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URL", "sqlite:///:memory:")
    SQLALCHEMY_ENGINE_OPTIONS = {"pool_pre_ping": True}
    WTF_CSRF_ENABLED = False
    SESSION_COOKIE_SECURE = False
    REMEMBER_COOKIE_SECURE = False


config_by_name = {
    "development": DevelopmentConfig,
    "production": ProductionConfig,
    "testing": TestingConfig,
    "default": DevelopmentConfig,
}

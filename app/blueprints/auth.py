import time
from urllib.parse import urlsplit
from datetime import datetime, timezone
from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    request,
    current_app,
)
from flask_login import login_user, logout_user, login_required, current_user
from app import db
from app.models import User
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from app.forms import (
    RegistrationForm,
    LoginForm,
    ForgotPasswordForm,
    ResetPasswordForm,
    ChangePasswordForm,
)
from app.services.email import send_email

auth_bp = Blueprint("auth", __name__)

# In-memory failed-login tracker: {(ip, identifier): [timestamps]}
# Note: per-process. For multi-worker deployments use Redis / Flask-Limiter.
_failed_logins: dict = {}


def _login_key(identifier: str) -> tuple:
    return (request.remote_addr or "unknown", identifier.lower())


def _recent_failures(key: tuple) -> list:
    window = current_app.config.get("LOGIN_LOCKOUT_SECONDS", 900)
    now = time.time()
    attempts = [t for t in _failed_logins.get(key, []) if now - t < window]
    if attempts:
        _failed_logins[key] = attempts
    else:
        _failed_logins.pop(key, None)
    return attempts


def is_login_locked(identifier: str) -> bool:
    max_attempts = current_app.config.get("LOGIN_MAX_ATTEMPTS", 5)
    return len(_recent_failures(_login_key(identifier))) >= max_attempts


def record_failed_login(identifier: str) -> None:
    key = _login_key(identifier)
    _failed_logins.setdefault(key, []).append(time.time())


def clear_failed_logins(identifier: str) -> None:
    _failed_logins.pop(_login_key(identifier), None)


def is_safe_redirect_url(target: str | None) -> bool:
    """Validate that redirect target is relative to prevent open-redirect vulnerabilities."""
    if not target:
        return False
    ref_url = urlsplit(request.host_url)
    test_url = urlsplit(target)
    return test_url.scheme in ("", "http", "https") and ref_url.netloc == (
        test_url.netloc or ref_url.netloc
    )


def dashboard_url_for(user) -> str:
    """Return the landing page for a logged-in user based on role."""
    if user.is_admin:
        return url_for("admin.dashboard")
    return url_for("recipes.my_recipes")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Register a new user account.

    Public registration strictly assigns role='user' and is_active=True.
    Client-specified roles are never accepted.
    """
    if current_user.is_authenticated:
        return redirect(dashboard_url_for(current_user))

    form = RegistrationForm()
    if form.validate_on_submit():
        user = User(
            username=form.username.data.strip(),
            email=form.email.data.strip().lower(),
            role="user",  # Security requirement: Never allow setting role via public registration
            is_active=True,
        )
        user.set_password(form.password.data)

        db.session.add(user)
        db.session.commit()

        flash(
            "Your account has been created successfully! You can now log in.",
            "success",
        )
        return redirect(url_for("auth.login"))

    return render_template("auth/register.html", form=form)


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Authenticate existing users.

    Verifies credentials and blocks deactivated accounts with a clear notification.
    """
    if current_user.is_authenticated:
        return redirect(dashboard_url_for(current_user))

    form = LoginForm()
    if form.validate_on_submit():
        identifier = form.username_or_email.data.strip()

        if is_login_locked(identifier):
            minutes = max(1, current_app.config.get("LOGIN_LOCKOUT_SECONDS", 900) // 60)
            flash(
                f"Too many failed login attempts. Please try again in {minutes} minutes.",
                "danger",
            )
            return render_template("auth/login.html", form=form), 429

        user = User.query.filter(
            (User.username.ilike(identifier)) | (User.email.ilike(identifier))
        ).first()

        if user is None or not user.check_password(form.password.data):
            record_failed_login(identifier)
            flash("Invalid username/email or password.", "danger")
            return render_template("auth/login.html", form=form)

        clear_failed_logins(identifier)

        # Requirement: Block login if is_active is false with a clear message
        if not user.is_active:
            flash(
                "Your account has been deactivated. Please contact support.",
                "danger",
            )
            return render_template("auth/login.html", form=form)

        # Update last login timestamp upon successful authentication
        user.last_login_at = datetime.now(timezone.utc)
        db.session.commit()

        login_user(user, remember=form.remember_me.data)
        flash(f"Welcome back, {user.username}!", "success")

        # Role-based landing page: admin -> Admin Dashboard, user -> My Recipes.
        next_page = request.args.get("next")
        if next_page and is_safe_redirect_url(next_page):
            # A normal user must never be sent into the admin area.
            if user.is_admin or not urlsplit(next_page).path.startswith("/admin"):
                return redirect(next_page)

        return redirect(dashboard_url_for(user))

    return render_template("auth/login.html", form=form)


@auth_bp.route("/logout")
@login_required
def logout():
    """Log out the current user session."""
    logout_user()
    flash("You have been logged out successfully.", "info")
    return redirect(url_for("main.index"))


# ---------------------------------------------------------------------------
# Password reset (forgot password) and change password
# ---------------------------------------------------------------------------
def _reset_serializer() -> URLSafeTimedSerializer:
    return URLSafeTimedSerializer(current_app.config["SECRET_KEY"], salt="password-reset")


def generate_reset_token(user: User) -> str:
    """Signed, expiring token. Includes a password fingerprint so it dies after use."""
    return _reset_serializer().dumps({"uid": user.id, "ph": user.password_hash[-12:]})


def verify_reset_token(token: str):
    """Return the User for a valid token, otherwise None."""
    try:
        data = _reset_serializer().loads(
            token, max_age=current_app.config.get("PASSWORD_RESET_MAX_AGE", 3600)
        )
    except (BadSignature, SignatureExpired):
        return None
    user = db.session.get(User, data.get("uid"))
    if user is None or not user.is_active:
        return None
    if user.password_hash[-12:] != data.get("ph"):
        return None  # password already changed -> token is used up
    return user


@auth_bp.route("/forgot-password", methods=["GET", "POST"])
def forgot_password():
    """Send a password reset link. Always shows the same message (no account enumeration)."""
    if current_user.is_authenticated:
        return redirect(url_for("auth.change_password"))

    form = ForgotPasswordForm()
    if form.validate_on_submit():
        email = form.email.data.strip().lower()
        user = User.query.filter(User.email.ilike(email)).first()
        if user and user.is_active:
            token = generate_reset_token(user)
            link = url_for("auth.reset_password", token=token, _external=True)
            minutes = current_app.config.get("PASSWORD_RESET_MAX_AGE", 3600) // 60
            send_email(
                user.email,
                "Reset your SmartRecipe password",
                f"Hello {user.username},\n\nUse this link to reset your password "
                f"(valid for {minutes} minutes):\n{link}\n\n"
                "If you did not request this, you can ignore this email.",
            )
        flash(
            "If an account with that email exists, a password reset link has been sent.",
            "info",
        )
        return redirect(url_for("auth.login"))

    return render_template("auth/forgot_password.html", form=form)


@auth_bp.route("/reset-password/<token>", methods=["GET", "POST"])
def reset_password(token):
    """Set a new password using a valid reset token."""
    user = verify_reset_token(token)
    if user is None:
        flash("That reset link is invalid or has expired. Please request a new one.", "danger")
        return redirect(url_for("auth.forgot_password"))

    form = ResetPasswordForm()
    if form.validate_on_submit():
        user.set_password(form.password.data)
        db.session.commit()
        clear_failed_logins(user.username)
        flash("Your password has been reset. You can now log in.", "success")
        return redirect(url_for("auth.login"))

    return render_template("auth/reset_password.html", form=form)


@auth_bp.route("/change-password", methods=["GET", "POST"])
@login_required
def change_password():
    """Change password while logged in (current password required)."""
    form = ChangePasswordForm()
    if form.validate_on_submit():
        if not current_user.check_password(form.current_password.data):
            flash("Your current password is incorrect.", "danger")
            return render_template("auth/change_password.html", form=form)
        current_user.set_password(form.password.data)
        db.session.commit()
        flash("Your password has been changed.", "success")
        return redirect(url_for("main.profile"))

    return render_template("auth/change_password.html", form=form)

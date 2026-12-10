import functools
from flask import abort, flash, redirect, request, url_for
from flask_login import current_user, login_required

__all__ = ["role_required", "admin_required", "login_required"]


def role_required(*roles: str):
    """Decorator to require specific roles for accessing a view.

    - Redirects unauthenticated users to the login page.
    - Aborts with HTTP 403 Forbidden if user lacks required role.
    """

    def decorator(f):
        @functools.wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                flash("Please log in to access this resource.", "warning")
                return redirect(url_for("auth.login", next=request.url))

            if current_user.role not in roles:
                abort(403)

            return f(*args, **kwargs)

        return decorated_function

    return decorator


def admin_required(f):
    """Decorator to require administrator role ('admin') for accessing a view."""
    return role_required("admin")(f)

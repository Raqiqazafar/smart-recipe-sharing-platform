from datetime import datetime, timezone, timedelta
from typing import Optional
from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    request,
    jsonify,
    abort,
)
from flask_login import login_required, current_user
from sqlalchemy import func, case
from app import db
from app.models import User, Recipe, AdminAction, utc_now
from app.services.blob_storage import storage_service

admin_bp = Blueprint("admin", __name__)


@admin_bp.before_request
def require_admin_privileges():
    """Blueprint-level before_request security gate.

    Ensures every /admin route strictly requires an authenticated user with role == 'admin'.
    Unauthenticated requests redirect to login; non-admin users receive HTTP 403 Forbidden.
    """
    if not current_user.is_authenticated:
        flash("Please log in with administrator privileges to access this area.", "warning")
        return redirect(url_for("auth.login", next=request.url))

    if current_user.role != "admin":
        abort(403)


def log_admin_action(
    action: str,
    target_type: str,
    target_id: Optional[int] = None,
    details: Optional[str] = None,
) -> AdminAction:
    """Helper to record an event in the admin_actions audit log table."""
    action_entry = AdminAction(
        admin_id=current_user.id,
        action=action,
        target_type=target_type,
        target_id=target_id,
        details=details,
        created_at=utc_now(),
    )
    db.session.add(action_entry)
    db.session.commit()
    return action_entry


def check_admin_lockout(
    target_user: User, action_name: str = "modify"
) -> tuple[bool, str]:
    """Lockout Protections:

    1. An admin cannot demote, deactivate, or delete their own account.
    2. The last remaining admin can never be removed, deactivated, or demoted.
    """
    if target_user.id == current_user.id:
        return False, f"You cannot {action_name} your own administrator account."

    if target_user.role == "admin":
        total_admins = User.query.filter_by(role="admin").count()
        if total_admins <= 1:
            return False, f"Cannot {action_name} the last remaining administrator in the system."

        if action_name == "deactivate":
            active_admins = User.query.filter_by(role="admin", is_active=True).count()
            if active_admins <= 1 and target_user.is_active:
                return False, "Cannot deactivate the only active administrator in the system."

    return True, ""


# ============================================================================
# 1. ADMIN DASHBOARD & CHARTS
# ============================================================================


@admin_bp.route("/")
@admin_bp.route("/dashboard")
def dashboard():
    """Admin Dashboard with summary statistics cards and 14-day submission Chart.js chart."""
    now = utc_now()
    week_ago = now - timedelta(days=7)

    # Metric counts
    total_users = User.query.count()
    new_users_week = User.query.filter(User.created_at >= week_ago).count()
    total_recipes = Recipe.query.count()
    pending_count = Recipe.query.filter_by(status="pending").count()
    approved_count = Recipe.query.filter_by(status="approved").count()
    rejected_count = Recipe.query.filter_by(status="rejected").count()

    # 14-Day Recipe Submission Trend for Chart.js
    chart_labels = []
    chart_data = []
    today = now.date()

    for i in range(13, -1, -1):
        day = today - timedelta(days=i)
        day_start = datetime(day.year, day.month, day.day, 0, 0, 0, tzinfo=timezone.utc)
        day_end = day_start + timedelta(days=1)
        cnt = (
            Recipe.query.filter(
                Recipe.created_at >= day_start, Recipe.created_at < day_end
            ).count()
        )
        chart_labels.append(day.strftime("%b %d"))
        chart_data.append(cnt)

    # Recent items
    recent_pending = (
        Recipe.query.filter_by(status="pending")
        .order_by(Recipe.created_at.desc())
        .limit(5)
        .all()
    )
    recent_actions = (
        AdminAction.query.order_by(AdminAction.created_at.desc()).limit(10).all()
    )

    stats = {
        "total_users": total_users,
        "new_users_week": new_users_week,
        "total_recipes": total_recipes,
        "pending_count": pending_count,
        "approved_count": approved_count,
        "rejected_count": rejected_count,
    }

    return render_template(
        "admin/dashboard.html",
        stats=stats,
        chart_labels=chart_labels,
        chart_data=chart_data,
        recent_pending=recent_pending,
        recent_actions=recent_actions,
    )


# ============================================================================
# 2. RECIPE MODERATION
# ============================================================================


@admin_bp.route("/recipes")
def recipes():
    """Recipe moderation table: search, filter by status, default sorted with pending first."""
    page = request.args.get("page", 1, type=int)
    status_filter = request.args.get("status", "all").strip().lower()
    search_query = request.args.get("q", "").strip()

    query = Recipe.query.join(User, Recipe.author_id == User.id)

    # Status filter
    if status_filter in ("pending", "approved", "rejected"):
        query = query.filter(Recipe.status == status_filter)

    # Search filter (by recipe title or author username)
    if search_query:
        term = f"%{search_query}%"
        query = query.filter(
            (Recipe.title.ilike(term)) | (User.username.ilike(term))
        )

    # Default sort: Pending first, then rejected, then approved, ordered by created_at DESC
    status_priority = case(
        (Recipe.status == "pending", 0),
        (Recipe.status == "rejected", 1),
        else_=2,
    )
    query = query.order_by(status_priority.asc(), Recipe.created_at.desc())

    pagination = query.paginate(page=page, per_page=15, error_out=False)

    return render_template(
        "admin/recipes.html",
        pagination=pagination,
        recipes=pagination.items,
        current_status=status_filter,
        search_query=search_query,
    )


@admin_bp.route("/recipes/<int:recipe_id>")
@admin_bp.route("/recipes/<int:recipe_id>/review")
def recipe_review(recipe_id: int):
    """Detailed recipe inspection for moderation approval or rejection."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    return render_template("admin/recipe_review.html", recipe=recipe)


@admin_bp.route("/recipes/<int:recipe_id>/approve", methods=["POST"])
def approve_recipe(recipe_id: int):
    """Approve a recipe, setting status='approved', reviewed_by, and reviewed_at."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    recipe.approve(current_user)
    db.session.commit()

    log_admin_action(
        action="approve_recipe",
        target_type="recipe",
        target_id=recipe.id,
        details=f"Approved recipe '{recipe.title}' (ID: {recipe.id}) authored by {recipe.author.username}",
    )

    flash(f"Recipe '{recipe.title}' has been approved and is now live.", "success")
    return redirect(request.referrer or url_for("admin.recipes"))


@admin_bp.route("/recipes/<int:recipe_id>/reject", methods=["POST"])
def reject_recipe(recipe_id: int):
    """Reject a recipe with a required rejection_reason."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    rejection_reason = request.form.get("rejection_reason", "").strip()
    if not rejection_reason:
        flash("A rejection reason is required to reject a recipe.", "danger")
        return redirect(url_for("admin.recipe_review", recipe_id=recipe.id))

    recipe.reject(current_user, rejection_reason)
    db.session.commit()

    log_admin_action(
        action="reject_recipe",
        target_type="recipe",
        target_id=recipe.id,
        details=f"Rejected recipe '{recipe.title}' (ID: {recipe.id}). Reason: {rejection_reason}",
    )

    flash(f"Recipe '{recipe.title}' has been marked as rejected.", "warning")
    return redirect(request.referrer or url_for("admin.recipes"))


@admin_bp.route("/recipes/<int:recipe_id>/reset-pending", methods=["POST"])
def reset_recipe_pending(recipe_id: int):
    """Reset a recipe's status back to 'pending'."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    recipe.status = "pending"
    recipe.reviewed_by = None
    recipe.reviewed_at = None
    recipe.rejection_reason = None
    db.session.commit()

    log_admin_action(
        action="reset_recipe_pending",
        target_type="recipe",
        target_id=recipe.id,
        details=f"Moved recipe '{recipe.title}' (ID: {recipe.id}) back to pending status.",
    )

    flash(f"Recipe '{recipe.title}' moved back to pending moderation.", "info")
    return redirect(request.referrer or url_for("admin.recipes"))


@admin_bp.route("/recipes/<int:recipe_id>/delete", methods=["POST"])
def delete_recipe(recipe_id: int):
    """Delete a recipe and clean up associated image files."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    title = recipe.title
    recipe_id_val = recipe.id
    if recipe.image_url:
        storage_service.delete_image(recipe.image_url)

    db.session.delete(recipe)
    db.session.commit()

    log_admin_action(
        action="delete_recipe",
        target_type="recipe",
        target_id=recipe_id_val,
        details=f"Deleted recipe '{title}' (ID: {recipe_id_val}).",
    )

    flash(f"Recipe '{title}' has been permanently deleted.", "danger")
    return redirect(url_for("admin.recipes"))


@admin_bp.route("/recipes/bulk", methods=["POST"])
def bulk_recipe_action():
    """Bulk moderation: select multiple recipes and approve/reject/delete."""
    recipe_ids_raw = (
        request.form.getlist("recipe_ids[]") or request.form.getlist("recipe_ids")
    )
    bulk_action = request.form.get("bulk_action", "").strip().lower()
    bulk_reason = request.form.get("bulk_rejection_reason", "").strip()

    if not recipe_ids_raw:
        flash("No recipes were selected for bulk action.", "warning")
        return redirect(url_for("admin.recipes"))

    try:
        recipe_ids = [int(rid) for rid in recipe_ids_raw]
    except ValueError:
        flash("Invalid recipe identifiers provided.", "danger")
        return redirect(url_for("admin.recipes"))

    if bulk_action == "reject" and not bulk_reason:
        flash("A rejection reason is required when bulk rejecting recipes.", "danger")
        return redirect(url_for("admin.recipes"))

    recipes_to_process = Recipe.query.filter(Recipe.id.in_(recipe_ids)).all()
    count = len(recipes_to_process)

    if bulk_action == "approve":
        for r in recipes_to_process:
            r.approve(current_user)
        db.session.commit()
        log_admin_action(
            action="bulk_approve_recipes",
            target_type="recipe",
            details=f"Bulk approved {count} recipes: {recipe_ids}",
        )
        flash(f"Successfully approved {count} recipe(s).", "success")

    elif bulk_action == "reject":
        for r in recipes_to_process:
            r.reject(current_user, bulk_reason)
        db.session.commit()
        log_admin_action(
            action="bulk_reject_recipes",
            target_type="recipe",
            details=f"Bulk rejected {count} recipes: {recipe_ids}. Reason: {bulk_reason}",
        )
        flash(f"Successfully rejected {count} recipe(s).", "warning")

    elif bulk_action == "delete":
        for r in recipes_to_process:
            if r.image_url:
                storage_service.delete_image(r.image_url)
            db.session.delete(r)
        db.session.commit()
        log_admin_action(
            action="bulk_delete_recipes",
            target_type="recipe",
            details=f"Bulk deleted {count} recipes: {recipe_ids}",
        )
        flash(f"Successfully deleted {count} recipe(s).", "danger")

    else:
        flash(f"Unknown bulk action '{bulk_action}'.", "danger")

    return redirect(url_for("admin.recipes"))


# ============================================================================
# 3. USER MANAGEMENT & LOCKOUT PROTECTIONS
# ============================================================================


@admin_bp.route("/users")
def users():
    """User management table: search by username/email, filter by role/status."""
    page = request.args.get("page", 1, type=int)
    search_query = request.args.get("q", "").strip()
    role_filter = request.args.get("role", "all").strip().lower()
    status_filter = request.args.get("status", "all").strip().lower()

    query = User.query

    if search_query:
        term = f"%{search_query}%"
        query = query.filter(
            (User.username.ilike(term)) | (User.email.ilike(term))
        )

    if role_filter in ("admin", "user"):
        query = query.filter_by(role=role_filter)

    if status_filter == "active":
        query = query.filter_by(is_active=True)
    elif status_filter == "inactive":
        query = query.filter_by(is_active=False)

    query = query.order_by(User.created_at.desc())
    pagination = query.paginate(page=page, per_page=15, error_out=False)

    return render_template(
        "admin/users.html",
        pagination=pagination,
        users=pagination.items,
        search_query=search_query,
        current_role=role_filter,
        current_status=status_filter,
    )


@admin_bp.route("/users/<int:user_id>/toggle-status", methods=["POST"])
def toggle_user_status(user_id: int):
    """Activate or deactivate a user account with lockout protection."""
    target_user = db.session.get(User, user_id)
    if not target_user:
        abort(404)

    action_label = "deactivate" if target_user.is_active else "activate"
    allowed, err_msg = check_admin_lockout(target_user, action_label)
    if not allowed:
        flash(err_msg, "danger")
        return redirect(request.referrer or url_for("admin.users"))

    target_user.is_active = not target_user.is_active
    db.session.commit()

    action_name = "activate_user" if target_user.is_active else "deactivate_user"
    log_admin_action(
        action=action_name,
        target_type="user",
        target_id=target_user.id,
        details=f"{'Activated' if target_user.is_active else 'Deactivated'} user {target_user.username} ({target_user.email})",
    )

    state_word = "activated" if target_user.is_active else "deactivated"
    flash(f"User '{target_user.username}' has been {state_word}.", "info")
    return redirect(request.referrer or url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/change-role", methods=["POST"])
def change_user_role(user_id: int):
    """Promote or demote user role ('admin' <-> 'user') with lockout protection."""
    target_user = db.session.get(User, user_id)
    if not target_user:
        abort(404)

    new_role = request.form.get("role", "").strip().lower()
    if new_role not in ("admin", "user"):
        flash("Invalid role specified.", "danger")
        return redirect(request.referrer or url_for("admin.users"))

    if new_role != target_user.role:
        # Check lockout protections if demoting an admin
        if target_user.role == "admin" and new_role != "admin":
            allowed, err_msg = check_admin_lockout(target_user, "demote")
            if not allowed:
                flash(err_msg, "danger")
                return redirect(request.referrer or url_for("admin.users"))

        old_role = target_user.role
        target_user.role = new_role
        db.session.commit()

        log_admin_action(
            action="change_user_role",
            target_type="user",
            target_id=target_user.id,
            details=f"Changed role of user {target_user.username} from '{old_role}' to '{new_role}'.",
        )

        flash(
            f"User '{target_user.username}' role changed from {old_role} to {new_role}.",
            "success",
        )

    return redirect(request.referrer or url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/delete", methods=["POST"])
def delete_user(user_id: int):
    """Delete a user account with lockout protection and safe recipe handling.

    Recipe Handling Behavior:
    - 'reassign' (default): Reassigns all recipes authored by the deleted user to the
      currently acting administrator to preserve valuable culinary content in the platform.
    - 'delete': Permanently deletes all recipes authored by the user along with uploaded images.
    """
    target_user = db.session.get(User, user_id)
    if not target_user:
        abort(404)

    allowed, err_msg = check_admin_lockout(target_user, "delete")
    if not allowed:
        flash(err_msg, "danger")
        return redirect(request.referrer or url_for("admin.users"))

    recipe_handling = (
        request.form.get("recipe_handling", "reassign").strip().lower()
    )
    user_name = target_user.username
    user_email = target_user.email
    target_user_id = target_user.id

    recipes_authored = Recipe.query.filter_by(author_id=target_user.id).all()
    recipe_count = len(recipes_authored)

    if recipe_handling == "delete":
        # Delete recipes and their photos
        for r in recipes_authored:
            if r.image_url:
                storage_service.delete_image(r.image_url)
            db.session.delete(r)
        db.session.flush()
        handling_note = f"Deleted {recipe_count} recipe(s)."
    else:
        # Default: Reassign recipes to current administrator
        for r in recipes_authored:
            r.author_id = current_user.id
            r.author = current_user
        db.session.flush()
        handling_note = f"Reassigned {recipe_count} recipe(s) to admin '{current_user.username}'."

    # Clear reviewed_by references if target user reviewed recipes
    Recipe.query.filter_by(reviewed_by=target_user_id).update({"reviewed_by": None})
    db.session.flush()

    # Delete the user (cascades remove cookbooks, comments, ratings)
    db.session.delete(target_user)
    db.session.commit()

    log_admin_action(
        action="delete_user",
        target_type="user",
        target_id=target_user_id,
        details=f"Deleted user '{user_name}' ({user_email}). Recipe handling: {handling_note}",
    )

    flash(
        f"User '{user_name}' has been deleted. {handling_note}",
        "warning",
    )
    return redirect(url_for("admin.users"))


@admin_bp.route("/users/<int:user_id>/recipes")
def user_recipes(user_id: int):
    """View all recipes authored by a specific user from an administrative standpoint."""
    target_user = db.session.get(User, user_id)
    if not target_user:
        abort(404)

    user_recipes_list = (
        Recipe.query.filter_by(author_id=target_user.id)
        .order_by(Recipe.created_at.desc())
        .all()
    )

    return render_template(
        "admin/user_recipes.html",
        target_user=target_user,
        recipes=user_recipes_list,
    )


# ============================================================================
# 4. AUDIT LOG (LATEST 50 ENTRIES)
# ============================================================================


@admin_bp.route("/audit-log")
def audit_log():
    """Display the latest 50 administrative action entries."""
    action_filter = request.args.get("action", "").strip()

    query = AdminAction.query.join(User, AdminAction.admin_id == User.id)

    if action_filter:
        query = query.filter(AdminAction.action.ilike(f"%{action_filter}%"))

    # Display latest 50 entries
    entries = (
        query.order_by(AdminAction.created_at.desc()).limit(50).all()
    )

    return render_template(
        "admin/audit_log.html",
        entries=entries,
        action_filter=action_filter,
    )

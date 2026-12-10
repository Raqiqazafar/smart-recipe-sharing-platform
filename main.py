from datetime import datetime, timezone
from flask import Blueprint, render_template, jsonify, current_app, abort
from flask_login import login_required, current_user
from sqlalchemy import text, func
from app import db
from app.models import Recipe, User, Cookbook, Ingredient, Rating, attach_rating_stats
from app.decorators import role_required, admin_required

main_bp = Blueprint("main", __name__)


@main_bp.route("/")
def index():
    """Platform landing page displaying platform statistics and featured recipes."""
    stats = {
        "recipes_count": Recipe.query.filter_by(status="approved").count(),
        "pending_recipes_count": Recipe.query.filter_by(status="pending").count(),
        "users_count": User.query.filter_by(is_active=True).count(),
        "cookbooks_count": Cookbook.query.count(),
        "ingredients_count": Ingredient.query.count(),
    }

    recent_recipes = (
        Recipe.query.filter_by(status="approved")
        .order_by(Recipe.created_at.desc())
        .limit(6)
        .all()
    )
    attach_rating_stats(recent_recipes)

    # Hero slider: best-rated approved recipes that have a photo (max 5)
    slider_pool = (
        Recipe.query.filter_by(status="approved")
        .filter(Recipe.image_url.isnot(None), Recipe.image_url != "")
        .order_by(Recipe.created_at.desc())
        .limit(12)
        .all()
    )
    attach_rating_stats(slider_pool)
    slider_recipes = sorted(
        slider_pool, key=lambda r: r.average_rating or 0, reverse=True
    )[:5]

    return render_template(
        "index.html",
        stats=stats,
        recent_recipes=recent_recipes,
        slider_recipes=slider_recipes,
    )


@main_bp.route("/health")
def health_check():
    """Health check endpoint verifying application runtime and database connectivity.

    Supports Azure SQL Serverless waking/ping check.
    """
    db_status = "healthy"
    status_code = 200

    try:
        # Executes ping check on DB
        db.session.execute(text("SELECT 1"))
    except Exception as exc:
        db_status = f"unhealthy: {str(exc)}"
        status_code = 503

    payload = {
        "status": "healthy" if status_code == 200 else "degraded",
        "database": db_status,
        "app_name": current_app.config.get("APP_NAME", "Smart Recipe & Cookbook Platform"),
        "version": current_app.config.get("APP_VERSION", "1.0.0"),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }

    return jsonify(payload), status_code


@main_bp.route("/admin/status")
@admin_required
def admin_status():
    """Administrative status placeholder endpoint protected by @admin_required decorator."""
    moderation_queue = Recipe.query.filter_by(status="pending").count()
    total_users = User.query.count()
    inactive_users = User.query.filter_by(is_active=False).count()

    return jsonify(
        {
            "admin_access": "granted",
            "moderation_queue": moderation_queue,
            "total_users": total_users,
            "inactive_users": inactive_users,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
    )


@main_bp.route("/profile")
@login_required
def profile():
    """Current authenticated user's profile with personal stats and approved recipes."""
    return user_profile(current_user.username)


@main_bp.route("/profile/<username>")
def user_profile(username: str):
    """User profile page showing account info, approved recipes, saved count, and basic stats."""
    user = User.query.filter_by(username=username).first()
    if not user:
        abort(404)

    is_self = current_user.is_authenticated and current_user.id == user.id

    # Approved recipes query
    approved_recipes = (
        Recipe.query.filter_by(author_id=user.id, status="approved")
        .order_by(Recipe.created_at.desc())
        .all()
    )

    # Basic stats
    stats = {
        "total_submitted": user.recipes.count(),
        "total_approved": user.approved_recipes_count,
        "saved_count": user.saved_recipes_count,
        "pending_count": user.pending_recipes_count if is_self or (current_user.is_authenticated and current_user.is_admin) else None,
        "rejected_count": user.rejected_recipes_count if is_self or (current_user.is_authenticated and current_user.is_admin) else None,
    }

    # Calculate average rating across this user's approved recipes
    avg_recipe_rating = (
        db.session.query(func.avg(Rating.score))
        .join(Recipe, Rating.recipe_id == Recipe.id)
        .filter(Recipe.author_id == user.id, Recipe.status == "approved")
        .scalar()
    )
    stats["avg_rating"] = round(float(avg_recipe_rating), 1) if avg_recipe_rating else 0.0

    return render_template(
        "auth/profile.html",
        profile_user=user,
        approved_recipes=approved_recipes,
        stats=stats,
        is_self=is_self,
    )

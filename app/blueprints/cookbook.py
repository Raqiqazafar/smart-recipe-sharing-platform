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
from sqlalchemy import func
from app import db
from app.models import Recipe, Cookbook, CookbookItem, Rating
from app.forms import CATEGORY_CHOICES, DIFFICULTY_CHOICES, CUISINE_CHOICES

cookbook_bp = Blueprint("cookbook", __name__)


def _is_ajax_request() -> bool:
    """Check if request was dispatched via AJAX / fetch API."""
    return (
        request.headers.get("X-Requested-With") == "XMLHttpRequest"
        or "application/json" in request.headers.get("Accept", "")
        or request.content_type == "application/json"
    )


@cookbook_bp.route("/")
@cookbook_bp.route("/my-cookbook")
@login_required
def my_cookbook():
    """Display user's personal digital cookbook with search and filtering inside collection."""
    page = request.args.get("page", 1, type=int)
    search_query = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip().lower()
    cuisine = request.args.get("cuisine", "").strip()
    difficulty = request.args.get("difficulty", "").strip().lower()
    max_time = request.args.get("max_time", type=int)
    sort_by = request.args.get("sort", "recent").strip().lower()

    # Base query: all recipes saved across user's cookbooks
    query = (
        Recipe.query.join(CookbookItem, Recipe.id == CookbookItem.recipe_id)
        .join(Cookbook, CookbookItem.cookbook_id == Cookbook.id)
        .filter(Cookbook.user_id == current_user.id)
    )

    # Search within saved collection
    if search_query:
        search_filter = f"%{search_query}%"
        query = query.filter(
            (Recipe.title.ilike(search_filter))
            | (Recipe.description.ilike(search_filter))
        )

    # Filter within collection
    if category and category != "all":
        query = query.filter(Recipe.category.ilike(category))

    if cuisine and cuisine != "all":
        query = query.filter(Recipe.cuisine.ilike(cuisine))

    if difficulty and difficulty != "all":
        query = query.filter(Recipe.difficulty.ilike(difficulty))

    if max_time and max_time > 0:
        query = query.filter(
            (func.coalesce(Recipe.prep_time_minutes, 0) + func.coalesce(Recipe.cook_time_minutes, 0)) <= max_time
        )

    # Sorting
    if sort_by == "title":
        query = query.order_by(Recipe.title.asc())
    elif sort_by == "top_rated":
        rating_subq = (
            db.session.query(
                Rating.recipe_id,
                func.avg(Rating.score).label("avg_score")
            )
            .group_by(Rating.recipe_id)
            .subquery()
        )
        query = query.outerjoin(rating_subq, Recipe.id == rating_subq.c.recipe_id).order_by(
            func.coalesce(rating_subq.c.avg_score, 0.0).desc(),
            CookbookItem.added_at.desc(),
        )
    else:
        # Default: newest saved first
        query = query.order_by(CookbookItem.added_at.desc())

    pagination = query.paginate(page=page, per_page=12, error_out=False)

    return render_template(
        "cookbook/my_cookbook.html",
        pagination=pagination,
        recipes=pagination.items,
        search_query=search_query,
        current_category=category,
        current_cuisine=cuisine,
        current_difficulty=difficulty,
        current_max_time=max_time,
        current_sort=sort_by,
        categories=CATEGORY_CHOICES,
        difficulties=DIFFICULTY_CHOICES,
        cuisines=CUISINE_CHOICES,
        total_saved_count=current_user.saved_recipes_count,
    )


@cookbook_bp.route("/toggle/<int:recipe_id>", methods=["POST"])
@login_required
def toggle_save(recipe_id: int):
    """Save or unsave a recipe to personal cookbook via AJAX with CSRF protection."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        if _is_ajax_request():
            return jsonify({"success": False, "error": "Recipe not found."}), 404
        abort(404)

    # Unapproved recipes can only be saved if authored by current user or admin
    if recipe.status != "approved" and recipe.author_id != current_user.id and not current_user.is_admin:
        if _is_ajax_request():
            return jsonify({"success": False, "error": "Cannot save unapproved recipe."}), 403
        abort(403)

    cookbook = current_user.get_or_create_default_cookbook()
    existing_item = CookbookItem.query.filter_by(
        cookbook_id=cookbook.id, recipe_id=recipe.id
    ).first()

    if existing_item:
        # Unsave / Remove
        db.session.delete(existing_item)
        db.session.commit()
        saved = False
        message = f"Removed '{recipe.title}' from your cookbook."
    else:
        # Save / Add
        new_item = CookbookItem(cookbook_id=cookbook.id, recipe_id=recipe.id)
        db.session.add(new_item)
        db.session.commit()
        saved = True
        message = f"Saved '{recipe.title}' to your cookbook!"

    if _is_ajax_request():
        return jsonify(
            {
                "success": True,
                "saved": saved,
                "action": "saved" if saved else "removed",
                "message": message,
                "saved_count": current_user.saved_recipes_count,
                "recipe_id": recipe.id,
            }
        )

    flash(message, "success" if saved else "info")
    return redirect(request.referrer or url_for("recipes.detail", recipe_id=recipe.id))


@cookbook_bp.route("/remove/<int:recipe_id>", methods=["POST"])
@login_required
def remove_from_cookbook(recipe_id: int):
    """Explicitly remove recipe from user's cookbook."""
    cookbook = current_user.get_or_create_default_cookbook()
    item = CookbookItem.query.filter_by(cookbook_id=cookbook.id, recipe_id=recipe_id).first()

    if item:
        db.session.delete(item)
        db.session.commit()
        message = "Recipe removed from your cookbook."
    else:
        message = "Recipe was not in your cookbook."

    if _is_ajax_request():
        return jsonify(
            {
                "success": True,
                "saved": False,
                "action": "removed",
                "message": message,
                "saved_count": current_user.saved_recipes_count,
                "recipe_id": recipe_id,
            }
        )

    flash(message, "info")
    return redirect(request.referrer or url_for("cookbook.my_cookbook"))

from flask import (
    Blueprint,
    render_template,
    redirect,
    url_for,
    flash,
    request,
    jsonify,
    abort,
    current_app,
)
from flask_login import login_required, current_user
from sqlalchemy import func
from app import db
from app.models import Recipe, Ingredient, RecipeIngredient, Rating, Comment, attach_rating_stats
from app.forms import RecipeForm, CATEGORY_CHOICES, DIFFICULTY_CHOICES, CUISINE_CHOICES, RatingForm, CommentForm
from app.services.blob_storage import storage_service
from app.services.search import smart_ingredient_search

recipes_bp = Blueprint("recipes", __name__)


def _extract_ingredient_rows(form_data):
    """Extract dynamic ingredient rows from multi-value form submission."""
    # Check both array syntax and non-bracket syntax
    names = form_data.getlist("ingredient_name[]") or form_data.getlist("ingredient_name")
    quantities = form_data.getlist("ingredient_quantity[]") or form_data.getlist("ingredient_quantity")
    units = form_data.getlist("ingredient_unit[]") or form_data.getlist("ingredient_unit")
    notes = form_data.getlist("ingredient_notes[]") or form_data.getlist("ingredient_notes")

    rows = []
    count = max(len(names), len(quantities), len(units), len(notes))
    for i in range(count):
        name = names[i].strip() if i < len(names) else ""
        if not name:
            continue

        raw_qty = quantities[i].strip() if i < len(quantities) else ""
        qty = None
        if raw_qty:
            try:
                qty = float(raw_qty)
            except ValueError:
                qty = None

        unit = units[i].strip() if i < len(units) else ""
        note = notes[i].strip() if i < len(notes) else ""

        rows.append({
            "name": name,
            "quantity": qty,
            "unit": unit,
            "notes": note,
        })
    return rows


@recipes_bp.route("/")
@recipes_bp.route("/browse")
def browse():
    """Public recipe browsing with pagination, filters, and sorting.

    Strict security requirement: Never show unapproved recipes on public pages.
    """
    page = request.args.get("page", 1, type=int)
    category = request.args.get("category", "").strip().lower()
    cuisine = request.args.get("cuisine", "").strip()
    difficulty = request.args.get("difficulty", "").strip().lower()
    max_time = request.args.get("max_time", type=int)
    sort_by = request.args.get("sort", "newest").strip().lower()

    # Query ONLY approved recipes
    query = Recipe.query.filter(Recipe.status == "approved")

    # Apply category filter
    if category and category != "all":
        query = query.filter(Recipe.category.ilike(category))

    # Apply cuisine filter
    if cuisine and cuisine != "all":
        query = query.filter(Recipe.cuisine.ilike(cuisine))

    # Apply difficulty filter
    if difficulty and difficulty != "all":
        query = query.filter(Recipe.difficulty.ilike(difficulty))

    # Apply total time filter (prep_time + cook_time <= max_time)
    if max_time and max_time > 0:
        query = query.filter(
            (func.coalesce(Recipe.prep_time_minutes, 0) + func.coalesce(Recipe.cook_time_minutes, 0)) <= max_time
        )

    # Apply sorting
    if sort_by == "top_rated":
        # Left outer join with ratings to sort by average score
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
            Recipe.created_at.desc(),
        )
    else:
        # Default newest first
        query = query.order_by(Recipe.created_at.desc())

    pagination = query.paginate(page=page, per_page=12, error_out=False)
    attach_rating_stats(pagination.items)

    return render_template(
        "recipes/browse.html",
        pagination=pagination,
        recipes=pagination.items,
        current_category=category,
        current_cuisine=cuisine,
        current_difficulty=difficulty,
        current_max_time=max_time,
        current_sort=sort_by,
        categories=CATEGORY_CHOICES,
        difficulties=DIFFICULTY_CHOICES,
        cuisines=CUISINE_CHOICES,
    )


@recipes_bp.route("/search")
def search():
    """Smart Ingredient Search endpoint.

    Ranks approved recipes by match percentage and displays matched and missing ingredients.
    """
    ingredients_query = request.args.get("ingredients", "").strip()
    title_query = request.args.get("q", "").strip()
    category = request.args.get("category", "").strip()
    cuisine = request.args.get("cuisine", "").strip()
    difficulty = request.args.get("difficulty", "").strip()
    max_time = request.args.get("max_time", type=int)

    results = []
    has_searched = bool(ingredients_query or title_query or category or cuisine or difficulty or max_time)

    if has_searched:
        results = smart_ingredient_search(
            available_ingredients=ingredients_query,
            text_query=title_query,
            category=category if category != "all" else None,
            cuisine=cuisine if cuisine != "all" else None,
            difficulty=difficulty if difficulty != "all" else None,
            max_time=max_time,
        )

    return render_template(
        "recipes/search.html",
        results=results,
        ingredients_query=ingredients_query,
        title_query=title_query,
        current_category=category,
        current_cuisine=cuisine,
        current_difficulty=difficulty,
        current_max_time=max_time,
        has_searched=has_searched,
        categories=CATEGORY_CHOICES,
        cuisines=CUISINE_CHOICES,
        difficulties=DIFFICULTY_CHOICES,
    )


@recipes_bp.route("/create", methods=["GET", "POST"])
@login_required
def create():
    """Submit a new recipe.

    Security requirement: New recipes are always saved with status = 'pending'.
    """
    form = RecipeForm()

    if form.validate_on_submit():
        # Handle optional image upload
        image_url = None
        if form.image.data and form.image.data.filename:
            try:
                image_url = storage_service.upload_image(form.image.data)
            except ValueError as val_err:
                flash(f"Image upload error: {val_err}", "danger")
                return render_template("recipes/form.html", form=form, is_edit=False, existing_ingredients=[])
            except Exception as exc:
                current_app.logger.error(f"Image upload exception: {exc}")
                flash("An unexpected error occurred during image upload.", "danger")
                return render_template("recipes/form.html", form=form, is_edit=False, existing_ingredients=[])

        # Create Recipe instance with status='pending'
        recipe = Recipe(
            title=form.title.data.strip(),
            description=form.description.data.strip() if form.description.data else None,
            category=form.category.data,
            cuisine=form.cuisine.data if form.cuisine.data else None,
            difficulty=form.difficulty.data,
            prep_time_minutes=form.prep_time_minutes.data,
            cook_time_minutes=form.cook_time_minutes.data,
            servings=form.servings.data,
            instructions=form.instructions.data.strip(),
            image_url=image_url,
            status="pending",  # Security requirement: status default 'pending'
            author_id=current_user.id,
        )

        db.session.add(recipe)
        db.session.flush()  # Obtain recipe.id

        # Associate ingredients
        ingredient_rows = _extract_ingredient_rows(request.form)
        for row in ingredient_rows:
            raw_name = row["name"].strip()
            # Lookup or create ingredient
            ing = Ingredient.query.filter(Ingredient.name.ilike(raw_name)).first()
            if not ing:
                ing = Ingredient(name=raw_name)
                db.session.add(ing)
                db.session.flush()

            ri = RecipeIngredient(
                recipe_id=recipe.id,
                ingredient_id=ing.id,
                quantity=row["quantity"],
                unit=row["unit"],
                notes=row["notes"],
            )
            db.session.add(ri)

        db.session.commit()
        flash(
            "Your recipe has been successfully submitted and is pending moderation review.",
            "success",
        )
        return redirect(url_for("recipes.detail", recipe_id=recipe.id))

    return render_template("recipes/form.html", form=form, is_edit=False, existing_ingredients=[])


@recipes_bp.route("/<int:recipe_id>")
def detail(recipe_id: int):
    """View recipe details.

    Unapproved recipes can only be viewed by their author or an administrator.
    """
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    # Security check for pending or rejected recipes
    if recipe.status != "approved":
        is_author = current_user.is_authenticated and current_user.id == recipe.author_id
        is_admin = current_user.is_authenticated and current_user.is_admin
        if not (is_author or is_admin):
            abort(404)

    # Calculate ratings count and average
    avg_rating = recipe.average_rating
    total_ratings = recipe.total_ratings

    user_rating = None
    user_saved = False
    if current_user.is_authenticated:
        user_rating = recipe.user_rating_score(current_user)
        user_saved = recipe.is_saved_by(current_user)

    comment_form = CommentForm()

    # Eagerly load comments in reverse chronological order
    comments = recipe.comments.order_by(Comment.created_at.desc()).all()

    return render_template(
        "recipes/detail.html",
        recipe=recipe,
        avg_rating=avg_rating,
        total_ratings=total_ratings,
        user_rating=user_rating,
        user_saved=user_saved,
        comment_form=comment_form,
        comments=comments,
    )


@recipes_bp.route("/<int:recipe_id>/rate", methods=["POST"])
@login_required
def rate_recipe(recipe_id: int):
    """Rate a recipe (1-5 stars). Updates existing rating if user has already rated."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"success": False, "error": "Recipe not found."}), 404
        abort(404)

    # Parse rating score from form or JSON
    score = None
    if request.is_json:
        data = request.get_json() or {}
        score = data.get("score")
    else:
        score = request.form.get("score")

    try:
        score = int(score)
    except (TypeError, ValueError):
        score = None

    if score is None or score < 1 or score > 5:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"success": False, "error": "Invalid rating score. Must be between 1 and 5."}), 400
        flash("Invalid rating score. Please select between 1 and 5 stars.", "danger")
        return redirect(url_for("recipes.detail", recipe_id=recipe.id))

    existing_rating = Rating.query.filter_by(
        recipe_id=recipe.id, user_id=current_user.id
    ).first()

    if existing_rating:
        existing_rating.score = score
        from datetime import datetime, timezone
        existing_rating.updated_at = datetime.now(timezone.utc)
        message = f"Your rating was updated to {score} star{'s' if score > 1 else ''}!"
    else:
        new_rating = Rating(
            recipe_id=recipe.id,
            user_id=current_user.id,
            score=score,
        )
        db.session.add(new_rating)
        message = f"Thanks for rating this recipe {score} star{'s' if score > 1 else ''}!"

    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify(
            {
                "success": True,
                "score": score,
                "average_rating": recipe.average_rating,
                "total_ratings": recipe.total_ratings,
                "message": message,
            }
        )

    flash(message, "success")
    return redirect(url_for("recipes.detail", recipe_id=recipe.id))


@recipes_bp.route("/<int:recipe_id>/comments", methods=["POST"])
@login_required
def add_comment(recipe_id: int):
    """Post a comment on a recipe."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"success": False, "error": "Recipe not found."}), 404
        abort(404)

    content = None
    if request.is_json:
        data = request.get_json() or {}
        content = data.get("content", "").strip()
    else:
        content = request.form.get("content", "").strip()

    if not content or len(content) < 2 or len(content) > 2000:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"success": False, "error": "Comment must be between 2 and 2000 characters."}), 400
        flash("Comment must be between 2 and 2000 characters.", "danger")
        return redirect(url_for("recipes.detail", recipe_id=recipe.id))

    comment = Comment(
        recipe_id=recipe.id,
        user_id=current_user.id,
        content=content,
    )
    db.session.add(comment)
    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify(
            {
                "success": True,
                "comment_id": comment.id,
                "author": current_user.username,
                "content": comment.content,
                "created_at": comment.created_at.strftime("%b %d, %Y"),
                "message": "Your comment was posted successfully!",
            }
        )

    flash("Your comment was posted successfully!", "success")
    return redirect(url_for("recipes.detail", recipe_id=recipe.id))


@recipes_bp.route("/comments/<int:comment_id>/delete", methods=["POST"])
@login_required
def delete_comment(comment_id: int):
    """Delete a comment (only author or administrator can delete)."""
    comment = db.session.get(Comment, comment_id)
    if not comment:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"success": False, "error": "Comment not found."}), 404
        abort(404)

    if comment.user_id != current_user.id and not current_user.is_admin:
        if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
            return jsonify({"success": False, "error": "Unauthorized."}), 403
        abort(403)

    recipe_id = comment.recipe_id
    db.session.delete(comment)
    db.session.commit()

    if request.headers.get("X-Requested-With") == "XMLHttpRequest" or request.is_json:
        return jsonify({"success": True, "message": "Comment deleted successfully."})

    flash("Comment has been deleted.", "info")
    return redirect(url_for("recipes.detail", recipe_id=recipe_id))


@recipes_bp.route("/my-recipes")
@login_required
def my_recipes():
    """My Recipes Dashboard: author sees all their recipes with clear status badges.

    Badges:
    - Pending = warning (yellow)
    - Approved = success (green)
    - Rejected = danger (red) + displays admin rejection_reason.
    """
    status_filter = request.args.get("status", "all").strip().lower()

    query = Recipe.query.filter_by(author_id=current_user.id)

    if status_filter in ("approved", "pending", "rejected"):
        query = query.filter_by(status=status_filter)

    recipes = query.order_by(Recipe.created_at.desc()).all()

    # Calculate summary statistics
    stats = {
        "total": current_user.recipes.count(),
        "approved": current_user.approved_recipes_count,
        "pending": current_user.pending_recipes_count,
        "rejected": current_user.rejected_recipes_count,
    }

    return render_template(
        "recipes/my_recipes.html",
        recipes=recipes,
        stats=stats,
        current_status=status_filter,
    )


@recipes_bp.route("/<int:recipe_id>/edit", methods=["GET", "POST"])
@login_required
def edit(recipe_id: int):
    """Edit an existing recipe.

    Security requirements:
    - Users can edit only their own recipes (unless admin).
    - Editing an approved recipe resets its status to 'pending'.
    """
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    # Permission check
    if recipe.author_id != current_user.id and not current_user.is_admin:
        abort(403)

    form = RecipeForm(obj=recipe)

    if form.validate_on_submit():
        # Handle optional new image upload
        if form.image.data and form.image.data.filename:
            try:
                new_image_url = storage_service.upload_image(form.image.data)
                # Remove previous image if it was replaced
                if recipe.image_url:
                    storage_service.delete_image(recipe.image_url)
                recipe.image_url = new_image_url
            except ValueError as val_err:
                flash(f"Image upload error: {val_err}", "danger")
                existing_ings = [
                    {
                        "name": ri.ingredient.name if ri.ingredient else "",
                        "quantity": ri.quantity,
                        "unit": ri.unit or "",
                        "notes": ri.notes or "",
                    }
                    for ri in recipe.ingredients
                ]
                return render_template(
                    "recipes/form.html",
                    form=form,
                    is_edit=True,
                    recipe=recipe,
                    existing_ingredients=existing_ings,
                )

        recipe.title = form.title.data.strip()
        recipe.description = form.description.data.strip() if form.description.data else None
        recipe.category = form.category.data
        recipe.cuisine = form.cuisine.data if form.cuisine.data else None
        recipe.difficulty = form.difficulty.data
        recipe.prep_time_minutes = form.prep_time_minutes.data
        recipe.cook_time_minutes = form.cook_time_minutes.data
        recipe.servings = form.servings.data
        recipe.instructions = form.instructions.data.strip()

        # Security requirement: Editing an approved recipe resets its status to 'pending'
        if recipe.status == "approved":
            recipe.status = "pending"
            recipe.reviewed_by = None
            recipe.reviewed_at = None
            recipe.rejection_reason = None
            flash_msg = "Recipe updated and submitted for re-moderation approval."
        else:
            flash_msg = "Recipe updated successfully."

        # Replace ingredients
        RecipeIngredient.query.filter_by(recipe_id=recipe.id).delete()

        ingredient_rows = _extract_ingredient_rows(request.form)
        for row in ingredient_rows:
            raw_name = row["name"].strip()
            ing = Ingredient.query.filter(Ingredient.name.ilike(raw_name)).first()
            if not ing:
                ing = Ingredient(name=raw_name)
                db.session.add(ing)
                db.session.flush()

            ri = RecipeIngredient(
                recipe_id=recipe.id,
                ingredient_id=ing.id,
                quantity=row["quantity"],
                unit=row["unit"],
                notes=row["notes"],
            )
            db.session.add(ri)

        db.session.commit()
        flash(flash_msg, "success")
        return redirect(url_for("recipes.detail", recipe_id=recipe.id))

    # Existing ingredients for form pre-population
    existing_ingredients = [
        {
            "name": ri.ingredient.name if ri.ingredient else "",
            "quantity": ri.quantity if ri.quantity is not None else "",
            "unit": ri.unit or "",
            "notes": ri.notes or "",
        }
        for ri in recipe.ingredients
    ]

    return render_template(
        "recipes/form.html",
        form=form,
        is_edit=True,
        recipe=recipe,
        existing_ingredients=existing_ingredients,
    )


@recipes_bp.route("/<int:recipe_id>/delete", methods=["POST"])
@login_required
def delete(recipe_id: int):
    """Delete a recipe.

    Security requirement: Users can delete only their own recipes (unless admin).
    """
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    if recipe.author_id != current_user.id and not current_user.is_admin:
        abort(403)

    # Delete attached image from blob storage / local disk
    if recipe.image_url:
        storage_service.delete_image(recipe.image_url)

    db.session.delete(recipe)
    db.session.commit()

    flash("Recipe has been permanently deleted.", "info")
    return redirect(url_for("recipes.browse"))


@recipes_bp.route("/<int:recipe_id>/print")
def print_view(recipe_id: int):
    """Print-friendly view of recipe without navigation headers or interactive elements."""
    recipe = db.session.get(Recipe, recipe_id)
    if not recipe:
        abort(404)

    # Security check for unapproved recipes
    if recipe.status != "approved":
        is_author = current_user.is_authenticated and current_user.id == recipe.author_id
        is_admin = current_user.is_authenticated and current_user.is_admin
        if not (is_author or is_admin):
            abort(404)

    return render_template("recipes/print.html", recipe=recipe)

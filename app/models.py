from datetime import datetime, timezone
from typing import Optional, List
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from sqlalchemy import (
    Index,
    UniqueConstraint,
    CheckConstraint,
    func,
)
from app import db


def utc_now() -> datetime:
    """Helper to return current UTC datetime."""
    return datetime.now(timezone.utc)


class User(UserMixin, db.Model):
    """User account model for authentication and role-based access control."""

    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(64), unique=True, index=True, nullable=False)
    email = db.Column(db.String(120), unique=True, index=True, nullable=False)
    password_hash = db.Column(db.String(256), nullable=False)
    role = db.Column(db.String(20), default="user", nullable=False)
    is_active = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    last_login_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Relationships
    recipes = db.relationship(
        "Recipe",
        foreign_keys="Recipe.author_id",
        back_populates="author",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    reviewed_recipes = db.relationship(
        "Recipe",
        foreign_keys="Recipe.reviewed_by",
        back_populates="reviewer",
        lazy="dynamic",
    )
    cookbooks = db.relationship(
        "Cookbook",
        back_populates="owner",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    comments = db.relationship(
        "Comment",
        back_populates="author",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    ratings = db.relationship(
        "Rating",
        back_populates="user",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )
    admin_actions = db.relationship(
        "AdminAction",
        back_populates="admin",
        lazy="dynamic",
        cascade="all, delete-orphan",
    )

    def set_password(self, password: str) -> None:
        """Hash and set user password using Werkzeug."""
        self.password_hash = generate_password_hash(password)

    def check_password(self, password: str) -> bool:
        """Verify user password against stored hash."""
        return check_password_hash(self.password_hash, password)

    def has_role(self, *roles: str) -> bool:
        """Check if user role is in the specified roles."""
        return self.role in roles

    @property
    def is_admin(self) -> bool:
        """Convenience property for admin check."""
        return self.role == "admin"

    def get_or_create_default_cookbook(self) -> "Cookbook":
        """Get or initialize the user's primary saved recipes collection."""
        cb = self.cookbooks.first()
        if not cb:
            cb = Cookbook(
                user_id=self.id,
                title="My Saved Recipes",
                description="Personal collection of favorite and saved recipes.",
                is_public=False,
            )
            db.session.add(cb)
            db.session.flush()
        return cb

    def has_saved_recipe(self, recipe_id: int) -> bool:
        """Check if user has saved a recipe in their cookbook."""
        return (
            db.session.query(CookbookItem)
            .join(Cookbook)
            .filter(Cookbook.user_id == self.id, CookbookItem.recipe_id == recipe_id)
            .first()
            is not None
        )

    @property
    def saved_recipes_count(self) -> int:
        """Total count of unique recipes saved across user's cookbooks."""
        return (
            db.session.query(CookbookItem.recipe_id)
            .join(Cookbook)
            .filter(Cookbook.user_id == self.id)
            .distinct()
            .count()
        )

    @property
    def approved_recipes_count(self) -> int:
        """Count of approved recipes authored by user."""
        return self.recipes.filter_by(status="approved").count()

    @property
    def pending_recipes_count(self) -> int:
        """Count of pending moderation recipes authored by user."""
        return self.recipes.filter_by(status="pending").count()

    @property
    def rejected_recipes_count(self) -> int:
        """Count of rejected recipes authored by user."""
        return self.recipes.filter_by(status="rejected").count()

    def get_user_rating(self, recipe_id: int) -> Optional[int]:
        """Get the user's rating score for a recipe, if any."""
        r = Rating.query.filter_by(recipe_id=recipe_id, user_id=self.id).first()
        return r.score if r else None

    def __repr__(self) -> str:
        return f"<User id={self.id} username='{self.username}' role='{self.role}'>"


class Recipe(db.Model):
    """Recipe model with approval workflow and moderation attributes."""

    __tablename__ = "recipes"

    id = db.Column(db.Integer, primary_key=True)
    title = db.Column(db.String(150), nullable=False)
    description = db.Column(db.Text, nullable=True)
    instructions = db.Column(db.Text, nullable=False)
    prep_time_minutes = db.Column(db.Integer, nullable=True)
    cook_time_minutes = db.Column(db.Integer, nullable=True)
    servings = db.Column(db.Integer, nullable=True)
    difficulty = db.Column(db.String(20), default="medium", nullable=False)
    cuisine = db.Column(db.String(50), nullable=True, index=True)
    image_url = db.Column(db.String(500), nullable=True)

    # Category and Status with required indexes
    category = db.Column(db.String(50), nullable=False)
    status = db.Column(db.String(20), default="pending", nullable=False)

    # Moderation attributes
    rejection_reason = db.Column(db.Text, nullable=True)
    reviewed_by = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=True)
    reviewed_at = db.Column(db.DateTime(timezone=True), nullable=True)

    # Ownership and Timestamps
    author_id = db.Column(db.Integer, db.ForeignKey("users.id"), nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    # Explicit indexes requested for recipes table
    __table_args__ = (
        Index("idx_recipes_status", "status"),
        Index("idx_recipes_category", "category"),
    )

    # Relationships
    author = db.relationship(
        "User", foreign_keys=[author_id], back_populates="recipes"
    )
    reviewer = db.relationship(
        "User", foreign_keys=[reviewed_by], back_populates="reviewed_recipes"
    )
    ingredients = db.relationship(
        "RecipeIngredient",
        back_populates="recipe",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    comments = db.relationship(
        "Comment",
        back_populates="recipe",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    ratings = db.relationship(
        "Rating",
        back_populates="recipe",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )
    cookbook_items = db.relationship(
        "CookbookItem",
        back_populates="recipe",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    @property
    def average_rating(self) -> float:
        """Calculate average rating score for this recipe."""
        cached = self.__dict__.get("_rating_cache")
        if cached is not None:
            return cached[0]
        result = (
            db.session.query(func.avg(Rating.score))
            .filter(Rating.recipe_id == self.id)
            .scalar()
        )
        return round(float(result), 1) if result is not None else 0.0

    @property
    def total_ratings(self) -> int:
        """Return total count of ratings for this recipe."""
        cached = self.__dict__.get("_rating_cache")
        if cached is not None:
            return cached[1]
        return self.ratings.count()

    @property
    def total_time_minutes(self) -> int:
        """Return combined preparation and cooking time in minutes."""
        return (self.prep_time_minutes or 0) + (self.cook_time_minutes or 0)

    @property
    def instruction_steps(self) -> List[str]:
        """Split multi-line instructions into discrete ordered steps."""
        if not self.instructions:
            return []
        steps = []
        for line in self.instructions.splitlines():
            line_str = line.strip()
            if line_str:
                # Strip leading numbers like '1.', 'Step 1:', etc. if present for clean presentation
                import re
                cleaned = re.sub(r"^(?:step\s*)?\d+[\.\:\)\-]\s*", "", line_str, flags=re.IGNORECASE)
                steps.append(cleaned if cleaned else line_str)
        return steps

    def is_saved_by(self, user) -> bool:
        """Check if recipe is saved by given user."""
        if not user or not getattr(user, "is_authenticated", False):
            return False
        return user.has_saved_recipe(self.id)

    def user_rating_score(self, user) -> Optional[int]:
        """Get rating score given by user."""
        if not user or not getattr(user, "is_authenticated", False):
            return None
        return user.get_user_rating(self.id)

    def approve(self, admin_user: User) -> None:
        """Approve the recipe."""
        self.status = "approved"
        self.reviewed_by = admin_user.id
        self.reviewed_at = utc_now()
        self.rejection_reason = None

    def reject(self, admin_user: User, reason: str) -> None:
        """Reject the recipe with a specified reason."""
        self.status = "rejected"
        self.reviewed_by = admin_user.id
        self.reviewed_at = utc_now()
        self.rejection_reason = reason

    def __repr__(self) -> str:
        return f"<Recipe id={self.id} title='{self.title}' status='{self.status}'>"


def attach_rating_stats(recipes) -> None:
    """Load average rating + rating count for many recipes in ONE query.

    Avoids the N+1 problem on list pages (browse, search, home).
    The values are cached on each instance for the current request only.
    """
    recipes = list(recipes)
    ids = [r.id for r in recipes]
    if not ids:
        return
    rows = (
        db.session.query(Rating.recipe_id, func.avg(Rating.score), func.count(Rating.id))
        .filter(Rating.recipe_id.in_(ids))
        .group_by(Rating.recipe_id)
        .all()
    )
    stats = {rid: (round(float(avg), 1), int(cnt)) for rid, avg, cnt in rows}
    for r in recipes:
        r.__dict__["_rating_cache"] = stats.get(r.id, (0.0, 0))


class Ingredient(db.Model):
    """Ingredient catalog model."""

    __tablename__ = "ingredients"

    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(100), unique=True, nullable=False)
    category = db.Column(db.String(50), nullable=True)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)

    __table_args__ = (
        Index("idx_ingredients_name", "name"),
    )

    # Relationships
    recipe_associations = db.relationship(
        "RecipeIngredient",
        back_populates="ingredient",
        cascade="all, delete-orphan",
        lazy="dynamic",
    )

    def __repr__(self) -> str:
        return f"<Ingredient id={self.id} name='{self.name}'>"


class RecipeIngredient(db.Model):
    """Association model connecting recipes to ingredients with quantity and units."""

    __tablename__ = "recipe_ingredients"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(
        db.Integer, db.ForeignKey("recipes.id"), nullable=False
    )
    ingredient_id = db.Column(
        db.Integer, db.ForeignKey("ingredients.id"), nullable=False
    )
    quantity = db.Column(db.Float, nullable=True)
    unit = db.Column(db.String(30), nullable=True)
    notes = db.Column(db.String(200), nullable=True)

    # Explicit index requested on recipe_id
    __table_args__ = (
        Index("idx_recipe_ingredients_recipe_id", "recipe_id"),
    )

    # Relationships
    recipe = db.relationship("Recipe", back_populates="ingredients")
    ingredient = db.relationship("Ingredient", back_populates="recipe_associations")

    def __repr__(self) -> str:
        return (
            f"<RecipeIngredient recipe_id={self.recipe_id} "
            f"ingredient_id={self.ingredient_id} qty='{self.quantity} {self.unit}'>"
        )


class Cookbook(db.Model):
    """User-created cookbook collections for grouping recipes."""

    __tablename__ = "cookbooks"

    id = db.Column(db.Integer, primary_key=True)
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), index=True, nullable=False
    )
    title = db.Column(db.String(120), nullable=False)
    description = db.Column(db.Text, nullable=True)
    is_public = db.Column(db.Boolean, default=True, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    # Relationships
    owner = db.relationship("User", back_populates="cookbooks")
    items = db.relationship(
        "CookbookItem",
        back_populates="cookbook",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    def __repr__(self) -> str:
        return f"<Cookbook id={self.id} title='{self.title}' user_id={self.user_id}>"


class CookbookItem(db.Model):
    """Join model associating recipes with specific cookbooks."""

    __tablename__ = "cookbook_items"

    id = db.Column(db.Integer, primary_key=True)
    cookbook_id = db.Column(
        db.Integer, db.ForeignKey("cookbooks.id"), index=True, nullable=False
    )
    recipe_id = db.Column(
        db.Integer, db.ForeignKey("recipes.id"), index=True, nullable=False
    )
    added_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    notes = db.Column(db.String(255), nullable=True)

    __table_args__ = (
        UniqueConstraint("cookbook_id", "recipe_id", name="uq_cookbook_recipe"),
    )

    # Relationships
    cookbook = db.relationship("Cookbook", back_populates="items")
    recipe = db.relationship("Recipe", back_populates="cookbook_items")

    def __repr__(self) -> str:
        return f"<CookbookItem cookbook_id={self.cookbook_id} recipe_id={self.recipe_id}>"


class Comment(db.Model):
    """User comments on recipes."""

    __tablename__ = "comments"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(
        db.Integer, db.ForeignKey("recipes.id"), index=True, nullable=False
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), index=True, nullable=False
    )
    content = db.Column(db.Text, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    # Relationships
    recipe = db.relationship("Recipe", back_populates="comments")
    author = db.relationship("User", back_populates="comments")

    def __repr__(self) -> str:
        return f"<Comment id={self.id} recipe_id={self.recipe_id} user_id={self.user_id}>"


class Rating(db.Model):
    """User ratings (1-5 stars) for recipes."""

    __tablename__ = "ratings"

    id = db.Column(db.Integer, primary_key=True)
    recipe_id = db.Column(
        db.Integer, db.ForeignKey("recipes.id"), index=True, nullable=False
    )
    user_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), index=True, nullable=False
    )
    score = db.Column(db.Integer, nullable=False)
    created_at = db.Column(db.DateTime(timezone=True), default=utc_now, nullable=False)
    updated_at = db.Column(
        db.DateTime(timezone=True), default=utc_now, onupdate=utc_now, nullable=False
    )

    __table_args__ = (
        UniqueConstraint("recipe_id", "user_id", name="uq_recipe_user_rating"),
        CheckConstraint("score >= 1 AND score <= 5", name="ck_rating_score_range"),
    )

    # Relationships
    recipe = db.relationship("Recipe", back_populates="ratings")
    user = db.relationship("User", back_populates="ratings")

    def __repr__(self) -> str:
        return f"<Rating id={self.id} recipe_id={self.recipe_id} score={self.score}>"


class AdminAction(db.Model):
    """Audit log model recording administrative operations.

    Tracks actions on recipes, users, and system state with timestamps and metadata.
    """

    __tablename__ = "admin_actions"

    id = db.Column(db.Integer, primary_key=True)
    admin_id = db.Column(
        db.Integer, db.ForeignKey("users.id"), index=True, nullable=False
    )
    action = db.Column(db.String(50), nullable=False, index=True)
    target_type = db.Column(db.String(50), nullable=False)  # 'recipe', 'user', 'system'
    target_id = db.Column(db.Integer, nullable=True)
    details = db.Column(db.Text, nullable=True)
    created_at = db.Column(
        db.DateTime(timezone=True), default=utc_now, nullable=False, index=True
    )

    __table_args__ = (
        Index("idx_admin_actions_created_at", "created_at"),
    )

    # Relationships
    admin = db.relationship("User", back_populates="admin_actions")

    def __repr__(self) -> str:
        return (
            f"<AdminAction id={self.id} action='{self.action}' "
            f"target='{self.target_type}:{self.target_id}' admin_id={self.admin_id}>"
        )

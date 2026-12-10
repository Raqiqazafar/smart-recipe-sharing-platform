import pytest
from datetime import datetime, timezone
from app import create_app, db
from app.models import (
    User,
    Recipe,
    Ingredient,
    RecipeIngredient,
    Cookbook,
    CookbookItem,
    Comment,
    Rating,
)
from app.db_retry import is_transient_error, with_db_retry
from sqlalchemy.exc import OperationalError


@pytest.fixture
def app():
    """Create and configure a testing application instance."""
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    """Test client for HTTP requests."""
    return app.test_client()


@pytest.fixture
def runner(app):
    """Test CLI runner."""
    return app.test_cli_runner()


# ============================================================================
# 1. MODELS, INDEXES & DEFAULTS TESTS
# ============================================================================


def test_user_model_defaults_and_hashing(app):
    """Test user creation, default role='user', default is_active=True, password hashing."""
    with app.app_context():
        u = User(username="chefalice", email="alice@example.com")
        u.set_password("Secret1234")
        db.session.add(u)
        db.session.commit()

        user = User.query.filter_by(username="chefalice").first()
        assert user is not None
        assert user.role == "user"
        assert user.is_active is True
        assert user.created_at is not None
        assert user.last_login_at is None
        assert user.check_password("Secret1234") is True
        assert user.check_password("WrongPassword") is False
        assert user.has_role("user") is True
        assert user.has_role("admin") is False
        assert user.is_admin is False


def test_recipe_model_moderation_attributes_and_defaults(app):
    """Test recipe status default='pending', rejection_reason, reviewed_by, reviewed_at."""
    with app.app_context():
        author = User(username="culinary_author", email="author@example.com")
        author.set_password("AuthorPass1")
        admin = User(username="chef_admin", email="admin@example.com", role="admin")
        admin.set_password("AdminPass1")
        db.session.add_all([author, admin])
        db.session.commit()

        recipe = Recipe(
            title="Truffle Pasta",
            description="Handmade pasta with black truffles",
            instructions="1. Boil pasta. 2. Shave truffles.",
            category="Italian",
            author_id=author.id,
        )
        db.session.add(recipe)
        db.session.commit()

        # Defaults
        assert recipe.status == "pending"
        assert recipe.rejection_reason is None
        assert recipe.reviewed_by is None
        assert recipe.reviewed_at is None
        assert recipe.category == "Italian"

        # Test rejection workflow
        recipe.reject(admin, "Need more detailed instructions.")
        db.session.commit()
        assert recipe.status == "rejected"
        assert recipe.rejection_reason == "Need more detailed instructions."
        assert recipe.reviewed_by == admin.id
        assert recipe.reviewed_at is not None

        # Test approval workflow
        recipe.approve(admin)
        db.session.commit()
        assert recipe.status == "approved"
        assert recipe.rejection_reason is None
        assert recipe.reviewed_by == admin.id


def test_database_indexes_exist(app):
    """Verify required indexes on recipes.status, recipes.category, ingredients.name, and recipe_ingredients.recipe_id."""
    with app.app_context():
        recipes_table = db.metadata.tables["recipes"]
        recipe_idx_names = [idx.name for idx in recipes_table.indexes]
        assert "idx_recipes_status" in recipe_idx_names
        assert "idx_recipes_category" in recipe_idx_names

        ingredients_table = db.metadata.tables["ingredients"]
        ingredient_idx_names = [idx.name for idx in ingredients_table.indexes]
        assert "idx_ingredients_name" in ingredient_idx_names

        ri_table = db.metadata.tables["recipe_ingredients"]
        ri_idx_names = [idx.name for idx in ri_table.indexes]
        assert "idx_recipe_ingredients_recipe_id" in ri_idx_names


def test_recipe_ingredients_cookbooks_comments_ratings(app):
    """Test full relational schema: RecipeIngredient, Cookbook, CookbookItem, Comment, Rating."""
    with app.app_context():
        user = User(username="cook_lover", email="lover@example.com")
        user.set_password("LoverPass1")
        db.session.add(user)
        db.session.commit()

        recipe = Recipe(
            title="Rustic Sourdough",
            instructions="Mix, ferment, and bake.",
            category="Baking",
            author_id=user.id,
        )
        flour = Ingredient(name="Bread Flour", category="Grains")
        db.session.add_all([recipe, flour])
        db.session.commit()

        # RecipeIngredient
        ri = RecipeIngredient(
            recipe_id=recipe.id,
            ingredient_id=flour.id,
            quantity=500.0,
            unit="grams",
            notes="Unbleached organic",
        )
        # Cookbook and CookbookItem
        cb = Cookbook(user_id=user.id, title="My Weekend Bakes", is_public=True)
        db.session.add_all([ri, cb])
        db.session.commit()

        cb_item = CookbookItem(cookbook_id=cb.id, recipe_id=recipe.id)
        # Comment
        comment = Comment(
            recipe_id=recipe.id,
            user_id=user.id,
            content="Turned out wonderfully crusty!",
        )
        # Rating
        rating = Rating(recipe_id=recipe.id, user_id=user.id, score=5)

        db.session.add_all([cb_item, comment, rating])
        db.session.commit()

        # Assertions
        assert len(recipe.ingredients) == 1
        assert recipe.ingredients[0].ingredient.name == "Bread Flour"
        assert recipe.comments.count() == 1
        assert recipe.ratings.count() == 1
        assert recipe.average_rating == 5.0
        assert cb.items[0].recipe.title == "Rustic Sourdough"


# ============================================================================
# 2. REGISTRATION SECURITY & PASSWORD COMPLEXITY TESTS
# ============================================================================


def test_registration_success(client, app):
    """Test successful user registration with valid data."""
    res = client.post(
        "/auth/register",
        data={
            "username": "chef_mario",
            "email": "mario@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Your account has been created successfully" in res.data

    with app.app_context():
        u = User.query.filter_by(username="chef_mario").first()
        assert u is not None
        assert u.role == "user"
        assert u.is_active is True


def test_registration_password_complexity(client):
    """Test password validation rules: min 8 chars, letter + number."""
    # Too short (< 8 chars)
    res1 = client.post(
        "/auth/register",
        data={
            "username": "user_short",
            "email": "short@example.com",
            "password": "Pass1",
            "confirm_password": "Pass1",
        },
    )
    assert b"Password must be at least 8 characters long" in res1.data

    # No number
    res2 = client.post(
        "/auth/register",
        data={
            "username": "user_nonum",
            "email": "nonum@example.com",
            "password": "PasswordOnlyLetters",
            "confirm_password": "PasswordOnlyLetters",
        },
    )
    assert b"Password must contain at least one number" in res2.data

    # No letter
    res3 = client.post(
        "/auth/register",
        data={
            "username": "user_noletter",
            "email": "noletter@example.com",
            "password": "1234567890",
            "confirm_password": "1234567890",
        },
    )
    assert b"Password must contain at least one letter" in res3.data


def test_public_registration_never_sets_role(client, app):
    """Verify security requirement: Never allow setting role via public registration."""
    # Attempt to inject role='admin' in POST payload
    res = client.post(
        "/auth/register",
        data={
            "username": "hacker_bob",
            "email": "bob@example.com",
            "password": "Password123",
            "confirm_password": "Password123",
            "role": "admin",  # Malicious attempted injection
        },
        follow_redirects=True,
    )
    assert res.status_code == 200

    with app.app_context():
        u = User.query.filter_by(username="hacker_bob").first()
        assert u is not None
        # MUST strictly remain 'user'
        assert u.role == "user"
        assert u.role != "admin"


# ============================================================================
# 3. LOGIN, DEACTIVATED ACCOUNT BLOCKING & LOGOUT TESTS
# ============================================================================


def test_login_success_and_last_login_updated(client, app):
    """Test successful login with username or email, and verify last_login_at is updated."""
    with app.app_context():
        u = User(username="chefluigi", email="luigi@example.com")
        u.set_password("LuigiPass123")
        db.session.add(u)
        db.session.commit()

    # Login via username
    res = client.post(
        "/auth/login",
        data={"username_or_email": "chefluigi", "password": "LuigiPass123"},
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"Welcome back, chefluigi!" in res.data

    with app.app_context():
        u = User.query.filter_by(username="chefluigi").first()
        assert u.last_login_at is not None

    # Logout
    res_logout = client.get("/auth/logout", follow_redirects=True)
    assert res_logout.status_code == 200
    assert b"You have been logged out successfully" in res_logout.data

    # Login via email
    res2 = client.post(
        "/auth/login",
        data={"username_or_email": "luigi@example.com", "password": "LuigiPass123"},
        follow_redirects=True,
    )
    assert res2.status_code == 200
    assert b"Welcome back, chefluigi!" in res2.data


def test_login_blocked_if_is_active_is_false(client, app):
    """Requirement: Block login if is_active is false with a clear message."""
    with app.app_context():
        inactive_user = User(
            username="deactivated_chef",
            email="inactive@example.com",
            is_active=False,
        )
        inactive_user.set_password("ValidPassword123")
        db.session.add(inactive_user)
        db.session.commit()

    res = client.post(
        "/auth/login",
        data={
            "username_or_email": "deactivated_chef",
            "password": "ValidPassword123",
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    # Must display clear notification and block login
    assert b"Your account has been deactivated. Please contact support." in res.data
    assert b"Welcome back" not in res.data


def test_login_invalid_credentials(client, app):
    """Test login failure with invalid password or unknown user."""
    with app.app_context():
        u = User(username="user1", email="u1@example.com")
        u.set_password("CorrectPass1")
        db.session.add(u)
        db.session.commit()

    res = client.post(
        "/auth/login",
        data={"username_or_email": "user1", "password": "WrongPassword1"},
        follow_redirects=True,
    )
    assert b"Invalid username/email or password." in res.data


# ============================================================================
# 4. DECORATORS: @role_required & @admin_required TESTS
# ============================================================================


def test_decorators_role_required_and_admin_required(client, app):
    """Test that unauthorized access is redirected or returns 403 Forbidden."""
    with app.app_context():
        normal_user = User(username="regular_joe", email="joe@example.com", role="user")
        normal_user.set_password("JoePass123")
        admin_user = User(username="super_admin", email="admin@example.com", role="admin")
        admin_user.set_password("AdminPass123")
        db.session.add_all([normal_user, admin_user])
        db.session.commit()

    # 1. Unauthenticated request to admin endpoint redirects to login
    res_anon = client.get("/admin/status", follow_redirects=False)
    assert res_anon.status_code == 302
    assert "/auth/login" in res_anon.headers["Location"]

    # 2. Login as regular user -> Accessing admin route aborts with 403 Forbidden
    client.post(
        "/auth/login",
        data={"username_or_email": "regular_joe", "password": "JoePass123"},
        follow_redirects=True,
    )
    res_forbidden = client.get("/admin/status")
    assert res_forbidden.status_code == 403
    assert b"403" in res_forbidden.data
    assert b"Access Forbidden" in res_forbidden.data

    # Logout regular user
    client.get("/auth/logout", follow_redirects=True)

    # 3. Login as admin user -> Access granted
    client.post(
        "/auth/login",
        data={"username_or_email": "super_admin", "password": "AdminPass123"},
        follow_redirects=True,
    )
    res_admin = client.get("/admin/status")
    assert res_admin.status_code == 200
    json_data = res_admin.get_json()
    assert json_data["admin_access"] == "granted"


# ============================================================================
# 5. HEALTH CHECK & MAIN BLUEPRINT TESTS
# ============================================================================


def test_health_check_endpoint(client):
    """Test /health endpoint returns JSON status, db health, and version."""
    res = client.get("/health")
    assert res.status_code == 200
    data = res.get_json()
    assert data["status"] == "healthy"
    assert data["database"] == "healthy"
    assert "version" in data
    assert "timestamp" in data


def test_home_page_renders_cleanly(client):
    """Test home page '/' renders 200 with platform metrics."""
    res = client.get("/")
    assert res.status_code == 200
    assert b"in your kitchen" in res.data
    assert b"Phase 1" not in res.data


def test_404_error_page(client):
    """Test custom 404 error page."""
    res = client.get("/non-existent-page-url")
    assert res.status_code == 404
    assert b"404" in res.data
    assert b"Recipe or Page Not Found" in res.data


# ============================================================================
# 6. AZURE SQL SERVERLESS RETRY LOGIC TESTS
# ============================================================================


def test_transient_error_detection_and_retry():
    """Verify Azure SQL Serverless transient error detection and retry decorator."""
    assert is_transient_error(OperationalError("40613: Database is paused", None, None)) is True

    attempt_count = 0

    @with_db_retry(max_retries=3, initial_delay=0.01, backoff_factor=1.0)
    def flappy_db_call():
        nonlocal attempt_count
        attempt_count += 1
        if attempt_count < 3:
            raise OperationalError("40613: waking up", None, None)
        return "success"

    result = flappy_db_call()
    assert result == "success"
    assert attempt_count == 3

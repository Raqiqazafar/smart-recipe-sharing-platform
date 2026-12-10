"""Phase 6: add-recipe fix, role-based login redirects, role-based navbar, new home page."""
import pytest

from app import create_app, db
from app.models import Recipe, User


@pytest.fixture
def app():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        user = User(username="chef", email="chef@example.com", role="user", is_active=True)
        user.set_password("ChefPass123!")
        admin = User(username="boss", email="boss@example.com", role="admin", is_active=True)
        admin.set_password("BossPass123!")
        db.session.add_all([user, admin])
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, identifier, password, **kwargs):
    return client.post(
        "/auth/login",
        data={"username_or_email": identifier, "password": password},
        **kwargs,
    )


def test_create_recipe_page_loads(client):
    login(client, "chef", "ChefPass123!")
    res = client.get("/recipes/create")
    assert res.status_code == 200
    assert b"Submit New Recipe" in res.data


def test_create_recipe_post_saves_pending(client, app):
    login(client, "chef", "ChefPass123!")
    res = client.post(
        "/recipes/create",
        data={
            "title": "Chicken Karahi",
            "description": "Spicy and rich.",
            "category": "dinner",
            "difficulty": "medium",
            "prep_time_minutes": 15,
            "cook_time_minutes": 30,
            "servings": 4,
            "instructions": "Fry the chicken. Add tomatoes. Simmer.",
            "ingredient_name[]": ["chicken", "tomato"],
            "ingredient_quantity[]": ["500", "3"],
            "ingredient_unit[]": ["g", ""],
        },
    )
    assert res.status_code == 302, "form should validate and redirect to the recipe page"
    with app.app_context():
        recipe = Recipe.query.filter_by(title="Chicken Karahi").first()
        assert recipe is not None
        assert recipe.status == "pending"
        assert len(recipe.ingredients) == 2


def test_admin_login_redirects_to_admin_dashboard(client):
    res = login(client, "boss", "BossPass123!")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/admin/dashboard")


def test_user_login_redirects_to_my_recipes(client):
    res = login(client, "chef", "ChefPass123!")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/recipes/my-recipes")


def test_user_cannot_be_redirected_into_admin_via_next(client):
    res = login(client, "chef", "ChefPass123!", query_string={"next": "/admin/dashboard"})
    assert res.status_code == 302
    assert "/admin" not in res.headers["Location"]


def test_logged_in_user_visiting_login_goes_to_own_dashboard(client):
    login(client, "boss", "BossPass123!")
    res = client.get("/auth/login")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/admin/dashboard")


def test_logout_goes_to_home(client):
    login(client, "chef", "ChefPass123!")
    res = client.get("/auth/logout")
    assert res.status_code == 302
    assert res.headers["Location"].endswith("/")


def test_user_menu_has_no_admin_items(client):
    login(client, "chef", "ChefPass123!")
    html = client.get("/").data
    assert b"My Recipes" in html and b"My Profile" in html
    assert b"Admin Dashboard" not in html
    assert b"Audit Log" not in html


def test_admin_menu_has_no_user_items(client):
    login(client, "boss", "BossPass123!")
    html = client.get("/").data
    assert b"Admin Dashboard" in html and b"Audit Log" in html
    assert b"My Profile" not in html
    assert b"My Recipes" not in html
    assert b"Submit Recipe" not in html


def test_home_page_has_no_phase_text(client):
    html = client.get("/").data
    assert b"Phase 1" not in html
    assert b"Health Status" not in html
    assert b"How it works" in html

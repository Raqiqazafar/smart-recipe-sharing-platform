"""Phase 7: login rate limiting, security headers, smarter ingredient matching, rating batch loading."""
import pytest

from app import create_app, db
from app.blueprints import auth as auth_module
from app.models import Recipe, Rating, User, attach_rating_stats
from app.services.search import is_ingredient_match


@pytest.fixture
def app():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        auth_module._failed_logins.clear()
        user = User(username="chef7", email="chef7@example.com", role="user", is_active=True)
        user.set_password("ChefPass123!")
        db.session.add(user)
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()
        auth_module._failed_logins.clear()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, identifier, password):
    return client.post(
        "/auth/login", data={"username_or_email": identifier, "password": password}
    )


def test_security_headers_present(client):
    res = client.get("/")
    assert res.headers["X-Content-Type-Options"] == "nosniff"
    assert res.headers["X-Frame-Options"] == "SAMEORIGIN"
    assert "Referrer-Policy" in res.headers


def test_login_locks_after_too_many_failures(client):
    for _ in range(5):
        res = login(client, "chef7", "WrongPass1")
        assert res.status_code == 200
    res = login(client, "chef7", "ChefPass123!")
    assert res.status_code == 429
    assert b"Too many failed login attempts" in res.data


def test_successful_login_clears_failures(client):
    for _ in range(3):
        login(client, "chef7", "WrongPass1")
    res = login(client, "chef7", "ChefPass123!")
    assert res.status_code == 302
    assert auth_module._failed_logins == {}


@pytest.mark.parametrize(
    "recipe_name,user_input,expected",
    [
        ("Potato", "aloo", True),
        ("Onion", "pyaz", True),
        ("Tomatoes", "tamatar", True),
        ("Eggs", "egg", True),
        ("Eggs", "anda", True),
        ("Garlic cloves", "garlic", True),
        ("Eggplant", "egg", False),
        ("Cumin powder", "chili powder", False),
        ("Olive oil", "oil", True),
    ],
)
def test_ingredient_matching(recipe_name, user_input, expected):
    assert is_ingredient_match(recipe_name, user_input) is expected


def test_attach_rating_stats_batches(app):
    author = User.query.first()
    r1 = Recipe(title="A", instructions="x", category="dinner", status="approved", author_id=author.id)
    r2 = Recipe(title="B", instructions="x", category="dinner", status="approved", author_id=author.id)
    db.session.add_all([r1, r2])
    db.session.commit()
    db.session.add_all([Rating(recipe_id=r1.id, user_id=author.id, score=4)])
    db.session.commit()
    attach_rating_stats([r1, r2])
    assert (r1.average_rating, r1.total_ratings) == (4.0, 1)
    assert (r2.average_rating, r2.total_ratings) == (0.0, 0)

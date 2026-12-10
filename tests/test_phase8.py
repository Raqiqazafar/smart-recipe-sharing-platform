"""Phase 8: forgot password, reset password (token), change password."""
import pytest

from app import create_app, db
from app.blueprints import auth as auth_module
from app.blueprints.auth import generate_reset_token, verify_reset_token
from app.models import User


@pytest.fixture
def app():
    app = create_app("testing")
    with app.app_context():
        db.create_all()
        auth_module._failed_logins.clear()
        u = User(username="resetme", email="resetme@example.com", role="user", is_active=True)
        u.set_password("OldPass123")
        db.session.add(u)
        db.session.commit()
        yield app
        db.session.remove()
        db.drop_all()
        auth_module._failed_logins.clear()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, identifier, password):
    return client.post("/auth/login", data={"username_or_email": identifier, "password": password})


def test_forgot_password_page_and_link(client):
    assert b"Forgot password?" in client.get("/auth/login").data
    assert client.get("/auth/forgot-password").status_code == 200


def test_forgot_password_same_message_for_unknown_email(client, monkeypatch):
    sent = []
    monkeypatch.setattr(auth_module, "send_email", lambda *a, **k: sent.append(a))
    res = client.post(
        "/auth/forgot-password", data={"email": "nobody@example.com"}, follow_redirects=True
    )
    assert b"If an account with that email exists" in res.data
    assert sent == []  # nothing sent, but the user cannot tell


def test_forgot_password_sends_email_for_real_user(client, monkeypatch):
    sent = []
    monkeypatch.setattr(auth_module, "send_email", lambda to, subj, body: sent.append((to, body)))
    res = client.post(
        "/auth/forgot-password", data={"email": "resetme@example.com"}, follow_redirects=True
    )
    assert b"If an account with that email exists" in res.data
    assert len(sent) == 1 and "/auth/reset-password/" in sent[0][1]


def test_reset_password_flow(client, app):
    user = User.query.filter_by(username="resetme").first()
    token = generate_reset_token(user)
    assert client.get(f"/auth/reset-password/{token}").status_code == 200
    res = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "NewPass456", "confirm_password": "NewPass456"},
        follow_redirects=True,
    )
    assert b"Your password has been reset" in res.data
    assert login(client, "resetme", "NewPass456").status_code == 302
    assert login(client, "resetme", "OldPass123").status_code in (200, 302)


def test_reset_token_is_single_use(client):
    user = User.query.filter_by(username="resetme").first()
    token = generate_reset_token(user)
    client.post(
        f"/auth/reset-password/{token}",
        data={"password": "NewPass456", "confirm_password": "NewPass456"},
    )
    assert verify_reset_token(token) is None


def test_reset_rejects_bad_token_and_weak_password(client):
    res = client.get("/auth/reset-password/not-a-real-token", follow_redirects=True)
    assert b"invalid or has expired" in res.data
    user = User.query.filter_by(username="resetme").first()
    token = generate_reset_token(user)
    res = client.post(
        f"/auth/reset-password/{token}",
        data={"password": "short", "confirm_password": "short"},
    )
    assert b"at least 8 characters" in res.data


def test_change_password_requires_login(client):
    assert client.get("/auth/change-password").status_code == 302


def test_change_password_success_and_wrong_current(client):
    login(client, "resetme", "OldPass123")
    res = client.post(
        "/auth/change-password",
        data={"current_password": "Wrong1234", "password": "Another789", "confirm_password": "Another789"},
    )
    assert b"current password is incorrect" in res.data
    res = client.post(
        "/auth/change-password",
        data={"current_password": "OldPass123", "password": "Another789", "confirm_password": "Another789"},
        follow_redirects=True,
    )
    assert b"Your password has been changed" in res.data
    client.get("/auth/logout")
    assert login(client, "resetme", "Another789").status_code == 302


def test_home_categories_are_text_cards_with_counts(client):
    html = client.get("/").data.decode()
    assert "cat-card" in html
    assert "category-tile" not in html
    for label in ("Breakfast", "Lunch", "Dinner", "Dessert", "Snacks", "Drinks"):
        assert label in html
    assert "0 recipes" in html


def test_home_hero_is_full_width_outside_container(client):
    html = client.get("/").data.decode()
    assert html.index("hero-full") < html.index('<div class="container pt-5">')

import pytest
from app import create_app, db
from app.models import User, Recipe, Ingredient, RecipeIngredient, Cookbook, CookbookItem, Comment, Rating


@pytest.fixture
def app(tmp_path):
    """Create and configure a testing application instance."""
    app = create_app("testing")
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    app.config["AZURE_STORAGE_CONNECTION_STRING"] = None

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


# ============================================================================
# 1. PERSONAL DIGITAL COOKBOOK TESTS
# ============================================================================


def test_cookbook_toggle_ajax_save_and_unsave(client, app):
    """Requirement: Save/unsave recipes with one click via AJAX returning JSON with updated state."""
    with app.app_context():
        user = User(username="cook_fan", email="fan@example.com")
        user.set_password("FanPass123")
        db.session.add(user)
        db.session.commit()

        recipe = Recipe(
            title="Savory Shakshuka",
            instructions="Simmer spiced tomatoes and poach eggs.",
            category="breakfast",
            cuisine="Middle Eastern",
            status="approved",
            author_id=user.id,
        )
        db.session.add(recipe)
        db.session.commit()
        recipe_id = recipe.id

    # Login
    client.post(
        "/auth/login",
        data={"username_or_email": "cook_fan", "password": "FanPass123"},
        follow_redirects=True,
    )

    # 1. First toggle: Save recipe via AJAX
    res1 = client.post(
        f"/cookbook/toggle/{recipe_id}",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res1.status_code == 200
    data1 = res1.get_json()
    assert data1["success"] is True
    assert data1["saved"] is True
    assert data1["action"] == "saved"
    assert data1["saved_count"] == 1
    assert "Saved" in data1["message"]

    # Verify database state
    with app.app_context():
        u = User.query.filter_by(username="cook_fan").first()
        assert u.has_saved_recipe(recipe_id) is True
        assert u.saved_recipes_count == 1

    # 2. Second toggle: Unsave recipe via AJAX
    res2 = client.post(
        f"/cookbook/toggle/{recipe_id}",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res2.status_code == 200
    data2 = res2.get_json()
    assert data2["success"] is True
    assert data2["saved"] is False
    assert data2["action"] == "removed"
    assert data2["saved_count"] == 0
    assert "Removed" in data2["message"]

    # Verify database state
    with app.app_context():
        u = User.query.filter_by(username="cook_fan").first()
        assert u.has_saved_recipe(recipe_id) is False
        assert u.saved_recipes_count == 0


def test_my_cookbook_page_search_and_filters(client, app):
    """Requirement: 'My Cookbook' page listing saved recipes with search/filtering inside collection."""
    with app.app_context():
        user = User(username="collector", email="collector@example.com")
        user.set_password("CollPass1")
        db.session.add(user)
        db.session.commit()

        r1 = Recipe(
            title="Japanese Chicken Ramen",
            instructions="Simmer broth, cook noodles.",
            category="dinner",
            cuisine="Japanese",
            status="approved",
            author_id=user.id,
        )
        r2 = Recipe(
            title="Italian Tiramisu",
            instructions="Layer ladyfingers with mascarpone.",
            category="dessert",
            cuisine="Italian",
            status="approved",
            author_id=user.id,
        )
        db.session.add_all([r1, r2])
        db.session.commit()

        # Save both to cookbook
        cb = user.get_or_create_default_cookbook()
        db.session.add_all([
            CookbookItem(cookbook_id=cb.id, recipe_id=r1.id),
            CookbookItem(cookbook_id=cb.id, recipe_id=r2.id),
        ])
        db.session.commit()

    # Login
    client.post(
        "/auth/login",
        data={"username_or_email": "collector", "password": "CollPass1"},
        follow_redirects=True,
    )

    # 1. View all saved recipes in cookbook
    res = client.get("/cookbook/my-cookbook")
    assert res.status_code == 200
    assert b"Japanese Chicken Ramen" in res.data
    assert b"Italian Tiramisu" in res.data

    # 2. Search inside collection (e.g. q=Ramen)
    res_search = client.get("/cookbook/my-cookbook?q=Ramen")
    assert b"Japanese Chicken Ramen" in res_search.data
    assert b"Italian Tiramisu" not in res_search.data

    # 3. Filter inside collection by category=dessert
    res_filter = client.get("/cookbook/my-cookbook?category=dessert")
    assert b"Italian Tiramisu" in res_filter.data
    assert b"Japanese Chicken Ramen" not in res_filter.data


# ============================================================================
# 2. RATINGS AND COMMENTS TESTS
# ============================================================================


def test_rate_recipe_updates_existing_and_calculates_average(client, app):
    """Requirement: Rate a recipe (1-5 stars, once per user/recipe, updating existing rating)."""
    with app.app_context():
        author = User(username="chef_john", email="john@example.com")
        author.set_password("JohnPass1")
        critic1 = User(username="critic_one", email="c1@example.com")
        critic1.set_password("CriticPass1")
        critic2 = User(username="critic_two", email="c2@example.com")
        critic2.set_password("CriticPass2")
        db.session.add_all([author, critic1, critic2])
        db.session.commit()

        recipe = Recipe(
            title="Pan-Seared Salmon",
            instructions="Sear on skin side until crisp.",
            category="dinner",
            status="approved",
            author_id=author.id,
        )
        db.session.add(recipe)
        db.session.commit()
        recipe_id = recipe.id

    # 1. Critic 1 rates 4 stars
    client.post(
        "/auth/login",
        data={"username_or_email": "critic_one", "password": "CriticPass1"},
        follow_redirects=True,
    )
    res1 = client.post(
        f"/recipes/{recipe_id}/rate",
        data={"score": "4"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res1.status_code == 200
    data1 = res1.get_json()
    assert data1["success"] is True
    assert data1["score"] == 4
    assert data1["average_rating"] == 4.0
    assert data1["total_ratings"] == 1

    # 2. Critic 1 updates rating to 5 stars (re-submitted)
    res1_updated = client.post(
        f"/recipes/{recipe_id}/rate",
        data={"score": "5"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res1_updated.status_code == 200
    data1_up = res1_updated.get_json()
    assert data1_up["score"] == 5
    assert data1_up["average_rating"] == 5.0
    assert data1_up["total_ratings"] == 1  # Total ratings count stays 1!

    # Verify only 1 rating row exists for critic1 in DB
    with app.app_context():
        u1 = User.query.filter_by(username="critic_one").first()
        ratings = Rating.query.filter_by(recipe_id=recipe_id, user_id=u1.id).all()
        assert len(ratings) == 1
        assert ratings[0].score == 5

    # 3. Critic 2 rates 3 stars
    client.get("/auth/logout", follow_redirects=True)
    client.post(
        "/auth/login",
        data={"username_or_email": "critic_two", "password": "CriticPass2"},
        follow_redirects=True,
    )
    res2 = client.post(
        f"/recipes/{recipe_id}/rate",
        data={"score": "3"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    data2 = res2.get_json()
    # (5 + 3) / 2 = 4.0 average
    assert data2["average_rating"] == 4.0
    assert data2["total_ratings"] == 2

    # 4. Invalid rating values rejected
    res_bad = client.post(
        f"/recipes/{recipe_id}/rate",
        data={"score": "6"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res_bad.status_code == 400


def test_comments_create_and_delete_authorization(client, app):
    """Requirement: Users can post comments and delete only their own comments."""
    with app.app_context():
        author = User(username="food_author", email="fa@example.com")
        author.set_password("FAPass123")
        commenter1 = User(username="diner_dan", email="dan@example.com")
        commenter1.set_password("DanPass123")
        commenter2 = User(username="hacker_hal", email="hal@example.com")
        commenter2.set_password("HalPass123")
        db.session.add_all([author, commenter1, commenter2])
        db.session.commit()

        recipe = Recipe(
            title="Blueberry Lemon Scones",
            instructions="Bake at 400F for 15 mins.",
            category="breakfast",
            status="approved",
            author_id=author.id,
        )
        db.session.add(recipe)
        db.session.commit()
        recipe_id = recipe.id

    # 1. Dan posts a comment
    client.post(
        "/auth/login",
        data={"username_or_email": "diner_dan", "password": "DanPass123"},
        follow_redirects=True,
    )
    res_post = client.post(
        f"/recipes/{recipe_id}/comments",
        data={"content": "Made these this morning, the lemon glaze was perfect!"},
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res_post.status_code == 200
    comment_data = res_post.get_json()
    assert comment_data["success"] is True
    comment_id = comment_data["comment_id"]

    # 2. Hal logs in and attempts to delete Dan's comment -> 403 Forbidden
    client.get("/auth/logout", follow_redirects=True)
    client.post(
        "/auth/login",
        data={"username_or_email": "hacker_hal", "password": "HalPass123"},
        follow_redirects=True,
    )
    res_unauth_del = client.post(
        f"/recipes/comments/{comment_id}/delete",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res_unauth_del.status_code == 403

    # Comment must still exist
    with app.app_context():
        assert db.session.get(Comment, comment_id) is not None

    # 3. Dan logs back in and deletes his own comment -> 200 OK
    client.get("/auth/logout", follow_redirects=True)
    client.post(
        "/auth/login",
        data={"username_or_email": "diner_dan", "password": "DanPass123"},
        follow_redirects=True,
    )
    res_auth_del = client.post(
        f"/recipes/comments/{comment_id}/delete",
        headers={"X-Requested-With": "XMLHttpRequest"},
    )
    assert res_auth_del.status_code == 200

    # Comment is deleted from DB
    with app.app_context():
        assert db.session.get(Comment, comment_id) is None


# ============================================================================
# 3. MY RECIPES DASHBOARD TESTS
# ============================================================================


def test_my_recipes_dashboard_status_badges_and_rejection_reason(client, app):
    """Requirement: Author sees all their submitted recipes with clear status badges.
    If rejected, display admin's rejection_reason. Author can edit or delete.
    """
    with app.app_context():
        author = User(username="dashboard_author", email="dash@example.com")
        author.set_password("DashPass1")
        admin = User(username="admin_reviewer", email="admin_rev@example.com", role="admin")
        admin.set_password("AdminPass1")
        db.session.add_all([author, admin])
        db.session.commit()

        # 1. Approved recipe
        r_approved = Recipe(
            title="Grandma's Chicken Pot Pie",
            instructions="Bake pie until bubbly.",
            category="dinner",
            status="approved",
            author_id=author.id,
        )
        # 2. Pending recipe
        r_pending = Recipe(
            title="Spicy Kimchi Fried Rice",
            instructions="Stir fry kimchi and rice with egg.",
            category="lunch",
            status="pending",
            author_id=author.id,
        )
        # 3. Rejected recipe with rejection reason
        r_rejected = Recipe(
            title="Raw Cookie Dough Bites",
            instructions="Mix flour and sugar.",
            category="dessert",
            status="rejected",
            rejection_reason="Flour must be heat-treated for food safety.",
            author_id=author.id,
        )
        db.session.add_all([r_approved, r_pending, r_rejected])
        db.session.commit()

    # Login as author
    client.post(
        "/auth/login",
        data={"username_or_email": "dashboard_author", "password": "DashPass1"},
        follow_redirects=True,
    )

    res = client.get("/recipes/my-recipes")
    assert res.status_code == 200

    # Verify all recipes appear
    assert b"Grandma&#39;s Chicken Pot Pie" in res.data or b"Grandma's Chicken Pot Pie" in res.data
    assert b"Spicy Kimchi Fried Rice" in res.data
    assert b"Raw Cookie Dough Bites" in res.data

    # Verify status badges
    assert b"Approved" in res.data
    assert b"Pending Moderation" in res.data
    assert b"Rejected" in res.data

    # Verify admin rejection reason is displayed for rejected recipe
    assert b"Flour must be heat-treated for food safety" in res.data

    # Test status tab filter: status=rejected
    res_rej = client.get("/recipes/my-recipes?status=rejected")
    assert b"Raw Cookie Dough Bites" in res_rej.data
    assert b"Grandma" not in res_rej.data


# ============================================================================
# 4. PROFILE PAGE TESTS
# ============================================================================


def test_user_profile_page_stats_and_recipes(client, app):
    """Requirement: Profile Page shows user's profile info, approved recipes, saved count, and basic stats."""
    with app.app_context():
        user = User(username="profile_star", email="star@example.com")
        user.set_password("StarPass1")
        viewer = User(username="viewer_bob", email="bob@example.com")
        viewer.set_password("BobPass1")
        db.session.add_all([user, viewer])
        db.session.commit()

        # User's approved recipe
        r_app = Recipe(
            title="Classic French Onion Soup",
            instructions="Caramelize onions and broil gruyere.",
            category="dinner",
            status="approved",
            author_id=user.id,
        )
        # User's draft pending recipe (should NOT show on public profile to other users)
        r_pend = Recipe(
            title="Secret Draft Fondue",
            instructions="Melt cheese.",
            category="dinner",
            status="pending",
            author_id=user.id,
        )
        db.session.add_all([r_app, r_pend])
        db.session.commit()

        # Add rating to r_app
        db.session.add(Rating(recipe_id=r_app.id, user_id=viewer.id, score=5))
        # Save r_app to user's cookbook
        cb = user.get_or_create_default_cookbook()
        db.session.add(CookbookItem(cookbook_id=cb.id, recipe_id=r_app.id))
        db.session.commit()

    # 1. Own profile view (/profile)
    client.post(
        "/auth/login",
        data={"username_or_email": "profile_star", "password": "StarPass1"},
        follow_redirects=True,
    )
    res_self = client.get("/profile")
    assert res_self.status_code == 200
    assert b"profile_star" in res_self.data
    assert b"star@example.com" in res_self.data
    assert b"Classic French Onion Soup" in res_self.data
    assert b"Saved in Cookbook" in res_self.data

    # 2. Public profile view by another user (/profile/profile_star)
    client.get("/auth/logout", follow_redirects=True)
    client.post(
        "/auth/login",
        data={"username_or_email": "viewer_bob", "password": "BobPass1"},
        follow_redirects=True,
    )
    res_public = client.get("/profile/profile_star")
    assert res_public.status_code == 200
    assert b"profile_star" in res_public.data
    # Approved recipe is shown
    assert b"Classic French Onion Soup" in res_public.data
    # Pending draft recipe is NEVER visible to public viewer
    assert b"Secret Draft Fondue" not in res_public.data

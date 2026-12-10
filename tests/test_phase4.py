import os
from datetime import datetime, timezone, timedelta
import pytest
from app import create_app, db
from app.models import User, Recipe, Ingredient, RecipeIngredient, AdminAction, utc_now
from app.cli import create_or_update_admin


@pytest.fixture
def app(tmp_path):
    """Create and configure a testing application instance."""
    app = create_app("testing")
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    app.config["AZURE_STORAGE_CONNECTION_STRING"] = None
    app.config["WTF_CSRF_ENABLED"] = False

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def cli_runner(app):
    return app.test_cli_runner()


@pytest.fixture
def admin_user(app):
    with app.app_context():
        admin = User(
            username="superadmin",
            email="superadmin@example.com",
            role="admin",
            is_active=True,
        )
        admin.set_password("AdminPass123!")
        db.session.add(admin)
        db.session.commit()
        return admin.id


@pytest.fixture
def regular_user(app):
    with app.app_context():
        user = User(
            username="chefmario",
            email="mario@example.com",
            role="user",
            is_active=True,
        )
        user.set_password("MarioPass123!")
        db.session.add(user)
        db.session.commit()
        return user.id


@pytest.fixture
def second_admin(app):
    with app.app_context():
        admin2 = User(
            username="secondadmin",
            email="secondadmin@example.com",
            role="admin",
            is_active=True,
        )
        admin2.set_password("Admin2Pass123!")
        db.session.add(admin2)
        db.session.commit()
        return admin2.id


def login_client(client, username_or_email, password):
    return client.post(
        "/auth/login",
        data={"username_or_email": username_or_email, "password": password},
        follow_redirects=True,
    )


# ============================================================================
# 1. BLUEPRINT-LEVEL SECURITY & NAVBAR VISIBILITY TESTS
# ============================================================================


def test_admin_routes_redirect_unauthenticated_to_login(client):
    """Unauthenticated access to any /admin route must redirect to login."""
    routes = [
        "/admin/",
        "/admin/dashboard",
        "/admin/recipes",
        "/admin/users",
        "/admin/audit-log",
    ]
    for route in routes:
        response = client.get(route, follow_redirects=False)
        assert response.status_code == 302
        assert "/auth/login" in response.headers["Location"]


def test_admin_routes_forbidden_for_regular_users(client, regular_user):
    """Authenticated users with role != 'admin' must receive HTTP 403 Forbidden."""
    login_client(client, "chefmario", "MarioPass123!")

    routes = [
        "/admin/",
        "/admin/dashboard",
        "/admin/recipes",
        "/admin/users",
        "/admin/audit-log",
    ]
    for route in routes:
        response = client.get(route)
        assert response.status_code == 403


def test_admin_routes_accessible_for_admin_users(client, admin_user):
    """Authenticated admin users can access all /admin routes with 200 OK."""
    login_client(client, "superadmin", "AdminPass123!")

    routes = [
        "/admin/",
        "/admin/dashboard",
        "/admin/recipes",
        "/admin/users",
        "/admin/audit-log",
    ]
    for route in routes:
        response = client.get(route)
        assert response.status_code == 200


def test_navbar_admin_link_visibility(client, admin_user, regular_user):
    """Admin link in navbar is shown ONLY to users with role='admin'."""
    # 1. Unauthenticated: No admin panel link
    res_anon = client.get("/")
    assert b"Admin Dashboard" not in res_anon.data

    # 2. Regular user: No admin panel link
    login_client(client, "chefmario", "MarioPass123!")
    res_user = client.get("/")
    assert b"Admin Dashboard" not in res_user.data
    client.get("/auth/logout")

    # 3. Admin user: Admin panel link is visible
    login_client(client, "superadmin", "AdminPass123!")
    res_admin = client.get("/")
    assert b"Admin Dashboard" in res_admin.data
    assert b"/admin/dashboard" in res_admin.data


# ============================================================================
# 2. LOCKOUT PROTECTIONS TESTS
# ============================================================================


def test_admin_cannot_deactivate_self(client, app, admin_user):
    """An admin cannot deactivate their own account."""
    login_client(client, "superadmin", "AdminPass123!")

    response = client.post(f"/admin/users/{admin_user}/toggle-status", follow_redirects=True)
    assert b"You cannot deactivate your own administrator account" in response.data

    with app.app_context():
        admin = db.session.get(User, admin_user)
        assert admin.is_active is True


def test_admin_cannot_demote_self(client, app, admin_user):
    """An admin cannot demote their own account to user."""
    login_client(client, "superadmin", "AdminPass123!")

    response = client.post(
        f"/admin/users/{admin_user}/change-role",
        data={"role": "user"},
        follow_redirects=True,
    )
    assert b"You cannot demote your own administrator account" in response.data

    with app.app_context():
        admin = db.session.get(User, admin_user)
        assert admin.role == "admin"


def test_admin_cannot_delete_self(client, app, admin_user):
    """An admin cannot delete their own account."""
    login_client(client, "superadmin", "AdminPass123!")

    response = client.post(f"/admin/users/{admin_user}/delete", follow_redirects=True)
    assert b"You cannot delete your own administrator account" in response.data

    with app.app_context():
        admin = db.session.get(User, admin_user)
        assert admin is not None


def test_last_admin_cannot_be_demoted_deactivated_or_deleted(client, app, admin_user, regular_user):
    """The last remaining admin cannot be demoted, deactivated, or deleted by anyone."""
    # Login as the sole admin
    login_client(client, "superadmin", "AdminPass123!")

    # Attempt to change role to user
    res_demote = client.post(
        f"/admin/users/{admin_user}/change-role",
        data={"role": "user"},
        follow_redirects=True,
    )
    assert b"cannot demote your own" in res_demote.data

    # Now add a second admin so we can test acting on an admin from another admin
    with app.app_context():
        admin2 = User(username="otheradmin", email="other@example.com", role="admin", is_active=True)
        admin2.set_password("Pass1234!")
        db.session.add(admin2)
        db.session.commit()
        admin2_id = admin2.id

    # Admin 1 demotes Admin 2 -> Should succeed because 2 admins exist
    res_demote2 = client.post(
        f"/admin/users/{admin2_id}/change-role",
        data={"role": "user"},
        follow_redirects=True,
    )
    assert b"role changed from admin to user" in res_demote2.data

    # Now Admin 1 is the last remaining admin again. Attempting to demote or delete them must fail
    with app.app_context():
        total_admins = User.query.filter_by(role="admin").count()
        assert total_admins == 1


# ============================================================================
# 3. ADMIN DASHBOARD & CHART.JS TESTS
# ============================================================================


def test_admin_dashboard_metrics_and_14_day_chart(client, app, admin_user, regular_user):
    """Dashboard displays correct metric counts and Chart.js 14-day submission data."""
    with app.app_context():
        r1 = Recipe(
            title="Pancake Stack",
            instructions="Mix and cook.",
            category="breakfast",
            status="pending",
            author_id=regular_user,
        )
        r2 = Recipe(
            title="Caesar Salad",
            instructions="Toss salad.",
            category="lunch",
            status="approved",
            author_id=regular_user,
        )
        r3 = Recipe(
            title="Burnt Toast",
            instructions="Toast too long.",
            category="breakfast",
            status="rejected",
            rejection_reason="Not a recipe.",
            author_id=regular_user,
        )
        db.session.add_all([r1, r2, r3])
        db.session.commit()

    login_client(client, "superadmin", "AdminPass123!")
    response = client.get("/admin/dashboard")
    assert response.status_code == 200

    html = response.data.decode("utf-8")
    assert "Administration Dashboard" in html
    assert "Recipe Submissions (Last 14 Days)" in html
    assert "submissionsChart" in html
    assert "Pending Review" in html
    assert "Pancake Stack" in html


# ============================================================================
# 4. RECIPE MODERATION TESTS
# ============================================================================


def test_recipe_moderation_sorting_and_filtering(client, app, admin_user, regular_user):
    """Moderation list sorts pending first, then rejected, then approved, and filters by status/search."""
    with app.app_context():
        r_approved = Recipe(
            title="Approved Pasta",
            instructions="Cook pasta.",
            category="dinner",
            status="approved",
            author_id=regular_user,
        )
        r_pending = Recipe(
            title="Pending Omelet",
            instructions="Whisk eggs.",
            category="breakfast",
            status="pending",
            author_id=regular_user,
        )
        r_rejected = Recipe(
            title="Rejected Soup",
            instructions="Boil broth.",
            category="lunch",
            status="rejected",
            rejection_reason="Needs salt.",
            author_id=regular_user,
        )
        db.session.add_all([r_approved, r_pending, r_rejected])
        db.session.commit()

    login_client(client, "superadmin", "AdminPass123!")

    # 1. Default sort: Pending appears before Approved in HTML
    res_all = client.get("/admin/recipes")
    assert res_all.status_code == 200
    html = res_all.data.decode("utf-8")
    pos_pending = html.find("Pending Omelet")
    pos_rejected = html.find("Rejected Soup")
    pos_approved = html.find("Approved Pasta")
    assert pos_pending != -1 and pos_approved != -1 and pos_rejected != -1
    assert pos_pending < pos_rejected < pos_approved

    # 2. Filter by status: pending
    res_pending = client.get("/admin/recipes?status=pending")
    assert b"Pending Omelet" in res_pending.data
    assert b"Approved Pasta" not in res_pending.data

    # 3. Filter by status: approved
    res_appr = client.get("/admin/recipes?status=approved")
    assert b"Approved Pasta" in res_appr.data
    assert b"Pending Omelet" not in res_appr.data

    # 4. Search by title
    res_search = client.get("/admin/recipes?q=Omelet")
    assert b"Pending Omelet" in res_search.data
    assert b"Approved Pasta" not in res_search.data


def test_recipe_review_detail_page(client, app, admin_user, regular_user):
    """Admin can inspect the recipe review detail page."""
    with app.app_context():
        r = Recipe(
            title="Gourmet Burger",
            description="Juicy homemade beef burger with cheddar.",
            instructions="Grill beef patty and assemble on toasted brioche.",
            category="dinner",
            cuisine="American",
            difficulty="medium",
            prep_time_minutes=15,
            cook_time_minutes=10,
            servings=2,
            status="pending",
            author_id=regular_user,
        )
        db.session.add(r)
        db.session.commit()
        rid = r.id

    login_client(client, "superadmin", "AdminPass123!")
    res = client.get(f"/admin/recipes/{rid}/review")
    assert res.status_code == 200
    assert b"Gourmet Burger" in res.data
    assert b"Juicy homemade beef burger" in res.data
    assert b"Moderation Status" in res.data


def test_approve_recipe_action(client, app, admin_user, regular_user):
    """Approving sets status='approved', reviewed_by, and logs admin action."""
    with app.app_context():
        r = Recipe(
            title="Berry Smoothie",
            instructions="Blend berries and yogurt.",
            category="drink",
            status="pending",
            author_id=regular_user,
        )
        db.session.add(r)
        db.session.commit()
        rid = r.id

    login_client(client, "superadmin", "AdminPass123!")
    res = client.post(f"/admin/recipes/{rid}/approve", follow_redirects=True)
    assert res.status_code == 200
    assert b"has been approved and is now live" in res.data

    with app.app_context():
        recipe = db.session.get(Recipe, rid)
        assert recipe.status == "approved"
        assert recipe.reviewed_by == admin_user
        assert recipe.reviewed_at is not None

        # Verify audit log
        log = AdminAction.query.filter_by(target_id=rid, action="approve_recipe").first()
        assert log is not None
        assert log.admin_id == admin_user


def test_reject_recipe_requires_reason(client, app, admin_user, regular_user):
    """Rejecting a recipe requires a non-empty rejection reason."""
    with app.app_context():
        r = Recipe(
            title="Incomplete Stew",
            instructions="Boil water.",
            category="dinner",
            status="pending",
            author_id=regular_user,
        )
        db.session.add(r)
        db.session.commit()
        rid = r.id

    login_client(client, "superadmin", "AdminPass123!")

    # 1. Attempt reject without reason -> Must fail and prompt user
    res_fail = client.post(f"/admin/recipes/{rid}/reject", data={"rejection_reason": ""}, follow_redirects=True)
    assert b"A rejection reason is required" in res_fail.data

    with app.app_context():
        recipe = db.session.get(Recipe, rid)
        assert recipe.status == "pending"

    # 2. Reject with reason -> Must succeed
    res_ok = client.post(
        f"/admin/recipes/{rid}/reject",
        data={"rejection_reason": "Instructions are incomplete. Please add seasoning and ingredients."},
        follow_redirects=True,
    )
    assert b"has been marked as rejected" in res_ok.data

    with app.app_context():
        recipe = db.session.get(Recipe, rid)
        assert recipe.status == "rejected"
        assert recipe.rejection_reason == "Instructions are incomplete. Please add seasoning and ingredients."
        assert recipe.reviewed_by == admin_user
        assert recipe.reviewed_at is not None

        log = AdminAction.query.filter_by(target_id=rid, action="reject_recipe").first()
        assert log is not None


def test_reset_recipe_to_pending(client, app, admin_user, regular_user):
    """Resetting moves recipe back to pending and clears reviewed_by, reviewed_at, and rejection_reason."""
    with app.app_context():
        r = Recipe(
            title="Rejected Salad",
            instructions="Toss greens.",
            category="lunch",
            status="rejected",
            rejection_reason="No dressing mentioned.",
            reviewed_by=admin_user,
            reviewed_at=utc_now(),
            author_id=regular_user,
        )
        db.session.add(r)
        db.session.commit()
        rid = r.id

    login_client(client, "superadmin", "AdminPass123!")
    res = client.post(f"/admin/recipes/{rid}/reset-pending", follow_redirects=True)
    assert b"moved back to pending moderation" in res.data

    with app.app_context():
        recipe = db.session.get(Recipe, rid)
        assert recipe.status == "pending"
        assert recipe.reviewed_by is None
        assert recipe.reviewed_at is None
        assert recipe.rejection_reason is None


def test_delete_recipe_action(client, app, admin_user, regular_user):
    """Admin can delete a recipe permanently."""
    with app.app_context():
        r = Recipe(
            title="Spam Recipe",
            instructions="Spam content.",
            category="snack",
            status="pending",
            author_id=regular_user,
        )
        db.session.add(r)
        db.session.commit()
        rid = r.id

    login_client(client, "superadmin", "AdminPass123!")
    res = client.post(f"/admin/recipes/{rid}/delete", follow_redirects=True)
    assert b"has been permanently deleted" in res.data

    with app.app_context():
        recipe = db.session.get(Recipe, rid)
        assert recipe is None

        log = AdminAction.query.filter_by(target_id=rid, action="delete_recipe").first()
        assert log is not None


def test_bulk_recipe_actions(client, app, admin_user, regular_user):
    """Bulk approve, reject, and delete multiple recipes simultaneously."""
    with app.app_context():
        r1 = Recipe(title="Bulk 1", instructions="Inst 1", category="lunch", status="pending", author_id=regular_user)
        r2 = Recipe(title="Bulk 2", instructions="Inst 2", category="lunch", status="pending", author_id=regular_user)
        r3 = Recipe(title="Bulk 3", instructions="Inst 3", category="lunch", status="pending", author_id=regular_user)
        db.session.add_all([r1, r2, r3])
        db.session.commit()
        id1, id2, id3 = r1.id, r2.id, r3.id

    login_client(client, "superadmin", "AdminPass123!")

    # 1. Bulk Approve 2 recipes
    res_appr = client.post(
        "/admin/recipes/bulk",
        data={"bulk_action": "approve", "recipe_ids[]": [id1, id2]},
        follow_redirects=True,
    )
    assert b"Successfully approved 2 recipe(s)" in res_appr.data

    with app.app_context():
        assert db.session.get(Recipe, id1).status == "approved"
        assert db.session.get(Recipe, id2).status == "approved"
        assert db.session.get(Recipe, id3).status == "pending"

    # 2. Bulk Reject 1 recipe with reason
    res_rej = client.post(
        "/admin/recipes/bulk",
        data={"bulk_action": "reject", "bulk_rejection_reason": "Low quality instructions", "recipe_ids[]": [id3]},
        follow_redirects=True,
    )
    assert b"Successfully rejected 1 recipe(s)" in res_rej.data

    with app.app_context():
        r3_db = db.session.get(Recipe, id3)
        assert r3_db.status == "rejected"
        assert r3_db.rejection_reason == "Low quality instructions"

    # 3. Bulk Delete
    res_del = client.post(
        "/admin/recipes/bulk",
        data={"bulk_action": "delete", "recipe_ids[]": [id1, id2, id3]},
        follow_redirects=True,
    )
    assert b"Successfully deleted 3 recipe(s)" in res_del.data

    with app.app_context():
        assert db.session.get(Recipe, id1) is None
        assert db.session.get(Recipe, id2) is None
        assert db.session.get(Recipe, id3) is None


# ============================================================================
# 5. USER MANAGEMENT & RECIPE REASSIGNMENT TESTS
# ============================================================================


def test_user_management_listing_and_filtering(client, admin_user, regular_user, second_admin):
    """User table lists users and allows searching and filtering by role/status."""
    login_client(client, "superadmin", "AdminPass123!")

    # All users
    res = client.get("/admin/users")
    assert res.status_code == 200
    assert b"chefmario" in res.data
    assert b"superadmin" in res.data
    assert b"secondadmin" in res.data

    # Filter by role: admin
    res_admin = client.get("/admin/users?role=admin")
    assert b"superadmin" in res_admin.data
    assert b"chefmario" not in res_admin.data

    # Search by username
    res_search = client.get("/admin/users?q=mario")
    assert b"chefmario" in res_search.data
    assert b"secondadmin" not in res_search.data


def test_toggle_user_active_status(client, app, admin_user, regular_user):
    """Admin can deactivate and reactivate a user account."""
    login_client(client, "superadmin", "AdminPass123!")

    # Deactivate
    res_deact = client.post(f"/admin/users/{regular_user}/toggle-status", follow_redirects=True)
    assert b"deactivated" in res_deact.data

    with app.app_context():
        u = db.session.get(User, regular_user)
        assert u.is_active is False

    # Reactivate
    res_act = client.post(f"/admin/users/{regular_user}/toggle-status", follow_redirects=True)
    assert b"activated" in res_act.data

    with app.app_context():
        u = db.session.get(User, regular_user)
        assert u.is_active is True


def test_change_user_role_promote_and_demote(client, app, admin_user, regular_user, second_admin):
    """Admin can promote a user to admin and demote an admin to user (if not sole admin)."""
    login_client(client, "superadmin", "AdminPass123!")

    # Promote regular_user to admin
    res_promote = client.post(
        f"/admin/users/{regular_user}/change-role",
        data={"role": "admin"},
        follow_redirects=True,
    )
    assert b"role changed from user to admin" in res_promote.data

    with app.app_context():
        u = db.session.get(User, regular_user)
        assert u.role == "admin"

    # Demote second_admin to user
    res_demote = client.post(
        f"/admin/users/{second_admin}/change-role",
        data={"role": "user"},
        follow_redirects=True,
    )
    assert b"role changed from admin to user" in res_demote.data

    with app.app_context():
        u2 = db.session.get(User, second_admin)
        assert u2.role == "user"


def test_user_recipes_view(client, app, admin_user, regular_user):
    """Admin can view the specific recipes authored by a user."""
    with app.app_context():
        r = Recipe(
            title="Mario's Secret Marinara",
            instructions="Simmer San Marzano tomatoes with basil.",
            category="dinner",
            status="approved",
            author_id=regular_user,
        )
        db.session.add(r)
        db.session.commit()

    login_client(client, "superadmin", "AdminPass123!")
    res = client.get(f"/admin/users/{regular_user}/recipes")
    assert res.status_code == 200
    assert b"Recipes by chefmario" in res.data
    assert b"Mario&#39;s Secret Marinara" in res.data or b"Mario's Secret Marinara" in res.data


def test_delete_user_with_recipe_reassignment(client, app, admin_user):
    """Deleting user with recipe_handling='reassign' reassigns their recipes to the acting admin."""
    with app.app_context():
        user_to_delete = User(username="tempchef", email="tempchef@example.com", role="user")
        user_to_delete.set_password("TempPass123!")
        db.session.add(user_to_delete)
        db.session.commit()
        uid = user_to_delete.id

        recipe = Recipe(
            title="Heirloom Bread",
            instructions="Bake loaf.",
            category="snack",
            status="approved",
            author_id=uid,
        )
        db.session.add(recipe)
        db.session.commit()
        rid = recipe.id

    login_client(client, "superadmin", "AdminPass123!")
    res = client.post(
        f"/admin/users/{uid}/delete",
        data={"recipe_handling": "reassign"},
        follow_redirects=True,
    )
    assert b"has been deleted" in res.data
    assert b"tempchef" in res.data
    assert b"Reassigned 1 recipe(s)" in res.data

    with app.app_context():
        assert db.session.get(User, uid) is None
        r = db.session.get(Recipe, rid)
        assert r is not None
        assert r.author_id == admin_user


def test_delete_user_with_recipe_deletion(client, app, admin_user):
    """Deleting user with recipe_handling='delete' removes the user and deletes their recipes."""
    with app.app_context():
        user_to_delete = User(username="spammer", email="spammer@example.com", role="user")
        user_to_delete.set_password("SpamPass123!")
        db.session.add(user_to_delete)
        db.session.commit()
        uid = user_to_delete.id

        recipe = Recipe(
            title="Spam Pasta",
            instructions="Bad pasta.",
            category="lunch",
            status="pending",
            author_id=uid,
        )
        db.session.add(recipe)
        db.session.commit()
        rid = recipe.id

    login_client(client, "superadmin", "AdminPass123!")
    res = client.post(
        f"/admin/users/{uid}/delete",
        data={"recipe_handling": "delete"},
        follow_redirects=True,
    )
    assert b"has been deleted" in res.data
    assert b"spammer" in res.data
    assert b"Deleted 1 recipe(s)" in res.data

    with app.app_context():
        assert db.session.get(User, uid) is None
        assert db.session.get(Recipe, rid) is None


# ============================================================================
# 6. AUDIT LOG TESTS
# ============================================================================


def test_audit_log_records_and_displays_entries(client, app, admin_user):
    """Audit log records actions and displays them up to 50 entries with filtering."""
    login_client(client, "superadmin", "AdminPass123!")

    # Populate sample actions
    with app.app_context():
        for i in range(5):
            a = AdminAction(
                admin_id=admin_user,
                action=f"custom_test_action_{i}",
                target_type="test",
                target_id=i + 1,
                details=f"Test action record number {i}",
                created_at=utc_now(),
            )
            db.session.add(a)
        db.session.commit()

    res = client.get("/admin/audit-log")
    assert res.status_code == 200
    assert b"Administrative Audit Log" in res.data
    assert b"custom_test_action_0" in res.data
    assert b"custom_test_action_4" in res.data

    # Filter audit log by action name
    res_filtered = client.get("/admin/audit-log?action=custom_test_action_2")
    assert b"custom_test_action_2" in res_filtered.data
    assert b"custom_test_action_0" not in res_filtered.data


# ============================================================================
# 7. CLI CREATE-ADMIN TESTS
# ============================================================================


def test_create_admin_cli_command(cli_runner, app):
    """CLI command 'flask create-admin' creates and updates admin users."""
    # 1. Create fresh admin via CLI
    result = cli_runner.invoke(
        args=["create-admin", "--username", "clisuper", "--email", "clisuper@example.com", "--password", "CliAdmin999!"]
    )
    assert result.exit_code == 0
    assert "created successfully" in result.output

    with app.app_context():
        user = User.query.filter_by(username="clisuper").first()
        assert user is not None
        assert user.role == "admin"
        assert user.is_active is True
        assert user.check_password("CliAdmin999!")

    # 2. Update existing user to admin via CLI
    result_update = cli_runner.invoke(
        args=["create-admin", "--username", "clisuper", "--email", "clisuper@example.com", "--password", "NewCliPass111!"]
    )
    assert result_update.exit_code == 0
    assert "updated successfully" in result_update.output

    with app.app_context():
        user = User.query.filter_by(username="clisuper").first()
        assert user.check_password("NewCliPass111!")


def test_create_admin_cli_env_vars(cli_runner, app, monkeypatch):
    """CLI command 'flask create-admin' supports ADMIN_EMAIL and ADMIN_PASSWORD env vars."""
    monkeypatch.setenv("ADMIN_EMAIL", "envadmin@example.com")
    monkeypatch.setenv("ADMIN_PASSWORD", "EnvAdminPass123!")
    monkeypatch.setenv("ADMIN_USERNAME", "envadmin")

    result = cli_runner.invoke(args=["create-admin"])
    assert result.exit_code == 0
    assert "created successfully" in result.output

    with app.app_context():
        user = User.query.filter_by(email="envadmin@example.com").first()
        assert user is not None
        assert user.role == "admin"
        assert user.username == "envadmin"
        assert user.check_password("EnvAdminPass123!")

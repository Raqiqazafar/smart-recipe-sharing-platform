import io
import pytest
from PIL import Image
from werkzeug.datastructures import FileStorage
from app import create_app, db
from app.models import User, Recipe, Ingredient, RecipeIngredient, Rating
from app.services.blob_storage import ImageStorageService, storage_service
from app.services.search import smart_ingredient_search


@pytest.fixture
def app(tmp_path):
    """Create and configure a testing application instance with temporary uploads folder."""
    app = create_app("testing")
    app.config["UPLOAD_FOLDER"] = str(tmp_path / "uploads")
    app.config["AZURE_STORAGE_CONNECTION_STRING"] = None  # Ensure local fallback

    with app.app_context():
        db.create_all()
        yield app
        db.session.remove()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def create_sample_image(format="JPEG", size=(100, 100), color="red") -> io.BytesIO:
    """Helper to generate an in-memory test image."""
    buf = io.BytesIO()
    img = Image.new("RGB", size, color=color)
    img.save(buf, format=format)
    buf.seek(0)
    return buf


# ============================================================================
# 1. IMAGE STORAGE SERVICE TESTS (LOCAL FALLBACK & VALIDATION)
# ============================================================================


def test_image_storage_validation_and_local_upload(app):
    """Test image storage service validates extensions, size, and saves locally in dev mode."""
    with app.app_context():
        service = ImageStorageService()

        # 1. Valid JPEG image
        buf = create_sample_image(format="JPEG")
        fs = FileStorage(stream=buf, filename="chef_pasta.jpg", content_type="image/jpeg")
        url = service.upload_image(fs)
        assert url.startswith("/static/uploads/")
        assert url.endswith(".jpg")

        # Verify local file exists
        filename = url.split("/")[-1]
        local_path = service.local_upload_folder / filename
        assert local_path.exists()

        # 2. Delete image
        deleted = service.delete_image(url)
        assert deleted is True
        assert not local_path.exists()

        # 3. Invalid extension (.txt)
        bad_fs = FileStorage(
            stream=io.BytesIO(b"malicious script"),
            filename="hack.txt",
            content_type="text/plain",
        )
        is_valid, err = service.validate_image_file(bad_fs)
        assert is_valid is False
        assert "Unsupported file type" in err

        # 4. Corrupt image file (.png extension with bad content)
        corrupt_fs = FileStorage(
            stream=io.BytesIO(b"not an image binary"),
            filename="broken.png",
            content_type="image/png",
        )
        is_valid_c, err_c = service.validate_image_file(corrupt_fs)
        assert is_valid_c is False
        assert "not a valid image" in err_c


# ============================================================================
# 2. RECIPE SUBMIT / EDIT / DELETE TESTS
# ============================================================================


def test_submit_recipe_status_pending(client, app):
    """Requirement: New recipes are saved with status = 'pending'."""
    with app.app_context():
        user = User(username="gourmet_chef", email="chef@example.com")
        user.set_password("ChefPass123")
        db.session.add(user)
        db.session.commit()

    # Login
    client.post(
        "/auth/login",
        data={"username_or_email": "gourmet_chef", "password": "ChefPass123"},
        follow_redirects=True,
    )

    # Submit recipe with image and dynamic ingredients
    image_buf = create_sample_image(format="PNG")
    res = client.post(
        "/recipes/create",
        data={
            "title": "Avocado Sourdough Toast",
            "description": "Crispy sourdough topped with seasoned smashed avocado.",
            "category": "breakfast",
            "cuisine": "American",
            "difficulty": "easy",
            "prep_time_minutes": "10",
            "cook_time_minutes": "5",
            "servings": "2",
            "instructions": "1. Toast sourdough slices.\n2. Mash ripe avocado with lime.\n3. Spread over toast.",
            "image": (image_buf, "avocado.png"),
            "ingredient_name[]": ["Sourdough Bread", "Ripe Avocado", "Lime"],
            "ingredient_quantity[]": ["2", "1", "0.5"],
            "ingredient_unit[]": ["slices", "piece", "whole"],
            "ingredient_notes[]": ["thick cut", "mashed", "juiced"],
        },
        follow_redirects=True,
    )
    assert res.status_code == 200
    assert b"pending moderation review" in res.data

    with app.app_context():
        r = Recipe.query.filter_by(title="Avocado Sourdough Toast").first()
        assert r is not None
        # MUST be pending
        assert r.status == "pending"
        assert r.category == "breakfast"
        assert r.cuisine == "American"
        assert r.difficulty == "easy"
        assert r.total_time_minutes == 15
        assert len(r.ingredients) == 3
        assert r.image_url is not None
        assert r.image_url.endswith(".png")


def test_edit_approved_recipe_resets_status_to_pending(client, app):
    """Requirement: Editing an approved recipe resets its status to 'pending'."""
    with app.app_context():
        author = User(username="baker_sam", email="sam@example.com")
        author.set_password("SamPass123")
        db.session.add(author)
        db.session.commit()

        recipe = Recipe(
            title="French Croissant",
            description="Laminated butter pastry",
            category="breakfast",
            difficulty="hard",
            instructions="Fold butter into dough and bake.",
            status="approved",  # Currently approved!
            author_id=author.id,
        )
        db.session.add(recipe)
        db.session.commit()
        recipe_id = recipe.id

    # Login as author
    client.post(
        "/auth/login",
        data={"username_or_email": "baker_sam", "password": "SamPass123"},
        follow_redirects=True,
    )

    # Edit recipe
    res = client.post(
        f"/recipes/{recipe_id}/edit",
        data={
            "title": "Authentic French Croissant",
            "description": "Traditional 27-layer butter pastry",
            "category": "breakfast",
            "cuisine": "French",
            "difficulty": "hard",
            "prep_time_minutes": "120",
            "cook_time_minutes": "20",
            "servings": "6",
            "instructions": "Roll out, laminate butter, chill, and bake.",
            "ingredient_name[]": ["French Bread Flour", "Grassfed Butter"],
            "ingredient_quantity[]": ["500", "250"],
            "ingredient_unit[]": ["g", "g"],
            "ingredient_notes[]": ["T55", "cold"],
        },
        follow_redirects=True,
    )
    assert res.status_code == 200

    with app.app_context():
        updated = db.session.get(Recipe, recipe_id)
        assert updated.title == "Authentic French Croissant"
        assert updated.cuisine == "French"
        # Crucial security rule: status reset to pending!
        assert updated.status == "pending"
        assert updated.reviewed_by is None


def test_users_can_edit_or_delete_only_their_own_recipes(client, app):
    """Requirement: Users can edit or delete only their own recipes."""
    with app.app_context():
        user1 = User(username="user_one", email="u1@example.com")
        user1.set_password("Pass12345")
        user2 = User(username="user_two", email="u2@example.com")
        user2.set_password("Pass12345")
        db.session.add_all([user1, user2])
        db.session.commit()

        r1 = Recipe(
            title="User One Secret Sauce",
            instructions="Secret steps",
            category="dinner",
            status="approved",
            author_id=user1.id,
        )
        db.session.add(r1)
        db.session.commit()
        r1_id = r1.id

    # Login as user2 (different user)
    client.post(
        "/auth/login",
        data={"username_or_email": "user_two", "password": "Pass12345"},
        follow_redirects=True,
    )

    # Attempt to edit user1's recipe -> 403 Forbidden
    res_edit = client.get(f"/recipes/{r1_id}/edit")
    assert res_edit.status_code == 403

    # Attempt to delete user1's recipe -> 403 Forbidden
    res_del = client.post(f"/recipes/{r1_id}/delete")
    assert res_del.status_code == 403

    # Recipe still exists in DB
    with app.app_context():
        assert db.session.get(Recipe, r1_id) is not None


# ============================================================================
# 3. PUBLIC BROWSING & UNAPPROVED RECIPES SECURITY TESTS
# ============================================================================


def test_public_pages_never_show_unapproved_recipes(client, app):
    """Requirement: Never show unapproved recipes on public pages."""
    with app.app_context():
        author = User(username="author_public", email="public@example.com")
        author.set_password("Pass12345")
        db.session.add(author)
        db.session.commit()

        approved_recipe = Recipe(
            title="Approved Delicious Pasta",
            instructions="Boil and eat.",
            category="dinner",
            cuisine="Italian",
            status="approved",
            author_id=author.id,
        )
        pending_recipe = Recipe(
            title="Secret Unapproved Draft",
            instructions="Draft steps.",
            category="dinner",
            cuisine="Italian",
            status="pending",
            author_id=author.id,
        )
        rejected_recipe = Recipe(
            title="Rejected Bad Stew",
            instructions="Burnt steps.",
            category="dinner",
            status="rejected",
            author_id=author.id,
        )
        db.session.add_all([approved_recipe, pending_recipe, rejected_recipe])
        db.session.commit()
        pending_id = pending_recipe.id

    # 1. Home page must show approved recipe but NOT pending or rejected
    res_home = client.get("/")
    assert res_home.status_code == 200
    assert b"Approved Delicious Pasta" in res_home.data
    assert b"Secret Unapproved Draft" not in res_home.data
    assert b"Rejected Bad Stew" not in res_home.data

    # 2. Browse page must show approved recipe but NOT pending or rejected
    res_browse = client.get("/recipes/browse")
    assert res_browse.status_code == 200
    assert b"Approved Delicious Pasta" in res_browse.data
    assert b"Secret Unapproved Draft" not in res_browse.data
    assert b"Rejected Bad Stew" not in res_browse.data

    # 3. Direct detail access to pending recipe by anonymous user returns 404
    res_detail = client.get(f"/recipes/{pending_id}")
    assert res_detail.status_code == 404


def test_browse_filters_and_sorting(client, app):
    """Test filtering by category, cuisine, difficulty, max_time and sorting."""
    with app.app_context():
        chef = User(username="master_chef", email="master@example.com")
        chef.set_password("MasterPass1")
        db.session.add(chef)
        db.session.commit()

        r1 = Recipe(
            title="Quick Guacamole",
            instructions="Mash avocados with lime and salt.",
            category="snack",
            cuisine="Mexican",
            difficulty="easy",
            prep_time_minutes=5,
            cook_time_minutes=0,  # total 5
            status="approved",
            author_id=chef.id,
        )
        r2 = Recipe(
            title="Slow Braised Beef Stew",
            instructions="Sear beef and simmer slowly for hours.",
            category="dinner",
            cuisine="French",
            difficulty="hard",
            prep_time_minutes=30,
            cook_time_minutes=180,  # total 210
            status="approved",
            author_id=chef.id,
        )
        db.session.add_all([r1, r2])
        db.session.commit()

        # Add 5-star rating to r1
        rating = Rating(recipe_id=r1.id, user_id=chef.id, score=5)
        db.session.add(rating)
        db.session.commit()

    # Filter by category=snack
    res_cat = client.get("/recipes/browse?category=snack")
    assert b"Quick Guacamole" in res_cat.data
    assert b"Slow Braised Beef Stew" not in res_cat.data

    # Filter by max_time=30 mins
    res_time = client.get("/recipes/browse?max_time=30")
    assert b"Quick Guacamole" in res_time.data
    assert b"Slow Braised Beef Stew" not in res_time.data

    # Sort by top_rated
    res_sort = client.get("/recipes/browse?sort=top_rated")
    assert res_sort.status_code == 200
    assert b"Quick Guacamole" in res_sort.data


# ============================================================================
# 4. SMART INGREDIENT SEARCH TESTS
# ============================================================================


def test_smart_ingredient_search_engine(app):
    """Requirement: Ranked by match percentage = matched / total recipe ingredients.
    Show 'You have X of Y ingredients' and list missing ingredients.
    """
    with app.app_context():
        user = User(username="search_tester", email="tester@example.com")
        user.set_password("TestPass1")
        db.session.add(user)
        db.session.commit()

        # Recipe 1: 3 ingredients (eggs, milk, sugar)
        pancake = Recipe(
            title="Fluffy Pancakes",
            instructions="Whisk and cook on griddle.",
            category="breakfast",
            status="approved",
            author_id=user.id,
        )
        ing_egg = Ingredient(name="Eggs")
        ing_milk = Ingredient(name="Milk")
        ing_sugar = Ingredient(name="Sugar")
        db.session.add_all([pancake, ing_egg, ing_milk, ing_sugar])
        db.session.commit()

        for ing in [ing_egg, ing_milk, ing_sugar]:
            db.session.add(RecipeIngredient(recipe_id=pancake.id, ingredient_id=ing.id))

        # Recipe 2: 4 ingredients (eggs, milk, sugar, vanilla)
        custard = Recipe(
            title="Vanilla Custard",
            instructions="Simmer and thicken.",
            category="dessert",
            status="approved",
            author_id=user.id,
        )
        ing_vanilla = Ingredient(name="Vanilla Bean")
        db.session.add_all([custard, ing_vanilla])
        db.session.commit()

        for ing in [ing_egg, ing_milk, ing_sugar, ing_vanilla]:
            db.session.add(RecipeIngredient(recipe_id=custard.id, ingredient_id=ing.id))

        # Recipe 3 (Unapproved draft): should never be returned!
        draft_recipe = Recipe(
            title="Draft Pancake",
            instructions="Draft",
            category="breakfast",
            status="pending",
            author_id=user.id,
        )
        db.session.add(draft_recipe)
        db.session.commit()
        db.session.add(RecipeIngredient(recipe_id=draft_recipe.id, ingredient_id=ing_egg.id))
        db.session.commit()

        # User has: eggs, milk, sugar
        results = smart_ingredient_search(available_ingredients="eggs, milk, sugar")

        # Fluffy Pancakes has 3 of 3 (100% match)
        # Vanilla Custard has 3 of 4 (75% match, missing vanilla bean)
        assert len(results) == 2
        assert results[0]["recipe"].title == "Fluffy Pancakes"
        assert results[0]["match_percentage"] == 100.0
        assert results[0]["matched_count"] == 3
        assert results[0]["total_count"] == 3
        assert len(results[0]["missing_ingredients"]) == 0

        assert results[1]["recipe"].title == "Vanilla Custard"
        assert results[1]["match_percentage"] == 75.0
        assert results[1]["matched_count"] == 3
        assert results[1]["total_count"] == 4
        assert "Vanilla Bean" in results[1]["missing_ingredients"]

        # Ensure pending recipe was excluded
        titles = [r["recipe"].title for r in results]
        assert "Draft Pancake" not in titles


def test_smart_ingredient_search_page_ui(client, app):
    """Test search endpoint /recipes/search renders UI with match ratios and tags."""
    with app.app_context():
        user = User(username="ui_chef", email="ui@example.com")
        user.set_password("Pass1234")
        db.session.add(user)
        db.session.commit()

        r = Recipe(
            title="Garlic Tomato Pasta",
            instructions="Cook pasta and toss with sauce.",
            category="dinner",
            status="approved",
            author_id=user.id,
        )
        i1 = Ingredient(name="Pasta")
        i2 = Ingredient(name="Garlic")
        i3 = Ingredient(name="Tomato")
        db.session.add_all([r, i1, i2, i3])
        db.session.commit()

        for item in [i1, i2, i3]:
            db.session.add(RecipeIngredient(recipe_id=r.id, ingredient_id=item.id))
        db.session.commit()

    # Search with partial match (user has garlic and tomato, missing pasta)
    res = client.get("/recipes/search?ingredients=garlic,tomato")
    assert res.status_code == 200
    assert b"Garlic Tomato Pasta" in res.data
    assert b"You have 2 of 3 ingredients" in res.data
    assert b"66.7% Match" in res.data
    assert b"Missing" in res.data


# ============================================================================
# 5. RECIPE DETAIL & PRINT VIEW TESTS
# ============================================================================


def test_recipe_detail_and_print_views(client, app):
    """Test detail and print-friendly views render accurately."""
    with app.app_context():
        chef = User(username="pastry_chef", email="pastry@example.com")
        chef.set_password("Pastry123")
        db.session.add(chef)
        db.session.commit()

        recipe = Recipe(
            title="Lemon Meringue Tart",
            description="Crisp sweet crust filled with zesty lemon curd.",
            category="dessert",
            cuisine="French",
            difficulty="medium",
            prep_time_minutes=45,
            cook_time_minutes=25,
            servings=8,
            instructions="1. Blind bake the tart shell.\n2. Whisk lemon curd.\n3. Whip egg whites with sugar.",
            status="approved",
            author_id=chef.id,
        )
        lemon = Ingredient(name="Meyer Lemons")
        db.session.add_all([recipe, lemon])
        db.session.commit()

        db.session.add(
            RecipeIngredient(
                recipe_id=recipe.id,
                ingredient_id=lemon.id,
                quantity=4.0,
                unit="pieces",
                notes="zested and juiced",
            )
        )
        db.session.commit()
        recipe_id = recipe.id

    # 1. Detail page
    res_detail = client.get(f"/recipes/{recipe_id}")
    assert res_detail.status_code == 200
    assert b"Lemon Meringue Tart" in res_detail.data
    assert b"Meyer Lemons" in res_detail.data
    assert b"Save to Cookbook" in res_detail.data

    # 2. Print view
    res_print = client.get(f"/recipes/{recipe_id}/print")
    assert res_print.status_code == 200
    assert b"Lemon Meringue Tart" in res_print.data
    assert b"Meyer Lemons" in res_print.data
    assert b"Blind bake the tart shell" in res_print.data
    assert b"Print Preview" in res_print.data

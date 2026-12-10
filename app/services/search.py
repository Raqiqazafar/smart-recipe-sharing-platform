import re
from typing import List, Dict, Any, Optional
from sqlalchemy.orm import joinedload
from app.models import Recipe, RecipeIngredient, Ingredient, attach_rating_stats


# Roman-Urdu / Hindi -> English ingredient names so users can type either.
INGREDIENT_SYNONYMS = {
    "aloo": "potato", "alu": "potato",
    "pyaz": "onion", "pyaaz": "onion",
    "tamatar": "tomato", "timatar": "tomato",
    "anda": "egg", "ande": "egg", "unda": "egg",
    "murghi": "chicken", "murgh": "chicken",
    "chawal": "rice",
    "doodh": "milk", "dudh": "milk",
    "dahi": "yogurt", "curd": "yogurt",
    "makhan": "butter",
    "cheeni": "sugar", "chini": "sugar",
    "namak": "salt",
    "adrak": "ginger",
    "lehsan": "garlic", "lahsun": "garlic",
    "hari mirch": "green chili", "mirch": "chili", "mirchi": "chili",
    "dhaniya": "coriander", "haldi": "turmeric", "zeera": "cumin", "jeera": "cumin",
    "atta": "flour", "aata": "flour", "maida": "flour",
    "paneer": "cottage cheese", "ghee": "ghee", "chai": "tea",
    "gajar": "carrot", "matar": "peas", "palak": "spinach", "gobi": "cauliflower",
    "nimbu": "lemon", "limu": "lemon", "tel": "oil",
    "daal": "lentil", "dal": "lentil",
}

# Words too generic to count as a match on their own ("powder", "oil", ...).
GENERIC_WORDS = {
    "fresh", "chopped", "sliced", "diced", "ground", "powder", "oil", "sauce",
    "large", "small", "medium", "whole", "boneless", "of", "and", "or", "a",
    "the", "to", "taste", "cup", "cups", "pinch", "red", "green", "white",
}


def normalize_ingredient_name(name: str) -> str:
    """Normalize ingredient name by lowercasing and stripping punctuation/whitespace."""
    return re.sub(r"[^\w\s]", "", name).strip().lower()


def _singular(word: str) -> str:
    """Very small singularizer: tomatoes->tomato, eggs->egg, cherries->cherry."""
    if len(word) > 4 and word.endswith("ies"):
        return word[:-3] + "y"
    if len(word) > 4 and word.endswith("oes"):
        return word[:-2]
    if len(word) > 3 and word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def _canonical(text: str) -> str:
    """Normalize text, translate synonyms and singularize every word."""
    norm = normalize_ingredient_name(text)
    if norm in INGREDIENT_SYNONYMS:
        norm = INGREDIENT_SYNONYMS[norm]
    words = [INGREDIENT_SYNONYMS.get(w, w) for w in norm.split()]
    return " ".join(_singular(w) for w in " ".join(words).split())


def is_ingredient_match(recipe_ingredient_name: str, user_input_item: str) -> bool:
    """Match user input against a recipe ingredient name.

    Handles plurals (egg/eggs), word boundaries (egg != eggplant),
    Roman-Urdu synonyms (aloo -> potato) and ignores generic words.
    """
    norm_recipe = _canonical(recipe_ingredient_name)
    norm_user = _canonical(user_input_item)

    if not norm_recipe or not norm_user:
        return False

    if norm_user == norm_recipe:
        return True

    # Whole-word phrase containment either way (garlic in "garlic clove").
    if re.search(rf"\b{re.escape(norm_user)}\b", norm_recipe):
        return True
    if re.search(rf"\b{re.escape(norm_recipe)}\b", norm_user):
        return True

    # Word overlap, ignoring generic words ("chili powder" != "cumin powder").
    recipe_words = set(norm_recipe.split()) - GENERIC_WORDS
    user_words = set(norm_user.split()) - GENERIC_WORDS
    return bool(recipe_words & user_words)


def smart_ingredient_search(
    available_ingredients: Optional[List[str] | str] = None,
    text_query: Optional[str] = None,
    category: Optional[str] = None,
    cuisine: Optional[str] = None,
    difficulty: Optional[str] = None,
    max_time: Optional[int] = None,
) -> List[Dict[str, Any]]:
    """Smart Ingredient Search ranked by match percentage = matched / total ingredients.

    Never includes unapproved recipes (status must be 'approved').

    Args:
        available_ingredients: Comma-separated string or list of ingredient names.
        text_query: Plain text query searching recipe titles or descriptions.
        category: Optional category filter.
        cuisine: Optional cuisine filter.
        difficulty: Optional difficulty filter.
        max_time: Maximum total time (prep + cook).

    Returns:
        List of dictionaries with recipe object, matched_count, total_count,
        match_percentage, missing_ingredients, and matched_ingredients.
    """
    # Parse available ingredients
    parsed_user_ingredients: List[str] = []
    if available_ingredients:
        if isinstance(available_ingredients, str):
            # Split comma, semicolon or newline
            raw_tokens = re.split(r"[,;\n]+", available_ingredients)
            parsed_user_ingredients = [
                token.strip() for token in raw_tokens if token.strip()
            ]
        elif isinstance(available_ingredients, (list, set, tuple)):
            parsed_user_ingredients = [
                str(item).strip() for item in available_ingredients if str(item).strip()
            ]

    # Query approved recipes only with eager loading of ingredients
    query = (
        Recipe.query.filter(Recipe.status == "approved")
        .options(
            joinedload(Recipe.ingredients).joinedload(RecipeIngredient.ingredient),
            joinedload(Recipe.author),
        )
    )

    if text_query:
        search_filter = f"%{text_query.strip()}%"
        query = query.filter(
            (Recipe.title.ilike(search_filter))
            | (Recipe.description.ilike(search_filter))
        )

    if category:
        query = query.filter(Recipe.category.ilike(category.strip()))

    if cuisine:
        query = query.filter(Recipe.cuisine.ilike(cuisine.strip()))

    if difficulty:
        query = query.filter(Recipe.difficulty.ilike(difficulty.strip()))

    candidates = query.all()
    attach_rating_stats(candidates)

    results: List[Dict[str, Any]] = []

    for recipe in candidates:
        # Check max total time filter if specified
        if max_time is not None and max_time > 0:
            if recipe.total_time_minutes > max_time:
                continue

        recipe_items = recipe.ingredients
        total_count = len(recipe_items)

        matched_items: List[str] = []
        missing_items: List[str] = []

        if parsed_user_ingredients and total_count > 0:
            for ri in recipe_items:
                ing_name = ri.ingredient.name if ri.ingredient else ""
                matched = any(
                    is_ingredient_match(ing_name, user_ing)
                    for user_ing in parsed_user_ingredients
                )
                if matched:
                    matched_items.append(ing_name)
                else:
                    missing_items.append(ing_name)

            matched_count = len(matched_items)
            match_percentage = round((matched_count / total_count) * 100, 1)

            # If user specified ingredient search, only return recipes that match at least 1 ingredient
            if matched_count == 0 and not text_query:
                continue
        else:
            # If no ingredient search was specified, total ingredients are listed as available
            matched_count = total_count
            match_percentage = 100.0 if total_count > 0 else 0.0
            matched_items = [ri.ingredient.name for ri in recipe_items if ri.ingredient]
            missing_items = []

        results.append(
            {
                "recipe": recipe,
                "matched_count": matched_count,
                "total_count": total_count,
                "match_percentage": match_percentage,
                "missing_ingredients": missing_items,
                "matched_ingredients": matched_items,
            }
        )

    # Sort results
    if parsed_user_ingredients:
        # Rank primarily by match percentage descending, then by fewest missing ingredients, then rating
        results.sort(
            key=lambda x: (
                x["match_percentage"],
                -len(x["missing_ingredients"]),
                x["recipe"].average_rating,
                x["recipe"].created_at,
            ),
            reverse=True,
        )
    else:
        # Sort by creation date descending
        results.sort(
            key=lambda x: (x["recipe"].created_at or 0),
            reverse=True,
        )

    return results

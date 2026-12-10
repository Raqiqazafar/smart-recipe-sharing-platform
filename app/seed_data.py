"""Demo content for the Smart Recipe & Cookbook Sharing Platform.

Creates 3 demo chef accounts, 16 approved recipes (with colourful SVG cover images),
a few ratings and comments, so the website looks complete for demos.

Safe to run more than once: recipes whose title already exists are skipped.
Run with:  python seed_recipes.py
"""
from datetime import datetime, timezone
from html import escape
from pathlib import Path

from . import db
from .models import Comment, Ingredient, Rating, Recipe, RecipeIngredient, User

DEMO_PASSWORD = "Chef1234!"
DEMO_CHEFS = [
    ("chef_ayesha", "ayesha@smartrecipe.demo"),
    ("chef_bilal", "bilal@smartrecipe.demo"),
    ("chef_sana", "sana@smartrecipe.demo"),
]

CATEGORY_COLORS = {
    "breakfast": ("#fbbf24", "#f97316"),
    "lunch": ("#a3e635", "#15803d"),
    "dinner": ("#f87171", "#9a3412"),
    "dessert": ("#f472b6", "#7e22ce"),
    "snack": ("#fb923c", "#b45309"),
    "drink": ("#22d3ee", "#1d4ed8"),
}

# (title, slug, emoji, category, cuisine, difficulty, prep, cook, servings, description, ingredients, steps)
# ingredient = (name, quantity, unit)
RECIPES = [
    ("Chicken Karahi", "chicken-karahi", "🍗", "dinner", "Pakistani", "medium", 15, 35, 4,
     "A bold, tomato-rich wok curry with ginger, green chilies and fresh coriander. Best with hot naan.",
     [("chicken", 1000, "g"), ("tomato", 6, ""), ("ginger", 2, "tbsp"), ("garlic", 2, "tbsp"),
      ("green chili", 4, ""), ("yogurt", 0.5, "cup"), ("cooking oil", 0.5, "cup"), ("coriander", 1, "cup"), ("salt", 1.5, "tsp")],
     ["Heat the oil in a wok and fry ginger and garlic for one minute.",
      "Add chicken and cook on high heat until it turns white and lightly golden.",
      "Add chopped tomatoes, salt and yogurt. Cover and cook until the tomatoes break down and oil separates.",
      "Add green chilies and cook uncovered for 10 minutes until the gravy thickens.",
      "Garnish with fresh coriander and julienned ginger. Serve hot with naan."]),

    ("Chicken Biryani", "chicken-biryani", "🍛", "dinner", "Pakistani", "hard", 40, 60, 6,
     "Fragrant layered rice with spiced chicken, fried onions and saffron milk. A true showstopper.",
     [("basmati rice", 500, "g"), ("chicken", 800, "g"), ("onion", 4, ""), ("yogurt", 1, "cup"),
      ("tomato", 3, ""), ("ginger", 2, "tbsp"), ("garlic", 2, "tbsp"), ("milk", 0.25, "cup"), ("cooking oil", 0.5, "cup"), ("salt", 2, "tsp")],
     ["Soak the rice for 30 minutes, then parboil with whole spices until 70% cooked.",
      "Fry sliced onions in oil until deep golden. Keep half aside for layering.",
      "Cook chicken with ginger, garlic, yogurt, tomatoes and salt until tender with a thick masala.",
      "Layer the rice over the chicken, top with fried onions, mint and saffron-infused milk.",
      "Seal the pot and cook on low heat (dum) for 20 minutes. Gently mix and serve."]),

    ("Aloo Paratha", "aloo-paratha", "🫓", "breakfast", "Pakistani", "medium", 25, 15, 4,
     "Crispy, buttery flatbread stuffed with spiced mashed potato. The ultimate weekend breakfast.",
     [("flour", 2, "cup"), ("potato", 4, ""), ("green chili", 2, ""), ("coriander", 0.25, "cup"),
      ("butter", 3, "tbsp"), ("salt", 1, "tsp"), ("water", 0.75, "cup")],
     ["Knead the flour, water and a pinch of salt into a soft dough. Rest for 20 minutes.",
      "Boil and mash the potatoes. Mix with chopped chili, coriander and salt.",
      "Roll a dough ball, place a spoon of filling in the centre, seal and roll out gently.",
      "Cook on a hot griddle with butter until golden brown on both sides.",
      "Serve hot with yogurt, pickle or a cup of chai."]),

    ("Dal Tadka", "dal-tadka", "🍲", "lunch", "Indian", "easy", 10, 30, 4,
     "Creamy yellow lentils finished with a sizzling garlic and cumin tempering.",
     [("lentils", 1, "cup"), ("onion", 1, ""), ("tomato", 2, ""), ("garlic", 4, ""),
      ("cumin", 1, "tsp"), ("turmeric", 0.5, "tsp"), ("butter", 2, "tbsp"), ("salt", 1, "tsp"), ("water", 3, "cup")],
     ["Boil lentils with turmeric, salt and water until completely soft.",
      "Saute onion and tomato in a pan until mushy, then stir into the lentils.",
      "Heat butter, crackle cumin and fry sliced garlic until golden.",
      "Pour the tadka over the dal and serve with rice or roti."]),

    ("Chapli Kebab", "chapli-kebab", "🍖", "snack", "Pakistani", "medium", 20, 15, 6,
     "Juicy, crunchy-edged beef patties from Peshawar loaded with tomato, pomegranate seeds and coriander.",
     [("beef mince", 500, "g"), ("onion", 1, ""), ("tomato", 2, ""), ("green chili", 3, ""),
      ("coriander", 0.5, "cup"), ("egg", 1, ""), ("flour", 2, "tbsp"), ("cooking oil", 1, "cup"), ("salt", 1, "tsp")],
     ["Mix the mince with chopped onion, tomato, chili, coriander, egg, flour and salt.",
      "Rest the mixture for 30 minutes, then shape into flat round patties.",
      "Shallow fry in hot oil for 4 to 5 minutes per side until crisp and browned.",
      "Serve with naan, mint chutney and sliced onion."]),

    ("Fluffy Pancakes", "fluffy-pancakes", "🥞", "breakfast", "American", "easy", 10, 15, 4,
     "Light, golden stacks that come together in minutes. Top with honey, berries or maple syrup.",
     [("flour", 1.5, "cup"), ("milk", 1.25, "cup"), ("egg", 1, ""), ("sugar", 2, "tbsp"),
      ("baking powder", 2, "tsp"), ("butter", 3, "tbsp"), ("salt", 0.25, "tsp")],
     ["Whisk the flour, sugar, baking powder and salt together.",
      "Add milk, egg and melted butter. Stir until just combined (a few lumps are fine).",
      "Pour small ladles of batter onto a lightly buttered pan over medium heat.",
      "Flip when bubbles form on top and cook until golden. Serve warm."]),

    ("Creamy Pasta Alfredo", "creamy-pasta-alfredo", "🍝", "dinner", "Italian", "easy", 10, 20, 3,
     "Silky garlic-parmesan sauce coating tender pasta. Ready in under 30 minutes.",
     [("pasta", 250, "g"), ("cream", 1, "cup"), ("butter", 3, "tbsp"), ("garlic", 3, ""),
      ("parmesan", 0.75, "cup"), ("black pepper", 0.5, "tsp"), ("salt", 1, "tsp")],
     ["Boil the pasta in salted water until al dente. Reserve a cup of the pasta water.",
      "Melt butter and saute garlic for 30 seconds.",
      "Add cream and simmer gently for 3 minutes, then stir in parmesan until smooth.",
      "Toss in the pasta, loosen with pasta water if needed, and finish with black pepper."]),

    ("Fudgy Chocolate Brownies", "chocolate-brownies", "🍫", "dessert", "American", "medium", 15, 25, 9,
     "Rich, dense brownies with a crackly top and a gooey centre.",
     [("dark chocolate", 200, "g"), ("butter", 150, "g"), ("sugar", 1, "cup"), ("egg", 3, ""),
      ("flour", 0.75, "cup"), ("cocoa powder", 0.25, "cup"), ("salt", 0.25, "tsp")],
     ["Preheat the oven to 175 C and line a square baking tin.",
      "Melt chocolate and butter together, then whisk in the sugar and eggs.",
      "Fold in flour, cocoa and salt until just combined.",
      "Bake for 22 to 25 minutes. Cool completely before slicing."]),

    ("Mango Lassi", "mango-lassi", "🥭", "drink", "Indian", "easy", 5, 0, 2,
     "A chilled, creamy yogurt and mango drink that is perfect for hot summer days.",
     [("mango", 2, ""), ("yogurt", 1, "cup"), ("milk", 0.5, "cup"), ("sugar", 2, "tbsp"), ("ice", 1, "cup")],
     ["Peel and chop the mangoes.",
      "Blend mango, yogurt, milk, sugar and ice until perfectly smooth.",
      "Pour into tall glasses and serve immediately."]),

    ("Masala Chai", "masala-chai", "🍵", "drink", "Pakistani", "easy", 5, 10, 2,
     "Strong, aromatic tea simmered with cardamom, ginger and milk.",
     [("water", 1, "cup"), ("milk", 1, "cup"), ("tea leaves", 2, "tsp"), ("cardamom", 3, ""),
      ("ginger", 1, "tsp"), ("sugar", 2, "tsp")],
     ["Boil the water with crushed cardamom and ginger for 2 minutes.",
      "Add tea leaves and simmer for 2 more minutes.",
      "Pour in the milk and sugar, bring to a boil, and simmer until rich and golden.",
      "Strain into cups and serve hot."]),

    ("Veg Fried Rice", "veg-fried-rice", "🍚", "lunch", "Chinese", "easy", 10, 15, 3,
     "Wok-tossed rice with crunchy vegetables and soy sauce. A quick way to use leftover rice.",
     [("rice", 3, "cup"), ("carrot", 1, ""), ("cabbage", 1, "cup"), ("spring onion", 3, ""),
      ("garlic", 2, ""), ("soy sauce", 2, "tbsp"), ("cooking oil", 2, "tbsp"), ("black pepper", 0.5, "tsp"), ("egg", 2, "")],
     ["Heat oil in a wok on high heat and scramble the eggs. Set aside.",
      "Stir fry garlic, carrot and cabbage for 2 minutes so they stay crunchy.",
      "Add cooked rice, soy sauce and pepper. Toss for 3 minutes.",
      "Fold in the eggs and spring onion and serve hot."]),

    ("Chicken Club Sandwich", "chicken-club-sandwich", "🥪", "snack", "American", "easy", 15, 10, 2,
     "Triple-decker toasted sandwich with grilled chicken, egg, lettuce and tomato.",
     [("bread", 6, "slices"), ("chicken", 200, "g"), ("egg", 2, ""), ("lettuce", 4, "leaves"),
      ("tomato", 1, ""), ("mayonnaise", 3, "tbsp"), ("butter", 1, "tbsp"), ("black pepper", 0.5, "tsp")],
     ["Season and pan-grill the chicken, then slice thinly. Fry the eggs.",
      "Toast the bread and spread with mayonnaise.",
      "Layer chicken, egg, lettuce and tomato between three slices per sandwich.",
      "Secure with toothpicks, cut diagonally and serve with fries."]),

    ("Kheer (Rice Pudding)", "kheer", "🍮", "dessert", "Pakistani", "easy", 10, 45, 6,
     "Slow-cooked creamy rice pudding flavoured with cardamom and topped with pistachios.",
     [("milk", 1, "l"), ("rice", 0.5, "cup"), ("sugar", 0.5, "cup"), ("cardamom", 4, ""), ("pistachio", 2, "tbsp")],
     ["Wash the rice and soak for 15 minutes.",
      "Bring the milk to a boil, add rice and cardamom, and simmer on low heat, stirring often.",
      "Cook for 40 minutes until thick and creamy, then stir in the sugar.",
      "Chill and serve topped with chopped pistachios."]),

    ("Classic French Omelette", "french-omelette", "🍳", "breakfast", "French", "easy", 5, 5, 1,
     "Soft, silky and perfectly folded. A five-minute breakfast that tastes like a cafe.",
     [("egg", 3, ""), ("butter", 1, "tbsp"), ("salt", 0.25, "tsp"), ("black pepper", 0.25, "tsp"), ("coriander", 1, "tbsp")],
     ["Beat the eggs with salt and pepper until fully blended.",
      "Melt butter in a non-stick pan over medium-low heat.",
      "Pour in the eggs, stir gently, then let them set into a soft layer.",
      "Sprinkle herbs, fold into thirds and slide onto a plate."]),

    ("Chicken Shawarma Wrap", "chicken-shawarma-wrap", "🌯", "lunch", "Middle Eastern", "medium", 20, 15, 4,
     "Spiced, juicy chicken wrapped with garlic sauce, pickles and fresh vegetables.",
     [("chicken", 500, "g"), ("yogurt", 0.5, "cup"), ("garlic", 4, ""), ("lemon", 1, ""),
      ("tortilla", 4, ""), ("cucumber", 1, ""), ("tomato", 2, ""), ("cumin", 1, "tsp"), ("paprika", 1, "tsp")],
     ["Marinate sliced chicken with yogurt, garlic, lemon, cumin and paprika for at least an hour.",
      "Cook the chicken in a hot pan until charred and cooked through.",
      "Warm the tortillas and fill with chicken, cucumber, tomato and garlic sauce.",
      "Roll tightly and toast for a minute on each side."]),

    ("Greek Salad", "greek-salad", "🥗", "lunch", "Mediterranean", "easy", 10, 0, 2,
     "Crisp cucumber, ripe tomato, olives and feta dressed with olive oil and oregano.",
     [("cucumber", 2, ""), ("tomato", 3, ""), ("onion", 0.5, ""), ("olives", 0.5, "cup"),
      ("feta cheese", 100, "g"), ("olive oil", 3, "tbsp"), ("lemon", 0.5, ""), ("oregano", 1, "tsp")],
     ["Chop the cucumber, tomato and onion into chunky pieces.",
      "Add olives and crumble the feta over the top.",
      "Whisk olive oil, lemon juice and oregano and drizzle over the salad.",
      "Serve immediately while crisp."]),
]

COMMENTS = [
    "Made this last night and my whole family loved it!",
    "Super easy to follow. Will definitely cook it again.",
    "Turned out perfectly, thanks for sharing.",
    "Great flavour. I added a little extra spice and it was even better.",
]


def _write_cover_svg(path: Path, emoji: str, category: str, title: str) -> None:
    c1, c2 = CATEGORY_COLORS.get(category, ("#fb923c", "#b45309"))
    svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500" width="800" height="500">
  <defs>
    <linearGradient id="g" x1="0" y1="0" x2="1" y2="1">
      <stop offset="0" stop-color="{c1}"/><stop offset="1" stop-color="{c2}"/>
    </linearGradient>
  </defs>
  <rect width="800" height="500" fill="url(#g)"/>
  <circle cx="700" cy="70" r="170" fill="#ffffff" fill-opacity="0.10"/>
  <circle cx="90" cy="440" r="130" fill="#ffffff" fill-opacity="0.10"/>
  <circle cx="400" cy="250" r="150" fill="#ffffff" fill-opacity="0.16"/>
  <text x="400" y="320" font-size="190" text-anchor="middle"
        font-family="'Segoe UI Emoji','Apple Color Emoji','Noto Color Emoji',sans-serif">{emoji}</text>
  <title>{escape(title)}</title>
</svg>
"""
    path.write_text(svg, encoding="utf-8")


def _get_or_create_ingredient(name: str) -> Ingredient:
    ing = Ingredient.query.filter(Ingredient.name.ilike(name)).first()
    if not ing:
        ing = Ingredient(name=name)
        db.session.add(ing)
        db.session.flush()
    return ing


def seed_demo_content(static_folder: str) -> dict:
    """Create demo chefs and recipes. Returns a summary dict."""
    cover_dir = Path(static_folder) / "img" / "recipes"
    cover_dir.mkdir(parents=True, exist_ok=True)

    chefs = []
    for username, email in DEMO_CHEFS:
        user = User.query.filter_by(username=username).first()
        if not user:
            user = User(username=username, email=email, role="user", is_active=True)
            user.set_password(DEMO_PASSWORD)
            db.session.add(user)
            db.session.flush()
        chefs.append(user)

    reviewer = User.query.filter_by(role="admin").first()
    created = skipped = 0

    for idx, (title, slug, emoji, category, cuisine, difficulty, prep, cook, servings,
              description, ingredients, steps) in enumerate(RECIPES):
        if Recipe.query.filter_by(title=title).first():
            skipped += 1
            continue

        _write_cover_svg(cover_dir / f"{slug}.svg", emoji, category, title)
        author = chefs[idx % len(chefs)]
        recipe = Recipe(
            title=title,
            description=description,
            instructions="\n".join(f"{n}. {s}" for n, s in enumerate(steps, start=1)),
            prep_time_minutes=prep,
            cook_time_minutes=cook,
            servings=servings,
            difficulty=difficulty,
            cuisine=cuisine,
            category=category,
            image_url=f"/static/img/recipes/{slug}.svg",
            status="approved",
            author_id=author.id,
            reviewed_by=reviewer.id if reviewer else None,
            reviewed_at=datetime.now(timezone.utc),
        )
        db.session.add(recipe)
        db.session.flush()

        for name, qty, unit in ingredients:
            ing = _get_or_create_ingredient(name)
            db.session.add(RecipeIngredient(
                recipe_id=recipe.id, ingredient_id=ing.id,
                quantity=qty, unit=unit or None,
            ))

        # Ratings and a comment from the other demo chefs
        others = [c for c in chefs if c.id != author.id]
        for j, other in enumerate(others):
            db.session.add(Rating(recipe_id=recipe.id, user_id=other.id, score=5 if (idx + j) % 3 else 4))
        db.session.add(Comment(recipe_id=recipe.id, user_id=others[idx % len(others)].id,
                               content=COMMENTS[idx % len(COMMENTS)]))
        created += 1

    db.session.commit()
    return {"created": created, "skipped": skipped, "chef_password": DEMO_PASSWORD}

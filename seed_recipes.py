"""Add demo chefs and 16 approved sample recipes.  Usage:  python seed_recipes.py"""
import os

from app import create_app
from app.seed_data import DEMO_CHEFS, seed_demo_content

app = create_app(os.environ.get("FLASK_ENV", "development"))

with app.app_context():
    result = seed_demo_content(app.static_folder)
    print(f"Recipes created: {result['created']}  (already existed: {result['skipped']})")
    print("Demo chef accounts (password: %s):" % result["chef_password"])
    for username, email in DEMO_CHEFS:
        print(f"  - {username}  /  {email}")

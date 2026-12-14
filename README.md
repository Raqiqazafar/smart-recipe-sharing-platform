# Smart Recipe & Cookbook Sharing Platform

A web-based recipe discovery, creation, moderation, and personal cookbook platform built with **Python (Flask)**, **SQLAlchemy**, **Bootstrap 5**, and **Jinja2**, deployed on **Microsoft Azure** with automated **GitHub Actions** CI/CD.

## Live Deployment

* **Application URL:** `https://smart-recipe-sharing-app-btaeg9f0esf7hxd4.eastasia-01.azurewebsites.net`
* **Cloud Hosting:** Microsoft Azure App Service (`smart-recipe-sharing-app`) in **East Asia**
* **Database:** Azure SQL Database (`smart-recipe-db`)
* **Monitoring:** Azure Application Insights (`smart-recipe-ai`)

## Key Features

* **Recipe Submission & Moderation:** Authenticated users can submit recipes with title, description, category, cuisine, difficulty, prep/cook time, servings, structured ingredients, step-by-step instructions, and a recipe photo (up to 5 MB), with moderation status tracking (`PENDING` / approved).
* **Browse & Smart Search:** Explore recipes across categories and search for dishes easily.
* **Interactive Recipe View:** View prep/cook/total time, scale ingredient quantities (`½x`, `1x`, `2x`, `3x`), follow step-by-step instructions, save recipes to a personal cookbook, and post community comments/reviews.
* **User Authentication:** Sign up and sign in support for creators and community members.

## Tech Stack

* **Backend:** Python 3.11, Flask, SQLAlchemy
* **Frontend:** HTML5, CSS3, Bootstrap 5, Jinja2
* **Database:** Azure SQL Database (SQL / relational storage)
* **Cloud & DevOps:** Microsoft Azure App Service, Azure Application Insights, GitHub Actions (`test` and `deploy` workflows)

## Cloud & CI/CD Architecture

* **Resource Group:** `rg-smart-recipe` (East Asia)
* **CI/CD Pipeline:** GitHub Actions runs automated tests and deploys updates to `smart-recipe-sharing-app` using Azure Service Principal authentication (`AZURE_CREDENTIALS`).
* **Environment Configuration:** Managed via Azure App Service application settings (`DATABASE_URL`, `SECRET_KEY`, `FLASK_ENV`, `WTF_CSRF_ENABLED`, and build settings).

## Local Setup

1. **Clone the repository:**

   ```bash
   git clone https://github.com/Raqiqazafar/smart-recipe-sharing-platform.git
   cd smart-recipe-sharing-platform

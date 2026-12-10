import re
from flask_wtf import FlaskForm
from flask_wtf.file import FileField, FileAllowed
from wtforms import (
    StringField,
    PasswordField,
    BooleanField,
    SubmitField,
    TextAreaField,
    SelectField,
    IntegerField,
)
from wtforms.validators import (
    DataRequired,
    Email,
    EqualTo,
    Length,
    Optional,
    NumberRange,
    ValidationError,
)
from app.models import User


def check_password_policy(pwd: str) -> None:
    """Shared password policy: 8+ chars, at least one letter and one number."""
    pwd = pwd or ""
    if len(pwd) < 8:
        raise ValidationError("Password must be at least 8 characters long.")
    if not re.search(r"[A-Za-z]", pwd):
        raise ValidationError("Password must contain at least one letter.")
    if not re.search(r"\d", pwd):
        raise ValidationError("Password must contain at least one number.")


class RegistrationForm(FlaskForm):
    """User registration form with strict password complexity rules."""

    username = StringField(
        "Username",
        validators=[
            DataRequired(message="Username is required."),
            Length(min=3, max=64, message="Username must be between 3 and 64 characters."),
        ],
    )
    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Email address is required."),
            Email(message="Please provide a valid email address."),
            Length(max=120, message="Email must not exceed 120 characters."),
        ],
    )
    password = PasswordField(
        "Password",
        validators=[
            DataRequired(message="Password is required."),
            Length(min=8, message="Password must be at least 8 characters long."),
        ],
    )
    confirm_password = PasswordField(
        "Confirm Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Create Account")

    def validate_username(self, username_field):
        """Validate that username contains valid characters and is unique."""
        # Alphanumeric with underscore and hyphen
        if not re.match(r"^[a-zA-Z0-9_\-]+$", username_field.data):
            raise ValidationError(
                "Username may only contain letters, numbers, hyphens, and underscores."
            )

        existing_user = User.query.filter(
            User.username.ilike(username_field.data.strip())
        ).first()
        if existing_user:
            raise ValidationError(
                "That username is already taken. Please choose another."
            )

    def validate_email(self, email_field):
        """Validate that email is unique."""
        existing_user = User.query.filter(
            User.email.ilike(email_field.data.strip())
        ).first()
        if existing_user:
            raise ValidationError(
                "An account with that email already exists. Please log in or use a different email."
            )

    def validate_password(self, password_field):
        """Enforce password policy: minimum 8 characters, at least one letter, and at least one number."""
        pwd = password_field.data or ""
        if len(pwd) < 8:
            raise ValidationError("Password must be at least 8 characters long.")
        if not re.search(r"[A-Za-z]", pwd):
            raise ValidationError("Password must contain at least one letter.")
        if not re.search(r"\d", pwd):
            raise ValidationError("Password must contain at least one number.")


class ForgotPasswordForm(FlaskForm):
    """Ask for the account email to send a reset link."""

    email = StringField(
        "Email Address",
        validators=[
            DataRequired(message="Please enter your email address."),
            Email(message="Please provide a valid email address."),
        ],
    )
    submit = SubmitField("Send Reset Link")


class ResetPasswordForm(FlaskForm):
    """Choose a new password after following a reset link."""

    password = PasswordField("New Password", validators=[DataRequired(message="Password is required.")])
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Reset Password")

    def validate_password(self, field):
        check_password_policy(field.data)


class ChangePasswordForm(FlaskForm):
    """Logged-in password change (requires current password)."""

    current_password = PasswordField(
        "Current Password", validators=[DataRequired(message="Enter your current password.")]
    )
    password = PasswordField("New Password", validators=[DataRequired(message="Password is required.")])
    confirm_password = PasswordField(
        "Confirm New Password",
        validators=[
            DataRequired(message="Please confirm your password."),
            EqualTo("password", message="Passwords must match."),
        ],
    )
    submit = SubmitField("Change Password")

    def validate_password(self, field):
        check_password_policy(field.data)


class LoginForm(FlaskForm):
    """User authentication form supporting either username or email."""

    username_or_email = StringField(
        "Username or Email",
        validators=[DataRequired(message="Please enter your username or email.")],
    )
    password = PasswordField(
        "Password",
        validators=[DataRequired(message="Please enter your password.")],
    )
    remember_me = BooleanField("Remember Me")
    submit = SubmitField("Sign In")


CATEGORY_CHOICES = [
    ("breakfast", "Breakfast"),
    ("lunch", "Lunch"),
    ("dinner", "Dinner"),
    ("dessert", "Dessert"),
    ("snack", "Snack"),
    ("drink", "Drink"),
]

DIFFICULTY_CHOICES = [
    ("easy", "Easy"),
    ("medium", "Medium"),
    ("hard", "Hard"),
]

CUISINE_CHOICES = [
    ("", "Select Cuisine (Optional)"),
    ("American", "American"),
    ("Italian", "Italian"),
    ("Mexican", "Mexican"),
    ("Indian", "Indian"),
    ("Pakistani", "Pakistani"),
    ("Chinese", "Chinese"),
    ("Japanese", "Japanese"),
    ("Mediterranean", "Mediterranean"),
    ("French", "French"),
    ("Thai", "Thai"),
    ("Spanish", "Spanish"),
    ("Middle Eastern", "Middle Eastern"),
    ("Other", "Other"),
]


class RecipeForm(FlaskForm):
    """Recipe creation and modification form."""

    title = StringField(
        "Recipe Title",
        validators=[
            DataRequired(message="Recipe title is required."),
            Length(min=3, max=150, message="Title must be between 3 and 150 characters."),
        ],
    )
    description = TextAreaField(
        "Description",
        validators=[
            Optional(),
            Length(max=1000, message="Description must not exceed 1000 characters."),
        ],
    )
    category = SelectField(
        "Category",
        choices=CATEGORY_CHOICES,
        validators=[DataRequired(message="Please choose a category.")],
    )
    cuisine = SelectField(
        "Cuisine",
        choices=CUISINE_CHOICES,
        validators=[Optional()],
    )
    difficulty = SelectField(
        "Difficulty",
        choices=DIFFICULTY_CHOICES,
        validators=[DataRequired(message="Please select a difficulty level.")],
    )
    prep_time_minutes = IntegerField(
        "Prep Time (minutes)",
        validators=[
            Optional(),
            NumberRange(min=0, max=1440, message="Prep time must be between 0 and 1440 minutes."),
        ],
    )
    cook_time_minutes = IntegerField(
        "Cook Time (minutes)",
        validators=[
            Optional(),
            NumberRange(min=0, max=1440, message="Cook time must be between 0 and 1440 minutes."),
        ],
    )
    servings = IntegerField(
        "Servings",
        validators=[
            Optional(),
            NumberRange(min=1, max=100, message="Servings must be between 1 and 100."),
        ],
    )
    instructions = TextAreaField(
        "Step-by-Step Instructions",
        validators=[
            DataRequired(message="Please provide step-by-step cooking instructions."),
        ],
    )
    image = FileField(
        "Recipe Photo",
        validators=[
            Optional(),
            FileAllowed(["jpg", "jpeg", "png", "webp"], "Only JPG, PNG, and WebP images are allowed."),
        ],
    )
    submit = SubmitField("Save Recipe")


class RatingForm(FlaskForm):
    """Recipe star rating submission form (1-5 stars)."""

    score = IntegerField(
        "Rating",
        validators=[
            DataRequired(message="Please select a rating between 1 and 5."),
            NumberRange(min=1, max=5, message="Rating score must be between 1 and 5."),
        ],
    )
    submit = SubmitField("Submit Rating")


class CommentForm(FlaskForm):
    """User recipe comment submission form."""

    content = TextAreaField(
        "Comment",
        validators=[
            DataRequired(message="Comment cannot be blank."),
            Length(min=2, max=2000, message="Comment must be between 2 and 2000 characters."),
        ],
    )
    submit = SubmitField("Post Comment")

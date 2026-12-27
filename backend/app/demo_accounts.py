"""Create the public, persistent demo logins on application startup."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import User
from app.rules import CITY_CENTERS
from app.security import hash_password, verify_password


DEMO_ACCOUNTS = (
    {
        "email": "demo1@gmail.com",
        "password": "demo1",
        "name": "Twiggy Demo 1",
        "city": "Bengaluru",
        "diet": "veg",
        "allergens": ["peanut"],
        "budget": 1000,
    },
    {
        "email": "demo2@gmail.com",
        "password": "demo2",
        "name": "Twiggy Demo 2",
        "city": "Delhi",
        "diet": "jain",
        "allergens": ["gluten"],
        "budget": 600,
    },
    {
        "email": "demo3@gmail.com",
        "password": "demo3",
        "name": "Twiggy Demo 3",
        "city": "Mumbai",
        "diet": "nonveg",
        "allergens": [],
        "budget": 1200,
    },
)


def seed_demo_accounts(db: Session) -> int:
    """Keep demo profiles stable without replacing their user IDs, carts, or orders."""
    created = 0
    for profile in DEMO_ACCOUNTS:
        email = profile["email"]
        user = db.scalar(select(User).where(User.email == email))
        if user is not None and user.name != profile["name"]:
            raise RuntimeError(f"Demo email {email} belongs to an existing non-demo user.")
        if user is None:
            user = User(email=email, name=profile["name"], password_hash=hash_password(profile["password"]))
            db.add(user)
            created += 1
        elif not verify_password(profile["password"], user.password_hash):
            user.password_hash = hash_password(profile["password"])
        city = profile["city"]
        user.city = city
        user.diet = profile["diet"]
        user.allergens = profile["allergens"]
        user.budget = profile["budget"]
        user.address = f"Demo delivery point, {city} city center"
        user.latitude, user.longitude = CITY_CENTERS[city]
    db.commit()
    return created

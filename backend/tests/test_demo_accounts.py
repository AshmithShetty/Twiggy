import pytest
from sqlalchemy import select

from app.demo_accounts import DEMO_ACCOUNTS, seed_demo_accounts
from app.main import login
from app.models import User
from app.rules import CITY_CENTERS
from app.schemas import LoginInput
from app.security import verify_password


def test_demo_accounts_are_login_ready_and_stable_across_restarts(db):
    assert seed_demo_accounts(db) == 3
    original_ids = {}
    for profile in DEMO_ACCOUNTS:
        user = db.scalar(select(User).where(User.email == profile["email"]))
        assert user is not None
        original_ids[profile["email"]] = user.id
        assert user.name == profile["name"]
        assert user.city == profile["city"]
        assert user.diet == profile["diet"]
        assert user.allergens == profile["allergens"]
        assert user.budget == profile["budget"]
        assert (user.latitude, user.longitude) == CITY_CENTERS[profile["city"]]
        assert verify_password(profile["password"], user.password_hash)
        assert user.password_hash != profile["password"]
        auth = login(LoginInput(email=profile["email"], password=profile["password"]), db=db)
        assert auth.user.id == user.id

    first = db.scalar(select(User).where(User.email == "demo1@gmail.com"))
    first.budget = 10
    first.diet = "nonveg"
    db.commit()
    assert seed_demo_accounts(db) == 0
    assert first.id == original_ids["demo1@gmail.com"]
    assert first.budget == 1000
    assert first.diet == "veg"
    assert len(list(db.scalars(select(User).where(User.email.in_(original_ids))))) == 3


def test_demo_seed_does_not_take_over_existing_customer(db):
    db.add(User(email="demo1@gmail.com", name="Existing customer", password_hash="existing",
                city="Bengaluru", diet="veg", allergens=[], budget=500, address="Existing address"))
    db.commit()
    with pytest.raises(RuntimeError, match="existing non-demo user"):
        seed_demo_accounts(db)
    existing = db.scalar(select(User).where(User.email == "demo1@gmail.com"))
    assert existing.name == "Existing customer"
    assert existing.password_hash == "existing"

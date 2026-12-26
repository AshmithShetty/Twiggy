import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from app.db import Base
from app.models import Dish, Restaurant, User


@pytest.fixture
def db() -> Session:
    engine = create_engine(
        "sqlite+pysqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    session = factory()
    session.add_all(
        [
            Restaurant(
                id="R001",
                name="Test Kitchen",
                city="Bengaluru",
                cuisine="South Indian",
                description="Fresh food.",
                latitude=12.9716,
                longitude=77.5946,
                rating=4.5,
                open_hours="10:00-23:00",
                is_open=True,
                price_band=2,
            ),
            Restaurant(
                id="R002",
                name="Closed Kitchen",
                city="Bengaluru",
                cuisine="North Indian",
                description="Closed.",
                latitude=12.9716,
                longitude=77.5946,
                rating=4.1,
                open_hours="10:00-23:00",
                is_open=False,
                price_band=2,
            ),
        ]
    )
    session.flush()
    session.add_all(
        [
            Dish(id="D0001", restaurant_id="R001", name="Vegetable Dosa", veg_type="veg", jain_friendly=True, spice_level=2, allergens=[], price=250, prep_minutes=10, rating=4.6),
            Dish(id="D0002", restaurant_id="R001", name="Egg Fried Rice", veg_type="egg", jain_friendly=False, spice_level=2, allergens=[], price=300, prep_minutes=15, rating=4.2),
            Dish(id="D0003", restaurant_id="R001", name="Peanut Chutney Rice", veg_type="veg", jain_friendly=False, spice_level=3, allergens=["peanut"], price=280, prep_minutes=12, rating=4.0),
            Dish(id="D0004", restaurant_id="R001", name="Paneer Feast", veg_type="veg", jain_friendly=False, spice_level=2, allergens=["dairy"], price=700, prep_minutes=15, rating=4.4),
            Dish(id="D0005", restaurant_id="R002", name="Closed Dosa", veg_type="veg", jain_friendly=True, spice_level=1, allergens=[], price=200, prep_minutes=10, rating=4.0),
        ]
    )
    session.add_all(
        [
            User(id="user-1", email="one@example.test", name="One", password_hash="x", city="Bengaluru", diet="veg", allergens=[], budget=500, address="Test street"),
            User(id="user-2", email="two@example.test", name="Two", password_hash="x", city="Bengaluru", diet="nonveg", allergens=[], budget=500, address="Other street"),
            User(id="user-3", email="three@example.test", name="Three", password_hash="x", city="Bengaluru", diet="veg", allergens=["peanut"], budget=500, address="Third street"),
        ]
    )
    session.commit()
    yield session
    session.close()
    Base.metadata.drop_all(engine)
    engine.dispose()


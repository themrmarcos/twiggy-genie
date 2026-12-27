
import json
from pathlib import Path

from database import Base, engine, SessionLocal
from models import Restaurant, Dish

DATA_DIR = Path(__file__).resolve().parent.parent / "data"


def seed_database():
    Base.metadata.create_all(bind=engine)

    db = SessionLocal()

    try:
        with open(
            DATA_DIR / "restaurants.json",
            encoding="utf-8"
        ) as file:
            restaurants = json.load(file)

        with open(
            DATA_DIR / "dishes.json",
            encoding="utf-8"
        ) as file:
            dishes = json.load(file)

        for restaurant in restaurants:
            db.merge(Restaurant(**restaurant))

        db.flush()

        for dish in dishes:
            db.merge(Dish(**dish))

        db.commit()

        print("Database seeded successfully!")
        print("Restaurants:", db.query(Restaurant).count())
        print("Dishes:", db.query(Dish).count())

    except Exception as error:
        db.rollback()
        print("Error:", error)
        raise

    finally:
        db.close()


if __name__ == "__main__":
    seed_database()

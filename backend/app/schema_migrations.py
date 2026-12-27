"""Idempotent compatibility migration for the existing Neon and SQLite catalogues."""

from sqlalchemy import inspect, text
from sqlalchemy.engine import Engine


def migrate_catalogue_schema(engine: Engine) -> None:
    inspector = inspect(engine)
    if "dishes" not in inspector.get_table_names():
        return
    columns = {column["name"] for column in inspector.get_columns("dishes")}
    with engine.begin() as connection:
        if "category" not in columns:
            connection.execute(text("ALTER TABLE dishes ADD COLUMN category VARCHAR(32) NOT NULL DEFAULT 'meal'"))
        if "search_tags" not in columns:
            if engine.dialect.name == "postgresql":
                connection.execute(text("ALTER TABLE dishes ADD COLUMN search_tags JSONB NOT NULL DEFAULT '[]'::jsonb"))
            else:
                connection.execute(text("ALTER TABLE dishes ADD COLUMN search_tags JSON NOT NULL DEFAULT '[]'"))

from flask_migrate import upgrade
from sqlalchemy import inspect

from wikiquiz import create_app
from wikiquiz.config import TestConfig
from wikiquiz.extensions import db


def test_migrations_create_full_schema(tmp_path):
    class Cfg(TestConfig):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{tmp_path / 'm.db'}"

    app = create_app(Cfg)
    with app.app_context():
        upgrade()
        tables = set(inspect(db.engine).get_table_names())
        expected = set(db.metadata.tables)
        assert expected <= tables
        for name, table in db.metadata.tables.items():
            cols = {c["name"] for c in inspect(db.engine).get_columns(name)}
            assert {c.name for c in table.columns} == cols, name

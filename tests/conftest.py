import pytest

from wikiquiz import create_app, live
from wikiquiz.config import TestConfig
from wikiquiz.extensions import db as _db


@pytest.fixture
def app():
    app = create_app(TestConfig)
    # Connection registry is process-global; test DBs reuse ids.
    live.registry = live._Registry()
    with app.app_context():
        _db.create_all()
        yield app
        _db.session.remove()
        _db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


def login(client, username="Alice"):
    resp = client.post("/login/dev", data={"username": username, "next": "/"})
    assert resp.status_code == 302
    return resp


@pytest.fixture
def logged_in(client):
    login(client)
    return client

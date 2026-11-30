from unittest import mock

from wikiquiz.extensions import db
from wikiquiz.models import User

from .conftest import login


def test_index_anonymous(client):
    resp = client.get("/")
    assert resp.status_code == 200
    assert b"Log in with Wikimedia" in resp.data


def test_dev_login_creates_user(client, app):
    login(client, "Alice")
    resp = client.get("/")
    assert b"My quizzes" in resp.data
    assert b"Alice" in resp.data
    assert db.session.execute(db.select(User)).scalar_one().username == "Alice"


def test_dev_login_disabled(app, client):
    app.config["DEV_LOGIN"] = False
    assert client.post("/login/dev", data={"username": "x"}).status_code == 404


def test_logout(client):
    login(client)
    client.post("/logout")
    assert b"Log in with Wikimedia" in client.get("/").data


def test_safe_next_rejects_offsite(client):
    resp = client.post("/login/dev", data={"username": "Bob", "next": "https://evil.example/"})
    assert resp.headers["Location"] == "/"


def test_oauth_flow(app, client):
    app.config.update(DEV_LOGIN=False, WIKIQUIZ_OAUTH_CLIENT_ID="cid", WIKIQUIZ_OAUTH_CLIENT_SECRET="sec")
    resp = client.get("/login")
    assert resp.status_code == 302
    assert resp.headers["Location"].startswith("https://meta.wikimedia.org/w/rest.php/oauth2/authorize")
    with client.session_transaction() as sess:
        state = sess["oauth_state"]

    with mock.patch("wikiquiz.oauth_client.exchange_code_for_token", return_value={"access_token": "t"}), \
            mock.patch("wikiquiz.oauth_client.fetch_profile", return_value={"sub": "12345", "username": "Wiki User"}):
        resp = client.get(f"/oauth/callback?code=abc&state={state}")
    assert resp.status_code == 302
    user = db.session.execute(db.select(User)).scalar_one()
    assert (user.wiki_id, user.username) == ("12345", "Wiki User")

    # Same central id, renamed account: updates, doesn't duplicate.
    client.post("/logout")
    client.get("/login")
    with client.session_transaction() as sess:
        state = sess["oauth_state"]
    with mock.patch("wikiquiz.oauth_client.exchange_code_for_token", return_value={"access_token": "t"}), \
            mock.patch("wikiquiz.oauth_client.fetch_profile", return_value={"sub": "12345", "username": "Renamed"}):
        client.get(f"/oauth/callback?code=abc&state={state}")
    users = db.session.execute(db.select(User)).scalars().all()
    assert [u.username for u in users] == ["Renamed"]


def test_oauth_state_mismatch(app, client):
    app.config.update(DEV_LOGIN=False, WIKIQUIZ_OAUTH_CLIENT_ID="cid")
    client.get("/login")
    assert client.get("/oauth/callback?code=abc&state=wrong").status_code == 400


def test_csrf_enforced(app, client):
    app.config["CSRF_ENABLED"] = True
    assert client.post("/login/dev", data={"username": "x"}).status_code == 400
    client.get("/login")
    with client.session_transaction() as sess:
        token = sess["_csrf"]
    assert client.post("/login/dev", data={"username": "x", "csrf_token": token}).status_code == 302

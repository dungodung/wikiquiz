import pytest

from wikiquiz import live
from wikiquiz.extensions import db, socketio
from wikiquiz.models import Game, Quiz
from wikiquiz.scoring import points_for, rank_players

from .conftest import login

QUIZ = {
    "title": "Live quiz",
    "default_time_limit": 20,
    "sections": [
        {"title": "One", "questions": [
            {"text": "Q1", "options": [{"text": "right", "correct": True}, {"text": "wrong"}]},
            {"text": "Q2", "options": [{"text": "wrong"}, {"text": "right", "correct": True}]},
        ]},
        {"title": "Empty", "questions": []},
        {"title": "Two", "questions": [
            {"text": "Q3", "time_limit": 10, "points": 500, "options": [{"text": "a", "correct": True}, {"text": "b"}]},
        ]},
    ],
}


# --- scoring ---------------------------------------------------------------------------

def test_points_for():
    assert points_for(True, 0, 20000, 1000) == 1000
    assert points_for(True, 20000, 20000, 1000) == 500
    assert points_for(True, 10000, 20000, 1000) == 750
    assert points_for(True, 99999, 20000, 1000) == 500
    assert points_for(False, 0, 20000, 1000) == 0
    assert points_for(True, 0, 20000, 0) == 0


def test_rank_players_ties():
    ranked = rank_players([(1, "b", 100, 50), (2, "a", 100, 50), (3, "c", 200, 999), (4, "d", 100, 10)])
    assert [(r, n) for r, _p, n, _s in ranked] == [(1, "c"), (2, "d"), (3, "a"), (3, "b")]


# --- helpers -----------------------------------------------------------------------------

@pytest.fixture
def setup(app):
    host = app.test_client()
    login(host, "Quizmaster")
    resp = host.post("/quiz/new", data={"title": "x"})
    quiz_id = int(resp.headers["Location"].split("/")[2])
    assert host.put(f"/api/quiz/{quiz_id}", json=QUIZ).status_code == 200
    assert host.post(f"/quiz/{quiz_id}/host/new").status_code == 302
    quiz = db.session.get(Quiz, quiz_id)
    game = quiz.active_game()
    return {"app": app, "host": host, "quiz_id": quiz_id, "code": quiz.join_code, "game_id": game.id}


def join(app, code, name):
    client = app.test_client()
    resp = client.post(f"/j/{code}", data={"name": name})
    assert resp.status_code == 302, resp.data
    return client


def states(sock):
    return [p["args"][0] for p in sock.get_received() if p["name"] == "state"]


def last_state(sock):
    st = states(sock)
    assert st, "no state received"
    return st[-1]


def host_socket(setup):
    sock = socketio.test_client(setup["app"], flask_test_client=setup["host"],
                                auth={"role": "host", "game_id": setup["game_id"]})
    assert sock.is_connected()
    return sock


def player_socket(setup, client):
    sock = socketio.test_client(setup["app"], flask_test_client=client,
                                auth={"role": "player", "game_id": setup["game_id"]})
    assert sock.is_connected()
    return sock


def next_(host, frm=None):
    res = host.emit("host:next", {"from": frm} if frm else {}, callback=True)
    assert res["ok"], res
    return last_state(host)


def option_id(state, text):
    return next(o["id"] for o in state["question"]["options"] if o["text"] == text)


def answer(sock, state, text):
    return sock.emit("player:answer", {"question_id": state["question"]["id"], "option_id": option_id(state, text)},
                     callback=True)


# --- the full game -----------------------------------------------------------------------

def test_full_game(setup):
    app, code = setup["app"], setup["code"]
    host = host_socket(setup)
    s = last_state(host)
    assert s["state"] == "lobby" and s["players"] == [] and s["code"] == code
    assert s["section_count"] == 2 and s["question_total"] == 3  # empty section skipped

    clients = {n: join(app, code, n) for n in ("Ana", "Bojan", "Ceca")}
    socks = {n: player_socket(setup, c) for n, c in clients.items()}
    s = last_state(host)
    assert [p["name"] for p in s["players"]] == ["Ana", "Bojan", "Ceca"]
    assert all(p["online"] for p in s["players"])
    assert last_state(socks["Ana"])["state"] == "lobby"

    s = next_(host, "lobby")
    assert s["state"] == "section_intro" and s["section"]["title"] == "One"
    # A stale/double click ("from" doesn't match) does not advance.
    assert next_(host, "lobby")["state"] == "section_intro"

    s = next_(host, "section_intro")
    assert s["state"] == "question" and s["question"]["text"] == "Q1"
    ps = last_state(socks["Ana"])
    assert ps["state"] == "question" and "reveal" not in ps
    assert ps["question"]["deadline_ms"] - ps["question"]["started_ms"] == 20000

    assert answer(socks["Ana"], ps, "right") == {"ok": True}
    ana = last_state(socks["Ana"])
    assert set(ana["my_answer"]) == {"option_id", "value"}  # correctness not leaked before reveal
    assert ana["me"]["score"] == 0 and ana["me"]["rank"] is None
    assert answer(socks["Ana"], ps, "wrong") == {"ok": False, "error": "You already answered.", "code": "already_answered"}
    assert last_state(host)["answered"] == 1
    assert answer(socks["Bojan"], ps, "wrong")["ok"]
    assert answer(socks["Ceca"], ps, "right")["ok"]
    # Everyone answered -> auto reveal.
    s = last_state(host)
    assert s["state"] == "reveal"
    assert s["reveal"]["counts"] == {str(option_id(s, "right")): 2, str(option_id(s, "wrong")): 1}
    assert s["next_label"] == "Next question"
    ana = last_state(socks["Ana"])
    assert ana["my_answer"]["correct"] is True and 900 < ana["my_answer"]["points"] <= 1000
    wrong = option_id(s, "wrong")
    assert last_state(socks["Bojan"])["my_answer"] == {
        "option_id": wrong, "value": {"options": [wrong]}, "correct": False, "points": 0}

    s = next_(host, "reveal")
    assert s["question"]["text"] == "Q2"
    ps = last_state(socks["Bojan"])
    assert answer(socks["Bojan"], ps, "right")["ok"]
    s = last_state(host)
    assert s["state"] == "question"  # Ana and Ceca haven't answered
    assert host.emit("host:close", {}, callback=True)["ok"]
    s = last_state(host)
    assert s["state"] == "reveal" and s["next_label"] == "Show leaderboard"
    assert answer(socks["Ana"], ps, "right") == {"ok": False, "error": "This question is closed."}
    assert "my_answer" not in last_state(socks["Ana"])

    s = next_(host, "reveal")
    assert s["state"] == "leaderboard" and s["next_label"] == "Next section"
    board = s["leaderboard"]
    assert [r["name"] for r in board][0] in ("Ana", "Ceca", "Bojan")
    assert len(board) == 3
    me = last_state(socks["Bojan"])["me"]
    assert me["rank"] is not None and me["players"] == 3

    s = next_(host, "leaderboard")
    assert s["state"] == "section_intro" and s["section"]["title"] == "Two" and s["section"]["number"] == 2
    s = next_(host, "section_intro")
    assert s["question"]["number"] == 3
    ps = last_state(socks["Ceca"])
    assert ps["question"]["deadline_ms"] - ps["question"]["started_ms"] == 10000
    for n in ("Ana", "Bojan", "Ceca"):
        assert answer(socks[n], ps, "a")["ok"]
    s = next_(host, "reveal")
    assert s["state"] == "leaderboard" and s["next_label"] == "Final results"
    s = next_(host, "leaderboard")
    assert s["state"] == "finished"
    assert s["next_label"] is None
    final = s["leaderboard"]
    assert [r["rank"] for r in final] == [1, 2, 3]
    scores = {r["name"]: r["score"] for r in final}
    assert scores["Ana"] > 1000 and scores["Ceca"] > 1000  # Q1 + Q3
    assert scores["Bojan"] > 900  # Q2 + Q3
    assert last_state(socks["Ana"])["state"] == "finished"

    game = db.session.get(Game, setup["game_id"])
    db.session.refresh(game)
    assert game.state == "finished" and game.ended_at is not None
    assert host.emit("host:next", {}, callback=True)["ok"] is False

    # Results page and a new game can be opened afterwards.
    assert setup["host"].get(f"/game/{game.id}/results").status_code == 200
    assert setup["host"].post(f"/quiz/{setup['quiz_id']}/host/new").status_code == 302
    assert db.session.get(Quiz, setup["quiz_id"]).active_game().id != game.id


def test_late_answer_rejected_and_timer_expiry(setup, monkeypatch):
    host = host_socket(setup)
    sock = player_socket(setup, join(setup["app"], setup["code"], "Late"))
    next_(host)
    next_(host)
    ps = last_state(sock)
    real = live.now_ms
    monkeypatch.setattr(live, "now_ms", lambda: real() + 21000)
    assert answer(sock, ps, "right") == {"ok": False, "error": "Time's up!"}
    monkeypatch.setattr(live, "now_ms", real)
    live.expire_question(setup["game_id"], ps["question"]["id"])
    assert last_state(host)["state"] == "reveal"
    assert last_state(sock)["state"] == "reveal"
    # Expiring a question that is no longer current does nothing.
    assert next_(host)["state"] == "question"
    live.expire_question(setup["game_id"], ps["question"]["id"])
    assert states(host) == []
    assert db.session.get(Game, setup["game_id"], populate_existing=True).state == "question"


def test_answer_within_grace_counts(setup, monkeypatch):
    host = host_socket(setup)
    sock = player_socket(setup, join(setup["app"], setup["code"], "Grace"))
    next_(host)
    next_(host)
    ps = last_state(sock)
    real = live.now_ms
    monkeypatch.setattr(live, "now_ms", lambda: ps["question"]["deadline_ms"] + 200)
    assert answer(sock, ps, "right")["ok"]
    monkeypatch.setattr(live, "now_ms", real)
    s = last_state(sock)
    assert s["state"] == "reveal"
    assert s["my_answer"]["points"] == 500


def test_reconnect_restores_state(setup):
    app = setup["app"]
    host = host_socket(setup)
    client = join(app, setup["code"], "Rita")
    sock = player_socket(setup, client)
    other = player_socket(setup, join(app, setup["code"], "Other"))
    next_(host)
    next_(host)
    ps = last_state(sock)
    answer(sock, ps, "wrong")
    sock.disconnect()
    assert [p["online"] for p in last_state(host)["players"] if p["name"] == "Rita"] == [False]
    sock2 = player_socket(setup, client)
    s = last_state(sock2)
    assert s["state"] == "question" and s["my_answer"]["option_id"] == option_id(ps, "wrong")
    assert s["me"]["name"] == "Rita"
    other.disconnect()


def test_offline_players_dont_block_auto_reveal(setup):
    host = host_socket(setup)
    a = player_socket(setup, join(setup["app"], setup["code"], "A"))
    b = player_socket(setup, join(setup["app"], setup["code"], "B"))
    next_(host)
    next_(host)
    b.disconnect()
    answer(a, last_state(a), "right")
    assert last_state(host)["state"] == "reveal"


def test_kick(setup):
    host = host_socket(setup)
    client = join(setup["app"], setup["code"], "Troll")
    sock = player_socket(setup, client)
    pid = last_state(host)["players"][0]["id"]
    assert host.emit("host:kick", {"player_id": pid}, callback=True)["ok"]
    assert last_state(sock)["state"] == "kicked"
    assert last_state(host)["players"] == []
    assert "removed you" in client.get(f"/j/{setup['code']}").get_data(as_text=True)
    sock.disconnect()


def test_socket_auth(setup, app):
    # A logged-in stranger cannot host.
    stranger = app.test_client()
    login(stranger, "Stranger")
    s = socketio.test_client(app, flask_test_client=stranger, auth={"role": "host", "game_id": setup["game_id"]})
    assert not s.is_connected()
    # No player cookie -> rejected; bogus game -> rejected.
    s = socketio.test_client(app, flask_test_client=app.test_client(), auth={"role": "player", "game_id": setup["game_id"]})
    assert not s.is_connected()
    s = socketio.test_client(app, flask_test_client=setup["host"], auth={"role": "host", "game_id": 999})
    assert not s.is_connected()
    # Players can't drive the game.
    sock = player_socket(setup, join(app, setup["code"], "Sneaky"))
    assert sock.emit("host:next", {}, callback=True)["ok"] is False


def test_join_page_flow(setup, app):
    code = setup["code"]
    c = app.test_client()
    assert b"Your name" in c.get(f"/j/{code.lower()}", follow_redirects=True).data
    assert c.get("/j?code=" + code.lower()).headers["Location"] == f"/j/{code}"
    join(app, code, "Dup")
    resp = app.test_client().post(f"/j/{code}", data={"name": " dup "})
    assert resp.status_code == 400 and "already playing" in resp.get_data(as_text=True)
    assert app.test_client().post(f"/j/{code}", data={"name": "  "}).status_code == 400
    assert app.test_client().get("/j/NOPE99").status_code == 404
    qr = app.test_client().get(f"/j/{code}/qr.svg")
    assert qr.status_code == 200 and qr.mimetype == "image/svg+xml"
    assert b'xmlns="http://www.w3.org/2000/svg"' in qr.data


def test_waiting_page_without_game(app):
    host = app.test_client()
    login(host, "Q")
    quiz_id = int(host.post("/quiz/new").headers["Location"].split("/")[2])
    code = db.session.get(Quiz, quiz_id).join_code
    assert b"opened this quiz yet" in app.test_client().get(f"/j/{code}").data


def test_cannot_host_quiz_with_problems(app):
    host = app.test_client()
    login(host, "Q")
    quiz_id = int(host.post("/quiz/new").headers["Location"].split("/")[2])  # blank question
    assert b"Fix these" in host.get(f"/quiz/{quiz_id}/host").data
    host.post(f"/quiz/{quiz_id}/host/new")
    assert db.session.get(Quiz, quiz_id).active_game() is None


def test_editing_locked_during_game(setup):
    host = host_socket(setup)
    data = setup["host"].get(f"/api/quiz/{setup['quiz_id']}").json["quiz"]
    assert setup["host"].put(f"/api/quiz/{setup['quiz_id']}", json=data).status_code == 200  # lobby: ok
    next_(host)
    assert setup["host"].put(f"/api/quiz/{setup['quiz_id']}", json=data).status_code == 409
    host.emit("host:end", {}, callback=True)
    assert last_state(host)["state"] == "finished"
    assert setup["host"].put(f"/api/quiz/{setup['quiz_id']}", json=data).status_code == 200


def test_host_page_renders(setup):
    page = setup["host"].get(f"/quiz/{setup['quiz_id']}/host").get_data(as_text=True)
    assert f'data-game-id="{setup["game_id"]}"' in page
    assert f"/j/{setup['code']}" in page

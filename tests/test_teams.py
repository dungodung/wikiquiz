import pytest

from wikiquiz import live
from wikiquiz.extensions import db
from wikiquiz.models import Game, Quiz
from wikiquiz.scoring import rank_teams

from .conftest import login
from .test_live import QUIZ, answer, host_socket, last_state, next_, player_socket


def test_rank_teams_average_and_sum():
    rows = [(1, "Red", 0, [1000, 0]), (2, "Blue", 1, [600]), (3, "Green", 2, []), (4, "Pink", 3, [300, 300])]
    assert [(r, n, s, m) for r, _t, n, s, m in rank_teams(rows)] == [
        (1, "Blue", 600, 1), (2, "Red", 500, 2), (3, "Pink", 300, 2)]
    assert [(r, n, s) for r, _t, n, s, _m in rank_teams(rows, "sum")] == [
        (1, "Red", 1000), (2, "Blue", 600), (2, "Pink", 600)]


def test_clean_team_names():
    assert live.clean_team_names(" Red \n\nblue\nRED\n  Blue  team ") == ["Red", "blue", "Blue team"]
    with pytest.raises(live.TeamError):
        live.clean_team_names("Only one")
    with pytest.raises(live.TeamError):
        live.clean_team_names("\n".join(str(i) for i in range(9)))


@pytest.fixture
def quiz(app):
    host = app.test_client()
    login(host, "Quizmaster")
    resp = host.post("/quiz/new", data={"title": "x"})
    quiz_id = int(resp.headers["Location"].split("/")[2])
    assert host.put(f"/api/quiz/{quiz_id}", json=QUIZ).status_code == 200
    return {"app": app, "host": host, "quiz_id": quiz_id, "code": db.session.get(Quiz, quiz_id).join_code}


def open_lobby(quiz, **form):
    resp = quiz["host"].post(f"/quiz/{quiz['quiz_id']}/host/new", data=form)
    assert resp.status_code == 302
    game = db.session.get(Quiz, quiz["quiz_id"]).active_game()
    quiz["game_id"] = game and game.id
    return game


def test_host_page_offers_teams(quiz):
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert 'name="teams"' in html and "Red\nBlue\nGreen\nYellow" in html


def test_bad_team_names_keep_the_lobby_closed(quiz):
    assert open_lobby(quiz, teams="1", team_names="Solo") is None
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert "Teams need at least two names." in html


def test_choose_teams_game(quiz):
    app, code = quiz["app"], quiz["code"]
    game = open_lobby(quiz, teams="1", team_names="Owls\nFoxes\nBees", team_scoring="average", team_join="choose")
    assert game.team_scoring == "average" and [t.name for t in game.teams] == ["Owls", "Foxes", "Bees"]
    owls, foxes, bees = (t.id for t in game.teams)

    page = app.test_client().get(f"/j/{code}").get_data(as_text=True)
    assert "Your team" in page and "Foxes" in page
    # A team is required, and must be one of this game's.
    c = app.test_client()
    assert c.post(f"/j/{code}", data={"name": "Ana"}).status_code == 400
    assert c.post(f"/j/{code}", data={"name": "Ana", "team": "99999"}).status_code == 400

    clients = {}
    for name, team in (("Ana", owls), ("Bojan", owls), ("Ceca", foxes)):
        clients[name] = app.test_client()
        assert clients[name].post(f"/j/{code}", data={"name": name, "team": str(team)}).status_code == 302
    host = host_socket(quiz)
    socks = {n: player_socket(quiz, c) for n, c in clients.items()}
    s = last_state(host)
    assert [t["name"] for t in s["teams"]] == ["Owls", "Foxes", "Bees"]
    assert {p["name"]: p["team_id"] for p in s["players"]} == {"Ana": owls, "Bojan": owls, "Ceca": foxes}
    assert last_state(socks["Ceca"])["me"]["team"] == {"id": foxes, "name": "Foxes", "color": 1}

    # Switching is allowed in the lobby only.
    assert socks["Bojan"].emit("player:team", {"team_id": bees}, callback=True) == {"ok": True}
    assert last_state(socks["Bojan"])["me"]["team"]["name"] == "Bees"
    assert socks["Bojan"].emit("player:team", {"team_id": 12345}, callback=True)["ok"] is False

    next_(host, "lobby")
    assert socks["Bojan"].emit("player:team", {"team_id": owls}, callback=True)["ok"] is False
    next_(host, "section_intro")
    ps = last_state(socks["Ana"])
    assert answer(socks["Ana"], ps, "right")["ok"]
    assert answer(socks["Bojan"], ps, "right")["ok"]
    assert answer(socks["Ceca"], ps, "wrong")["ok"]
    assert "team_board" not in last_state(host)
    next_(host, "reveal")  # Q2
    host.emit("host:close", {}, callback=True)
    s = next_(host, "reveal")
    assert s["state"] == "leaderboard"
    board = s["team_board"]
    # Owls (Ana) and Bees (Bojan) answered right; Foxes (Ceca) did not.
    assert [r["name"] for r in board][-1] == "Foxes" and board[0]["score"] > 0
    assert {r["name"]: r["members"] for r in board} == {"Owls": 1, "Bees": 1, "Foxes": 1}
    assert board[-1]["score"] == 0 and board[-1]["rank"] == 3
    me = last_state(socks["Ceca"])["me"]["team"]
    assert me["rank"] == 3 and me["teams"] == 3 and me["score"] == 0

    # Removed players no longer count for their team; an empty team drops off the board.
    ceca_id = next(p["id"] for p in s["players"] if p["name"] == "Ceca")
    host.emit("host:kick", {"player_id": ceca_id}, callback=True)
    assert [r["name"] for r in last_state(host)["team_board"]] in (["Owls", "Bees"], ["Bees", "Owls"])

    host.emit("host:end", {}, callback=True)
    s = last_state(host)
    assert s["state"] == "finished" and len(s["team_board"]) == 2
    html = quiz["host"].get(f"/game/{quiz['game_id']}/results").get_data(as_text=True)
    assert "Teams" in html and "Owls" in html and "Average per player" in html


def test_auto_teams_stay_even(quiz):
    app, code = quiz["app"], quiz["code"]
    game = open_lobby(quiz, teams="1", team_names="A\nB\nC", team_scoring="sum", team_join="auto")
    page = app.test_client().get(f"/j/{code}").get_data(as_text=True)
    assert "You will be put in a team when you join." in page and 'name="team"' not in page
    clients = []
    for i in range(7):
        c = app.test_client()
        # A team sent by a player is ignored when teams are assigned.
        assert c.post(f"/j/{code}", data={"name": f"P{i}", "team": "1"}).status_code == 302
        clients.append(c)
    db.session.expire_all()
    game = db.session.get(Game, game.id)
    sizes = [len(t.players) for t in game.teams]
    assert sizes == [3, 2, 2]
    # Players can't switch when teams are assigned.
    sock = player_socket(quiz, clients[0])
    other = next(t.id for t in game.teams if t.id != game.players[0].team_id)
    assert sock.emit("player:team", {"team_id": other}, callback=True)["ok"] is False


def test_polls_ignore_teams(quiz):
    data = {"title": "Poll", "kind": "poll", "sections": [{"title": "", "questions": [
        {"type": "poll_choice", "text": "Tea or coffee?", "options": [{"text": "Tea"}, {"text": "Coffee"}]}]}]}
    assert quiz["host"].put(f"/api/quiz/{quiz['quiz_id']}", json=data).status_code == 200
    quiz_row = db.session.get(Quiz, quiz["quiz_id"])
    db.session.refresh(quiz_row)
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert 'name="teams"' not in html
    game = open_lobby(quiz, teams="1", team_names="A\nB")
    assert game.team_scoring is None and game.teams == []


def test_next_lobby_remembers_teams(quiz):
    game = open_lobby(quiz, teams="1", team_names="Owls\nFoxes", team_scoring="sum", team_join="auto")
    g = db.session.get(Game, game.id)
    live.end_game(g)
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert "Owls\nFoxes" in html and 'value="sum" checked' in html and 'value="auto" checked' in html

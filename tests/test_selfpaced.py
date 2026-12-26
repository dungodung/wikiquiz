from datetime import timedelta

import pytest

from wikiquiz import live, selfpaced
from wikiquiz.extensions import db
from wikiquiz.models import Game, Player, Quiz, utcnow

from .conftest import login

QUIZ = {
    "title": "Own pace",
    "default_time_limit": 20,
    "sections": [
        {"title": "One", "questions": [
            {"text": "Q1", "options": [{"text": "right", "correct": True}, {"text": "wrong"}]},
            {"type": "word_cloud", "text": "Words?", "settings": {"entries": 2}},
        ]},
        {"title": "Two", "questions": [
            {"text": "Q3", "time_limit": 0, "options": [{"text": "a", "correct": True}, {"text": "b"}]},
        ]},
    ],
}


@pytest.fixture
def quiz(app):
    host = app.test_client()
    login(host, "Quizmaster")
    resp = host.post("/quiz/new", data={"title": "x"})
    quiz_id = int(resp.headers["Location"].split("/")[2])
    assert host.put(f"/api/quiz/{quiz_id}", json=QUIZ).status_code == 200
    return {"app": app, "host": host, "quiz_id": quiz_id, "code": db.session.get(Quiz, quiz_id).join_code}


def share(quiz, days="7"):
    assert quiz["host"].post(f"/quiz/{quiz['quiz_id']}/host/self", data={"days": days}).status_code == 302
    game = db.session.get(Quiz, quiz["quiz_id"]).active_game()
    assert game.mode == "self" and game.state == "open"
    return game


def join(quiz, name):
    c = quiz["app"].test_client()
    assert c.post(f"/j/{quiz['code']}", data={"name": name}).status_code == 302
    return c


def state(quiz, c):
    r = c.get(f"/j/{quiz['code']}/s/state")
    assert r.status_code == 200
    return r.get_json()


def post(quiz, c, what, data):
    r = c.post(f"/j/{quiz['code']}/s/{what}", json=data)
    assert r.status_code == 200
    return r.get_json()


def opt(s, text):
    return next(o["id"] for o in s["question"]["options"] if o["text"] == text)


def test_share_page_and_closing_time(quiz):
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert "Play at your own pace" in html and 'name="days"' in html
    game = share(quiz, "3")
    assert timedelta(days=2, hours=23) < game.closes_at - utcnow() <= timedelta(days=3)
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert "Close now" in html and quiz["code"] in html
    # Editing is locked while the link is open.
    assert quiz["host"].put(f"/api/quiz/{quiz['quiz_id']}", json=QUIZ).status_code == 409


def test_play_through(quiz):
    game = share(quiz, "0")
    assert game.closes_at is None
    ana = join(quiz, "Ana")
    page = ana.get(f"/j/{quiz['code']}").get_data(as_text=True)
    assert 'data-mode="self"' in page and "socket.io" not in page

    s = state(quiz, ana)
    assert s["state"] == "question" and s["question"]["number"] == 1 and s["question_total"] == 3
    started = s["question"]["started_ms"]
    assert s["question"]["deadline_ms"] - started == 20000
    # Reloading keeps the same clock.
    assert state(quiz, ana)["question"]["started_ms"] == started

    # A stale "next" for another question does nothing.
    assert post(quiz, ana, "next", {"question_id": 999})["ok"]
    assert state(quiz, ana)["question"]["number"] == 1

    assert post(quiz, ana, "answer", {"question_id": s["question"]["id"], "answer": {"options": [opt(s, "right")]}}) == {"ok": True}
    s = state(quiz, ana)
    assert s["state"] == "reveal" and s["my_answer"]["correct"] is True and s["my_answer"]["points"] > 900
    assert s["reveal"]["correct_option_ids"] == [opt(s, "right")]
    assert post(quiz, ana, "answer", {"question_id": s["question"]["id"], "answer": {"options": [opt(s, "wrong")]}})["ok"] is False

    post(quiz, ana, "next", {"question_id": s["question"]["id"]})
    s = state(quiz, ana)
    assert s["state"] == "question" and s["question"]["type"] == "word_cloud"
    qid = s["question"]["id"]
    assert post(quiz, ana, "answer", {"question_id": qid, "answer": {"words": ["free"]}})["ok"]
    s = state(quiz, ana)
    assert s["state"] == "question" and s["my_answer"]["value"]["words"] == ["free"]  # one more allowed
    assert post(quiz, ana, "answer", {"question_id": qid, "answer": {"words": ["open"]}})["ok"]
    s = state(quiz, ana)
    assert s["state"] == "reveal" and s["reveal"]["results"]  # the word cloud so far

    post(quiz, ana, "next", {"question_id": qid})
    s = state(quiz, ana)
    assert s["question"]["number"] == 3 and s["question"]["deadline_ms"] is None
    assert s["section"]["title"] == "Two"
    # Skipping a question is allowed: it just earns nothing.
    post(quiz, ana, "next", {"question_id": s["question"]["id"]})
    s = state(quiz, ana)
    assert s["state"] == "finished" and s["self"]["closed"] is False and s["self"]["done"] is True
    assert s["me"]["rank"] == 1 and s["leaderboard"][0]["name"] == "Ana"

    # A second player; the quizmaster sees both.
    bo = join(quiz, "Bojan")
    s = state(quiz, bo)
    post(quiz, bo, "answer", {"question_id": s["question"]["id"], "answer": {"options": [opt(s, "wrong")]}})
    prog = quiz["host"].get(f"/game/{game.id}/progress").get_json()
    assert prog["finished"] == 1 and prog["question_total"] == 3
    assert {p["name"]: (p["done"], p["position"]) for p in prog["players"]} == {"Ana": (True, 3), "Bojan": (False, 0)}

    # Closing: answers stop, everyone who played sees the final results.
    assert quiz["host"].post(f"/game/{game.id}/close").status_code == 302
    s = state(quiz, bo)
    assert s["state"] == "finished" and s["self"]["closed"] is True
    assert post(quiz, bo, "next", {"question_id": 1})["ok"] is False
    assert "Bojan" in bo.get(f"/j/{quiz['code']}").get_data(as_text=True)
    # Someone new can't join a closed link.
    newcomer = quiz["app"].test_client()
    assert 'name="name"' not in newcomer.get(f"/j/{quiz['code']}").get_data(as_text=True)
    assert newcomer.post(f"/j/{quiz['code']}", data={"name": "Late"}).status_code == 302
    db.session.expire_all()
    assert db.session.execute(db.select(Player).filter_by(name="Late")).first() is None
    assert quiz["host"].get(f"/game/{game.id}/results").status_code == 200


def test_time_runs_out_on_the_server(quiz, monkeypatch):
    share(quiz)
    ana = join(quiz, "Ana")
    s = state(quiz, ana)
    t0 = s["question"]["started_ms"]
    monkeypatch.setattr(live, "now_ms", lambda: t0 + 21000)
    r = post(quiz, ana, "answer", {"question_id": s["question"]["id"], "answer": {"options": [opt(s, "right")]}})
    assert r["ok"] is False
    s = state(quiz, ana)
    assert s["state"] == "reveal" and "my_answer" not in s


def test_link_closes_by_itself(quiz):
    game = share(quiz, "1")
    ana = join(quiz, "Ana")
    state(quiz, ana)
    game = db.session.get(Game, game.id)
    game.closes_at = utcnow() - timedelta(minutes=1)
    db.session.commit()
    assert db.session.get(Quiz, quiz["quiz_id"]).active_game() is None
    s = state(quiz, ana)
    assert s["state"] == "finished" and s["self"]["closed"] is True
    db.session.expire_all()
    assert db.session.get(Game, game.id).state == "finished"
    html = quiz["host"].get(f"/quiz/{quiz['quiz_id']}/host").get_data(as_text=True)
    assert "Open lobby" in html and "at their own pace" in html


def test_removed_player(quiz):
    game = share(quiz)
    ana = join(quiz, "Ana")
    state(quiz, ana)
    pid = db.session.execute(db.select(Player.id).filter_by(name="Ana")).scalar_one()
    assert quiz["host"].post(f"/game/{game.id}/remove/{pid}").get_json() == {"ok": True}
    assert state(quiz, ana)["state"] == "kicked"


def test_self_paced_poll(quiz):
    poll = {"title": "Poll", "kind": "poll", "sections": [{"title": "", "questions": [
        {"type": "poll_choice", "text": "Tea or coffee?", "options": [{"text": "Tea"}, {"text": "Coffee"}]}]}]}
    assert quiz["host"].put(f"/api/quiz/{quiz['quiz_id']}", json=poll).status_code == 200
    share(quiz)
    c = quiz["app"].test_client()
    assert c.post(f"/j/{quiz['code']}", data={}).status_code == 302
    s = state(quiz, c)
    assert post(quiz, c, "answer", {"question_id": s["question"]["id"], "answer": {"options": [opt(s, "Tea")]}})["ok"]
    s = state(quiz, c)
    assert s["state"] == "reveal" and s["reveal"]["results"]["counts"][str(opt(s, "Tea"))] == 1
    post(quiz, c, "next", {"question_id": s["question"]["id"]})
    s = state(quiz, c)
    assert s["state"] == "finished" and "leaderboard" not in s


def test_other_people_cannot_see_progress(quiz, app):
    game = share(quiz)
    other = app.test_client()
    login(other, "Someone else")
    assert other.get(f"/game/{game.id}/progress").status_code in (403, 404)
    assert other.post(f"/game/{game.id}/close").status_code in (403, 404)
    stranger = app.test_client()
    assert stranger.get(f"/j/{quiz['code']}/s/state").status_code == 403

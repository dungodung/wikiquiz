"""Question types (quiz and poll) and the poll game flow."""

from types import SimpleNamespace as NS

import pytest

from wikiquiz import live, questiontypes as qt, quizdata
from wikiquiz.extensions import db, socketio
from wikiquiz.models import Game, Quiz

from .conftest import login
from .test_live import join, last_state, next_, player_socket


def opt(id, text="", correct=False, position=0):
    return NS(id=id, text=text, is_correct=correct, position=position)


def question(type_, options=(), **settings):
    return NS(type=type_, options=list(options), settings=settings)


# --- cleaning and problems -------------------------------------------------------------------

def _quiz(*questions, kind="quiz"):
    return {"title": "T", "kind": kind, "sections": [{"title": "S", "questions": list(questions)}]}


def _problems(*questions, kind="quiz"):
    return [p["text"] for p in quizdata.problems(quizdata.clean(_quiz(*questions, kind=kind)))]


def test_every_type_cleans_and_unknown_types_are_rejected():
    for t in qt.TYPES:
        quizdata.clean(_quiz({"type": t, "text": "x"}))
    with pytest.raises(quizdata.QuizDataError):
        quizdata.clean(_quiz({"type": "essay"}))


def test_settings_are_cleaned_per_type():
    d = quizdata.clean(_quiz(
        {"type": "scale", "settings": {"min": "0", "max": 5000, "min_label": "  meh  ", "answer": 3}},
        {"type": "map_pin", "settings": {"lat": 99, "lon": "20.5", "radius_km": 0}},
        {"type": "word_cloud", "settings": {"entries": 9}},
        {"type": "number_guess", "settings": {"answer": "1969", "tolerance": -3, "unit": "year"}},
        {"type": "open_text", "options": [{"text": "dropped"}]},
    ))
    scale, pin, cloud, guess, text = d["sections"][0]["questions"]
    assert scale["settings"] == {"min": 0, "max": 1000, "min_label": "meh", "max_label": ""}
    assert pin["settings"] == {"lat": 90.0, "lon": 20.5, "radius_km": 1}
    assert cloud["settings"] == {"entries": 9}
    assert text["settings"] == {"entries": None}  # no limit
    assert qt.clean_settings("word_cloud", {"entries": 500}) == {"entries": qt.MAX_ENTRIES}
    assert qt.clean_settings("open_text", {"entries": "0"}) == {"entries": 1}
    assert guess["settings"] == {"unit": "year", "answer": 1969, "tolerance": 0}
    assert text["options"] == []


def test_time_limit_zero_means_untimed():
    d = quizdata.clean({"default_time_limit": 0, "sections": [{"questions": [{"time_limit": 0}, {"time_limit": 2}]}]})
    assert d["default_time_limit"] == 0
    assert [q["time_limit"] for q in d["sections"][0]["questions"]] == [0, quizdata.MIN_TIME]


def test_problems_per_type():
    two = [{"text": "a"}, {"text": "b"}]
    assert _problems({"type": "multi_select", "text": "q", "options": [{"text": "a", "correct": True}, {"text": "b", "correct": True}]}) == []
    assert _problems({"type": "true_false", "text": "q", "options": [{"text": "a", "correct": True}, {"text": "b"}, {"text": "c"}]}) == \
        ["Question 1 must have exactly two answers."]
    assert _problems({"type": "type_answer", "text": "q", "options": []}) == ["Question 1 needs at least one accepted answer."]
    assert _problems({"type": "type_answer", "text": "q", "options": [{"text": "Paris"}]}) == []
    assert _problems({"type": "ordering", "text": "q", "options": two}) == []
    assert _problems({"type": "number_guess", "text": "q"}) == ["Question 1 needs the correct number."]
    assert _problems({"type": "map_pin", "text": "q", "settings": {"lat": 1}}) == ["Question 1 needs the correct place on the map."]
    assert _problems({"type": "scale", "text": "q", "settings": {"min": 5, "max": 5}}) == \
        ["Question 1: the scale's lowest value must be smaller than its highest."]
    assert _problems({"type": "poll_choice", "text": "q", "options": two}) == []  # no correct answer needed
    assert _problems({"type": "word_cloud", "text": "q"}, kind="poll") == []
    assert _problems({"type": "single_choice", "text": "q", "options": two}, kind="poll") == [
        "Question 1 is a quiz question; a poll can only have poll questions.",
        "Question 1 has no correct answer marked.",
    ]


def test_only_quiz_choice_types_keep_correct_marks():
    d = quizdata.clean(_quiz(
        {"type": "poll_choice", "options": [{"text": "a", "correct": True}]},
        {"type": "type_answer", "options": [{"text": "a"}]},
    ))
    poll, typed = d["sections"][0]["questions"]
    assert poll["options"][0]["correct"] is False
    assert typed["options"][0]["correct"] is True


# --- answers and grading ---------------------------------------------------------------------------

def test_parse_answer_validates():
    choice = question("single_choice", [opt(1), opt(2)])
    assert qt.parse_answer(choice, {"option_id": 2}) == {"options": [2]}
    for bad in ({"options": [3]}, {"options": [1, 2]}, {"options": []}, {"options": [True]}, {}):
        with pytest.raises(qt.AnswerError):
            qt.parse_answer(choice, bad)
    multi = question("poll_choice", [opt(1), opt(2), opt(3)], multiple=True)
    assert qt.parse_answer(multi, {"options": [3, 1, 3]}) == {"options": [1, 3]}
    assert qt.parse_answer(question("word_cloud", entries=2), {"words": [" Wiki ", "wiki", "", "data", "more"]}) == \
        {"words": ["Wiki", "data"]}
    assert qt.parse_answer(question("type_answer"), {"text": "  New   York "}) == {"text": "New York"}
    with pytest.raises(qt.AnswerError):
        qt.parse_answer(question("open_text"), {"text": "   "})
    scale = question("scale", min=1, max=5)
    assert qt.parse_answer(scale, {"number": 5}) == {"number": 5}
    for bad in (6, 2.5, "x", None, float("nan")):
        with pytest.raises(qt.AnswerError):
            qt.parse_answer(scale, {"number": bad})
    assert qt.parse_answer(question("number"), {"number": "1e3"}) == {"number": 1000}
    order = question("ordering", [opt(1), opt(2), opt(3)])
    assert qt.parse_answer(order, {"order": [3, 1, 2]}) == {"order": [3, 1, 2]}
    for bad in ([1, 2], [1, 1, 2], [1, 2, 4], "123"):
        with pytest.raises(qt.AnswerError):
            qt.parse_answer(order, {"order": bad})
    assert qt.parse_answer(question("map"), {"lat": 44.81234567, "lon": 20.46}) == {"lat": 44.8123, "lon": 20.46}
    with pytest.raises(qt.AnswerError):
        qt.parse_answer(question("map"), {"lat": 95, "lon": 0})


def test_grading():
    assert qt.grade(question("poll_choice", [opt(1)]), {"options": [1]}) is None
    multi = question("multi_select", [opt(1, correct=True), opt(2), opt(3, correct=True)])
    assert qt.grade(multi, {"options": [1, 3]}) == 1.0
    assert qt.grade(multi, {"options": [1]}) == 0.0
    typed = question("type_answer", [opt(1, "Beograd"), opt(2, "Belgrade")])
    assert qt.grade(typed, {"text": "belgrade!"}) == 1.0
    assert qt.grade(typed, {"text": "BEOGRÁD"}) == 1.0
    assert qt.grade(typed, {"text": "Novi Sad"}) == 0.0
    order = question("ordering", [opt(1), opt(2), opt(3), opt(4)])
    assert qt.grade(order, {"order": [1, 2, 3, 4]}) == 1.0
    assert qt.grade(order, {"order": [1, 2, 4, 3]}) == 0.5
    guess = question("number_guess", answer=100, tolerance=10)
    assert qt.grade(guess, {"number": 108}) == 1.0
    assert qt.grade(guess, {"number": 120}) == 0.5
    assert qt.grade(guess, {"number": 130}) == 0.0
    assert qt.grade(question("number_guess", answer=7, tolerance=0), {"number": 7.5}) == 0.0
    pin = question("map_pin", lat=44.82, lon=20.46, radius_km=100)  # Belgrade
    assert qt.grade(pin, {"lat": 45.27, "lon": 19.83}) == 1.0  # Novi Sad, ~70 km
    assert 0.4 < qt.grade(pin, {"lat": 43.86, "lon": 18.41}) < 0.6  # Sarajevo, ~195 km
    assert qt.grade(pin, {"lat": 45.81, "lon": 15.98}) == 0.0  # Zagreb, ~370 km
    assert qt.grade(pin, {"lat": 48.85, "lon": 2.35}) == 0.0  # Paris
    assert round(qt.distance_km(44.82, 20.46, 48.85, 2.35)) in range(1440, 1460)


def test_summaries():
    rs = lambda *values: [NS(id=i, value=v, option_id=None) for i, v in enumerate(values, 1)]
    words = qt.summarize(question("word_cloud"), rs({"words": ["Wiki", "data"]}, {"words": ["wiki!"]}, {"words": ["rude"]}),
                         {qt.hidden_key_word("Rude")})
    assert words["words"] == [["wiki", 2], ["data", 1]] and words["total"] == 3
    texts = qt.summarize(question("open_text"), rs({"text": "first"}, {"text": "second"}), {qt.hidden_key_response(1)})
    assert texts["texts"] == [{"id": "2:0", "text": "second"}]
    several = qt.summarize(question("open_text"), rs(
        {"texts": [{"text": "a1", "at": 10}, {"text": "a2", "at": 30}]}, {"text": "old"}, {"texts": [{"text": "c1", "at": 20}]}),
        {qt.hidden_key_response(1, 0)})
    assert several["texts"] == [{"id": "1:1", "text": "a2"}, {"id": "3:0", "text": "c1"}, {"id": "2:0", "text": "old"}]
    assert several["total"] == 3
    scale = qt.summarize(question("scale", min=1, max=5), rs({"number": 1}, {"number": 5}, {"number": 5}))
    assert [b["count"] for b in scale["bins"]] == [1, 0, 0, 0, 2]
    assert scale["mean"] == 3.67 and scale["median"] == 5
    num = qt.summarize(question("number"), rs({"number": 0}, {"number": 100}))
    assert len(num["bins"]) == 10 and num["bins"][0]["count"] == 1 and num["bins"][-1]["count"] == 1
    rank = qt.summarize(question("ranking", [opt(1, position=0), opt(2, position=1)]), rs({"order": [2, 1]}, {"order": [2, 1]}))
    assert rank["ranking"] == [{"id": 2, "avg": 1.0}, {"id": 1, "avg": 2.0}]
    # Responses saved before answer values existed still count.
    old = qt.summarize(question("single_choice", [opt(1), opt(2)]), [NS(id=1, value=None, option_id=2)])
    assert old["counts"] == {"1": 0, "2": 1}
    typed = qt.summarize(question("type_answer", [opt(1, "Paris")]), rs({"text": "paris"}, {"text": "Paris"}, {"text": "Lyon"}))
    assert typed["answers"][0]["count"] == 2 and typed["answers"][0]["correct"] is True
    assert typed["answers"][1] == {"text": "Lyon", "count": 1, "correct": False}


def test_answer_secrets_are_not_public():
    assert qt.public_settings("map_pin", {"lat": 1, "lon": 2, "radius_km": 3}) == {}
    assert qt.public_settings("number_guess", {"answer": 1, "tolerance": 2, "unit": "m"}) == {"unit": "m"}


# --- live games ----------------------------------------------------------------------------------

def _game(app, data, kind="quiz"):
    host = app.test_client()
    login(host, "Quizmaster")
    resp = host.post("/quiz/new", data={"kind": kind})
    quiz_id = int(resp.headers["Location"].split("/")[2])
    payload = {"title": "Game", "kind": kind, "default_time_limit": data.get("default_time_limit", 20),
               "sections": data["sections"]}
    res = host.put(f"/api/quiz/{quiz_id}", json=payload).get_json()
    assert res["ok"] and res["problems"] == [], res
    assert host.post(f"/quiz/{quiz_id}/host/new").status_code == 302
    quiz = db.session.get(Quiz, quiz_id)
    setup = {"app": app, "host": host, "quiz_id": quiz_id, "code": quiz.join_code, "game_id": quiz.active_game().id}
    sock = socketio.test_client(app, flask_test_client=host, auth={"role": "host", "game_id": setup["game_id"]})
    assert sock.is_connected()
    return setup, sock


def send(sock, state, answer):
    return sock.emit("player:answer", {"question_id": state["question"]["id"], "answer": answer}, callback=True)


def test_new_poll_defaults(app):
    host = app.test_client()
    login(host)
    quiz_id = int(host.post("/quiz/new", data={"kind": "poll"}).headers["Location"].split("/")[2])
    quiz = db.session.get(Quiz, quiz_id)
    assert quiz.kind == "poll" and quiz.default_time_limit == 0 and quiz.title == "Untitled poll"
    assert quiz.sections[0].questions[0].type == "poll_choice"
    assert "New poll" in host.get("/").get_data(as_text=True)
    page = host.get(f"/quiz/{quiz_id}/edit").get_data(as_text=True)
    assert '"word_cloud"' in page and '"kind": "poll"' in page


def test_poll_flow(app):
    setup, host = _game(app, {"default_time_limit": 0, "sections": [{"title": "S", "questions": [
        {"type": "word_cloud", "text": "One word for Wikipedia?", "settings": {"entries": 2}},
        {"type": "yes_no", "text": "Coffee?", "options": [{"text": "Yes"}, {"text": "No"}]},
    ]}, {"title": "S2", "questions": [
        {"type": "scale", "text": "How was it?", "settings": {"min": 1, "max": 5}},
    ]}]}, kind="poll")
    # Anonymous join: no name needed.
    clients = [app.test_client() for _ in range(3)]
    for c in clients:
        assert c.post(f"/j/{setup['code']}", data={}).status_code == 302
    socks = [player_socket(setup, c) for c in clients]
    assert len(last_state(host)["players"]) == 3
    assert "Your answers are anonymous" in app.test_client().get(f"/j/{setup['code']}").get_data(as_text=True)

    s = next_(host, "lobby")  # straight to the first question, no section intro
    assert s["state"] == "question" and s["question"]["type"] == "word_cloud"
    assert s["question"]["deadline_ms"] is None and s["question"]["scored"] is False
    assert s["next_label"] == "Close voting"
    assert s["live_results"]["words"] == []
    ps = last_state(socks[0])
    assert "live_results" not in ps
    assert send(socks[0], ps, {"words": ["Free", "knowledge"]})["ok"]
    assert send(socks[1], ps, {"words": ["free", "rude"]})["ok"]
    res = send(socks[2], ps, {"words": ["Knowledge"]})
    assert res["ok"] and res["value"] == {"words": ["Knowledge"]}
    assert send(socks[2], ps, {"words": ["knowledge!"]})["error"] == "You already sent that."
    assert send(socks[2], ps, {"words": ["Commons"]})["value"] == {"words": ["Knowledge", "Commons"]}
    assert send(socks[2], ps, {"words": ["more"]})["error"] == "You already answered."  # limit is 2
    s = last_state(host)
    assert s["state"] == "question"  # polls don't close when everyone answered
    assert sorted(s["live_results"]["words"]) == [["commons", 1], ["free", 2], ["knowledge", 2], ["rude", 1]]
    assert s["live_results"]["total"] == 3
    assert host.emit("host:hide", {"question_id": ps["question"]["id"], "key": "w:Rude"}, callback=True)["ok"]
    assert ["rude", 1] not in last_state(host)["live_results"]["words"]
    mine = last_state(socks[0])["my_answer"]
    assert mine["value"] == {"words": ["Free", "knowledge"]} and "correct" not in mine

    s = next_(host, "question")
    assert s["state"] == "reveal" and s["next_label"] == "Next question"
    assert len(s["reveal"]["results"]["words"]) == 3

    s = next_(host, "reveal")
    assert s["question"]["type"] == "yes_no"
    yes = s["question"]["options"][0]["id"]
    assert send(socks[0], last_state(socks[0]), {"options": [yes]})["ok"]
    assert last_state(host)["live_results"]["counts"][str(yes)] == 1

    s = next_(host, "question")
    s = next_(host, "reveal")  # next section's question directly, no leaderboard
    assert s["state"] == "question" and s["question"]["type"] == "scale"
    assert s["question"]["settings"] == {"min": 1, "max": 5, "min_label": "", "max_label": ""}
    assert send(socks[1], last_state(socks[1]), {"number": 4})["ok"]
    assert send(socks[1], last_state(socks[1]), {"number": 2})["code"] == "already_answered"
    s = next_(host, "question")
    assert s["next_label"] == "Finish"
    assert s["reveal"]["results"]["mean"] == 4
    s = next_(host, "reveal")
    assert s["state"] == "finished" and "leaderboard" not in s
    game = db.session.get(Game, setup["game_id"], populate_existing=True)
    assert all(p.score == 0 for p in game.players)
    page = setup["host"].get(f"/game/{game.id}/results").get_data(as_text=True)
    assert "Answers per question" in page and "knowledge" in page


def test_open_answers_several_per_person(app):
    setup, host = _game(app, {"default_time_limit": 0, "sections": [{"title": "S", "questions": [
        {"type": "open_text", "text": "Ideas?"}]}]}, kind="poll")
    c = app.test_client()
    c.post(f"/j/{setup['code']}", data={})
    sock = player_socket(setup, c)
    next_(host, "lobby")
    ps = last_state(sock)
    assert ps["question"]["settings"] == {"entries": None}
    for text in ("first idea", "second idea", "third idea"):
        assert send(sock, ps, {"text": text})["ok"]
    assert send(sock, ps, {"text": "second idea"})["error"] == "You already sent that."
    texts = last_state(host)["live_results"]["texts"]
    assert [x["text"] for x in texts] == ["third idea", "second idea", "first idea"]  # newest first
    assert host.emit("host:hide", {"question_id": ps["question"]["id"], "key": "r:" + texts[1]["id"]}, callback=True)["ok"]
    s = last_state(host)
    assert [x["text"] for x in s["live_results"]["texts"]] == ["third idea", "first idea"]
    assert s["live_results"]["total"] == 1
    assert len(last_state(sock)["my_answer"]["value"]["texts"]) == 3


def test_quiz_with_new_types(app):
    setup, host = _game(app, {"sections": [{"title": "S", "questions": [
        {"type": "type_answer", "text": "Capital of Serbia?", "options": [{"text": "Belgrade"}, {"text": "Beograd"}]},
        {"type": "ordering", "text": "Oldest first", "options": [{"text": "a"}, {"text": "b"}, {"text": "c"}, {"text": "d"}]},
        {"type": "map_pin", "text": "Where is Belgrade?", "settings": {"lat": 44.82, "lon": 20.46, "radius_km": 100}},
        {"type": "number_guess", "text": "Year?", "settings": {"answer": 2001, "tolerance": 0}, "time_limit": 0},
        {"type": "word_cloud", "text": "Unscored opinion"},
    ]}]})
    a = player_socket(setup, join(app, setup["code"], "Ana"))
    b = player_socket(setup, join(app, setup["code"], "Bo"))
    next_(host)
    s = next_(host)
    q = s["question"]
    assert q["type"] == "type_answer" and q["options"] == []  # accepted answers stay secret
    assert send(a, last_state(a), {"text": "beograd"})["ok"]
    assert send(b, last_state(b), {"text": "Novi Sad"})["ok"]
    s = last_state(host)  # everyone answered -> reveal
    assert s["state"] == "reveal" and s["reveal"]["key"] == {"texts": ["Belgrade", "Beograd"]}
    assert last_state(a)["my_answer"]["correct"] is True
    assert last_state(b)["my_answer"]["points"] == 0

    s = next_(host)
    q = s["question"]
    texts = [o["text"] for o in q["options"]]
    assert sorted(texts) == ["a", "b", "c", "d"] and texts != ["a", "b", "c", "d"]  # shuffled
    ids = {o["text"]: o["id"] for o in q["options"]}
    assert send(a, last_state(a), {"order": [ids[x] for x in "abcd"]})["ok"]
    assert send(b, last_state(b), {"order": [ids[x] for x in "abdc"]})["ok"]
    s = last_state(host)
    assert s["reveal"]["key"]["order"] == [ids[x] for x in "abcd"]
    assert s["reveal"]["results"]["all_right"] == 1
    mine = last_state(b)["my_answer"]
    assert mine["correct"] is False and 0 < mine["points"] <= 500

    s = next_(host)
    assert s["question"]["settings"] == {}  # no coordinates before the reveal
    assert send(a, last_state(a), {"lat": 45.27, "lon": 19.83})["ok"]
    assert send(b, last_state(b), {"lat": 48.85, "lon": 2.35})["ok"]
    s = last_state(host)
    assert s["reveal"]["results"]["points"] == [[45.27, 19.83], [48.85, 2.35]]
    assert last_state(a)["my_answer"]["correct"] is True

    s = next_(host)
    assert s["question"]["deadline_ms"] is None  # this question has no time limit
    assert send(a, last_state(a), {"number": 2001})["ok"]
    assert send(b, last_state(b), {"number": 1999})["ok"]
    assert last_state(a)["my_answer"]["points"] == 1000  # untimed: full points

    s = next_(host)
    assert s["question"]["scored"] is False and "live_results" in s
    pa = last_state(a)
    score = pa["me"]["score"]
    assert send(a, pa, {"words": ["fun"]})["ok"]
    assert send(b, last_state(b), {"words": ["fun"]})["ok"]
    s = last_state(host)
    assert s["state"] == "question"  # no answer limit: stays open for more answers
    s = next_(host)
    assert s["state"] == "reveal" and s["reveal"]["key"] == {}
    pa = last_state(a)
    assert "correct" not in pa["my_answer"] and pa["me"]["score"] == score


def test_untimed_question_has_no_timer(app, monkeypatch):
    setup, host = _game(app, {"default_time_limit": 0, "sections": [{"title": "S", "questions": [
        {"type": "single_choice", "text": "Q", "options": [{"text": "a", "correct": True}, {"text": "b"}]}]}]})
    sock = player_socket(setup, join(app, setup["code"], "Late"))
    next_(host)
    next_(host)
    ps = last_state(sock)
    real = live.now_ms
    monkeypatch.setattr(live, "now_ms", lambda: real() + 3_600_000)  # an hour later: still open
    assert send(sock, ps, {"options": [ps["question"]["options"][0]["id"]]})["ok"]

import pytest

from wikiquiz import quizdata
from wikiquiz.extensions import db
from wikiquiz.models import AnswerOption, Question, Quiz, Section

from .conftest import login


def sample_data():
    return {
        "title": "Trivia",
        "default_time_limit": 15,
        "sections": [
            {
                "tmp": "s1",
                "title": "Geo",
                "questions": [
                    {
                        "tmp": "q1",
                        "text": "Capital of Zimbabwe?",
                        "options": [
                            {"tmp": "o1", "text": "Harare", "correct": True},
                            {"tmp": "o2", "text": "Lilongwe"},
                        ],
                    },
                    {"tmp": "q2", "text": "Deepest lake?", "options": [{"text": "Baikal", "correct": True}, {"text": "Superior"}]},
                ],
            },
            {"tmp": "s2", "title": "History", "questions": []},
        ],
    }


def make_quiz(client, title="T"):
    resp = client.post("/quiz/new", data={"title": title})
    assert resp.status_code == 302
    return int(resp.headers["Location"].split("/")[2])


def test_clean_rejects_bad_shapes():
    with pytest.raises(quizdata.QuizDataError):
        quizdata.clean([])
    with pytest.raises(quizdata.QuizDataError):
        quizdata.clean({"sections": "nope"})
    with pytest.raises(quizdata.QuizDataError):
        quizdata.clean({"sections": [{"questions": [{"type": "essay"}]}]})
    with pytest.raises(quizdata.QuizDataError):
        quizdata.clean({"sections": [{"questions": [{"options": [{}] * 9}]}]})


def test_clean_normalises():
    d = quizdata.clean({"title": "  x ", "default_time_limit": "1", "sections": [
        {"image": "https://commons.wikimedia.org/wiki/File:Foo_bar.jpg", "questions": [{"points": "-5", "time_limit": ""}]}]})
    assert d["title"] == "x"
    assert d["default_time_limit"] == quizdata.MIN_TIME
    assert d["sections"][0]["image"] == "Foo bar.jpg"
    q = d["sections"][0]["questions"][0]
    assert q["points"] == 0 and q["time_limit"] is None


def test_problems():
    d = quizdata.clean(sample_data())
    assert quizdata.problems(d) == []
    d["sections"][0]["questions"][0]["options"][1]["correct"] = True
    d["sections"][0]["questions"][1]["options"][0]["correct"] = False
    d["sections"][0]["questions"][1]["text"] = ""
    texts = [p["text"] for p in quizdata.problems(d)]
    assert "Question 1 has 2 answers marked correct; mark exactly one." in texts
    assert "Question 2 has no correct answer marked." in texts
    assert "Question 2 has no text." in texts
    assert quizdata.problems(quizdata.clean({"title": "x"}))[0]["text"] == "The quiz has no questions."


def test_new_quiz_and_save_roundtrip(logged_in, app):
    qid = make_quiz(logged_in, "My quiz")
    assert logged_in.get(f"/quiz/{qid}/edit").status_code == 200
    resp = logged_in.put(f"/api/quiz/{qid}", json=sample_data())
    assert resp.status_code == 200, resp.json
    body = resp.json
    assert body["ok"] and body["problems"] == []
    assert set(body["id_map"]) == {"s1", "s2", "q1", "q2", "o1", "o2"}

    data = logged_in.get(f"/api/quiz/{qid}").json["quiz"]
    assert [s["title"] for s in data["sections"]] == ["Geo", "History"]
    assert data["sections"][0]["questions"][0]["options"][0] == {"id": body["id_map"]["o1"], "text": "Harare", "correct": True}

    # Move question 2 into section 2, delete question 1, rename an option: ids are kept.
    q1, q2 = data["sections"][0]["questions"]
    data["sections"][1]["questions"].append(q2)
    data["sections"][0]["questions"] = []
    q2["options"][1]["text"] = "Lake Superior"
    resp = logged_in.put(f"/api/quiz/{qid}", json=data)
    assert resp.status_code == 200 and resp.json["id_map"] == {}
    quiz = db.session.get(Quiz, qid)
    db.session.refresh(quiz)
    assert [len(s.questions) for s in quiz.sections] == [0, 1]
    moved = quiz.sections[1].questions[0]
    assert moved.id == q2["id"]
    assert [o.text for o in moved.options] == ["Baikal", "Lake Superior"]
    assert db.session.get(Question, q1["id"]) is None
    assert db.session.execute(db.select(db.func.count(AnswerOption.id))).scalar() == 2
    assert db.session.execute(db.select(db.func.count(Section.id))).scalar() == 2


def test_foreign_ids_are_not_hijacked(client, app):
    login(client, "Alice")
    a = make_quiz(client, "A")
    client.put(f"/api/quiz/{a}", json=sample_data())
    alice_q = db.session.get(Quiz, a)
    victim_section_id = alice_q.sections[0].id
    client.post("/logout")
    login(client, "Mallory")
    m = make_quiz(client, "M")
    resp = client.put(f"/api/quiz/{m}", json={"title": "M", "sections": [{"id": victim_section_id, "title": "pwned"}]})
    assert resp.status_code == 200
    db.session.expire_all()
    assert db.session.get(Section, victim_section_id).title == "Geo"


def test_save_rejects_garbage(logged_in):
    qid = make_quiz(logged_in)
    assert logged_in.put(f"/api/quiz/{qid}", data="nope", content_type="application/json").status_code == 400


def test_permissions_and_sharing(client, app):
    login(client, "Bob")
    client.post("/logout")
    login(client, "Alice")
    qid = make_quiz(client, "Shared quiz")
    client.post("/logout")

    login(client, "Bob")
    assert client.get(f"/quiz/{qid}/edit").status_code == 404
    assert client.get(f"/api/quiz/{qid}").status_code == 404
    client.post("/logout")

    login(client, "Alice")
    resp = client.post(f"/quiz/{qid}/share", data={"username": "Nobody"}, follow_redirects=True)
    assert "No WikiQuiz user named" in resp.get_data(as_text=True)
    resp = client.post(f"/quiz/{qid}/share", data={"username": "Bob"}, follow_redirects=True)
    assert "Shared with Bob" in resp.get_data(as_text=True)
    assert client.get("/api/users?q=B").json == {"users": ["Bob"]}
    client.post("/logout")

    login(client, "Bob")
    assert b"Shared quiz" in client.get("/").data
    assert client.get(f"/quiz/{qid}/edit").status_code == 200
    assert client.put(f"/api/quiz/{qid}", json=sample_data()).status_code == 200
    assert client.get(f"/quiz/{qid}/share").status_code == 403
    assert client.post(f"/quiz/{qid}/delete").status_code == 403
    client.post("/logout")

    login(client, "Alice")
    bob_id = db.session.get(Quiz, qid).shares[0].user_id
    client.post(f"/quiz/{qid}/share/{bob_id}/remove")
    client.post("/logout")
    login(client, "Bob")
    assert client.get(f"/quiz/{qid}/edit").status_code == 404


def test_duplicate_and_delete(logged_in):
    qid = make_quiz(logged_in, "Orig")
    logged_in.put(f"/api/quiz/{qid}", json=sample_data())
    resp = logged_in.post(f"/quiz/{qid}/duplicate")
    copy_id = int(resp.headers["Location"].split("/")[2])
    copy = db.session.get(Quiz, copy_id)
    assert copy.title == "Trivia (copy)"
    assert copy.question_count == 2
    assert copy.join_code != db.session.get(Quiz, qid).join_code
    logged_in.post(f"/quiz/{qid}/delete")
    assert db.session.get(Quiz, qid) is None
    assert db.session.get(Quiz, copy_id).question_count == 2


def test_requires_login(client):
    assert client.post("/quiz/new").status_code == 302
    assert client.get("/api/quiz/1").status_code == 302


def test_user_search_contains(client):
    for name in ("Ana Petrović", "Banana", "Marijana", "ANAKIN", "Bob", "100%_sure"):
        login(client, name)
        client.post("/logout")
    login(client, "Searcher")
    assert client.get("/api/users?q=ana").json["users"] == ["ANAKIN", "Ana Petrović", "Banana", "Marijana"]
    assert client.get("/api/users?q=sear").json["users"] == []  # not yourself
    assert client.get("/api/users?q=%25").json["users"] == ["100%_sure"]  # LIKE wildcards are literal
    assert client.get("/api/users?q=").json["users"] == []

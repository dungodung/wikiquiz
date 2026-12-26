from pathlib import Path
from unittest import mock

import pytest

from wikiquiz import quizdata
from wikiquiz.extensions import db
from wikiquiz.gdoc_import import ImportFailed, extract_doc_id, fetch_doc_html, parse_gdoc_html
from wikiquiz.models import Quiz

SAMPLE = (Path(__file__).parent / "fixtures" / "sample_gdoc.html").read_text(encoding="utf-8")
DOC_URL = "https://docs.google.com/document/d/1wENHP2mS3zrdk_rZblErVAgnXWatzl4vPVOymr8ja6I/edit"


def correct(q):
    return [o["text"] for o in q["options"] if o["correct"]]


def test_sample_doc_structure(app):
    res = parse_gdoc_html(SAMPLE)
    d = res.data
    assert d["title"] == "Pitanja za kviz 3. decembar 2026."
    assert [s["title"] for s in d["sections"]] == [
        "Geografija", "Istorija", "Nauka", "Jezik i književnost", "Muzika", "Film i serije", "Umetnost"]
    qs = [q for s in d["sections"] for q in s["questions"]]
    assert len(qs) == 28
    assert all(len(q["options"]) == 3 and len(correct(q)) == 1 for q in qs)
    assert qs[0]["text"] == "Glavni grad Zimbabvea je:"
    assert correct(qs[0]) == ["Harare"]
    assert correct(qs[1]) == ["Bajkalsko"]
    assert correct(qs[23]) == ["Dr. No"]
    assert correct(qs[27]) == ["Kosa"]
    # Adjacent spans are joined without spurious spaces.
    assert qs[20]["text"].startswith("U filmu Ko to tamo peva, u koji")
    assert res.warnings == []
    assert quizdata.problems(d) == []


def doc(body, css=".b{font-weight:700}"):
    return f'<html><head><style>{css}</style></head><body class="doc-content">{body}</body></html>'


def test_images_descriptions_and_problems(app):
    html = doc(
        '<p class="title"><span>My quiz</span></p>'
        '<p class="subtitle"><span>For fun</span></p>'
        '<h1><span>Animals</span></h1>'
        '<p><span>All about animals.</span></p>'
        '<p><a href="https://www.google.com/url?q=https://commons.wikimedia.org/wiki/File:Cat_poster.jpg&sa=D">pic</a></p>'
        '<ol class="lst-kix_abc-0 start"><li><span>Which is a cat?</span></li></ol>'
        '<p><span>File:Felis catus.jpg</span></p>'
        '<ol class="lst-kix_abc-1 start"><li><span class="b">Tom</span></li><li><span>Rex</span></li></ol>'
        '<ol class="lst-kix_abc-0"><li><span>Two bold?</span></li></ol>'
        '<ol class="lst-kix_abc-1 start"><li><b>A</b></li><li><span style="font-weight:700">B</span></li></ol>'
        '<ol class="lst-kix_abc-0"><li><span>None bold</span></li></ol>'
        '<ol class="lst-kix_abc-1 start"><li>A</li><li>B</li></ol>'
        '<p><img src="x.png"></p>'
    )
    res = parse_gdoc_html(html)
    d = res.data
    assert d["title"] == "My quiz" and d["description"] == "For fun"
    sec = d["sections"][0]
    assert sec["description"] == "All about animals."
    assert sec["image"] == "Cat poster.jpg"
    q1, q2, q3 = sec["questions"]
    assert q1["image"] == "Felis catus.jpg" and correct(q1) == ["Tom"]
    assert correct(q2) == ["A", "B"]
    assert correct(q3) == []
    assert any("embedded" in w for w in res.warnings)
    texts = [p["text"] for p in quizdata.problems(d)]
    assert q2["type"] == "multi_select"  # several bold answers: pick all of them
    assert texts == ["Question 3 has no correct answer marked."]


def test_questions_without_heading_get_default_section(app):
    d = parse_gdoc_html(doc('<ol><li>Q?<ol><li><b>yes</b></li><li>no</li></ol></li></ol>')).data
    assert d["title"] == "Imported quiz"
    assert d["sections"][0]["title"] == "Section 1"
    assert correct(d["sections"][0]["questions"][0]) == ["yes"]


@pytest.mark.parametrize("url,expected", [
    (DOC_URL, "1wENHP2mS3zrdk_rZblErVAgnXWatzl4vPVOymr8ja6I"),
    ("https://docs.google.com/document/u/0/d/1wENHP2mS3zrdk_rZblErVAgnXWatzl4vPVOymr8ja6I/", "1wENHP2mS3zrdk_rZblErVAgnXWatzl4vPVOymr8ja6I"),
    ("https://example.com/", None),
])
def test_extract_doc_id(url, expected):
    assert extract_doc_id(url) == expected


def _resp(text, status=200, url="https://docs.google.com/document/d/x/export"):
    return mock.Mock(text=text, status_code=status, url=url)


def test_fetch_private_doc_is_explained():
    login_page = "<html><body class='document-root'>Sign in</body></html>"
    with mock.patch("wikiquiz.gdoc_import.requests.get", return_value=_resp(login_page)):
        with pytest.raises(ImportFailed, match="isn't public"):
            fetch_doc_html(DOC_URL, "ua")
    with pytest.raises(ImportFailed, match="Google Docs link"):
        fetch_doc_html("https://example.com", "ua")


def test_import_flow(logged_in):
    with mock.patch("wikiquiz.gdoc_import.requests.get", return_value=_resp(SAMPLE)) as get:
        resp = logged_in.post("/quiz/import", data={"url": DOC_URL, "action": "preview"})
        assert resp.status_code == 200
        page = resp.get_data(as_text=True)
        assert "7 sections · 28 questions" in page
        assert "Harare ✔" in page
        assert db.session.execute(db.select(Quiz)).first() is None

        resp = logged_in.post("/quiz/import", data={"url": DOC_URL, "action": "create"})
        assert resp.status_code == 302
    assert "export?format=html" in get.call_args[0][0]
    quiz = db.session.execute(db.select(Quiz)).scalar_one()
    assert quiz.title == "Pitanja za kviz 3. decembar 2026."
    assert quiz.question_count == 28


# --- question types ----------------------------------------------------------------------

def q_html(text, *answers):
    """A question (top-level list item) with indented answers; answers starting with * are bold."""
    items = "".join(f'<li><span class="b">{a[1:]}</span></li>' if a.startswith("*") else f"<li><span>{a}</span></li>"
                    for a in answers)
    sub = f'<ol class="lst-kix_x-1 start">{items}</ol>' if answers else ""
    return f'<ol class="lst-kix_x-0"><li><span>{text}</span></li></ol>{sub}'


def parse(*questions, kind="quiz"):
    res = parse_gdoc_html(doc("".join(q_html(*q) for q in questions)), kind=kind)
    return res.data["sections"][0]["questions"], res.warnings


def test_quiz_types_from_tags(app):
    qs, warnings = parse(
        ("Capital of France?", "*Paris", "Lyon"),
        ("[Multiple select] Sister projects?", "*Wikidata", "Facebook", "*Wikivoyage"),
        ("Wikipedia started in 2001. [True or false]", "*True", "False"),
        ("[type the answer] Capital of Serbia?", "Belgrade", "Beograd"),
        ("[Put in order] Oldest first", "Wikipedia", "Wiktionary", "Wikidata"),
        ("[Guess the number] Height of Everest?", "8 849 ± 50 m"),
        ("[Find on the map] Where is Belgrade?", "44°49′14″N 20°27′44″E ± 100 km"),
        ("[Word cloud] Unscored opinion",),
    )
    assert [q["type"] for q in qs] == ["single_choice", "multi_select", "true_false", "type_answer", "ordering",
                                       "number_guess", "map_pin", "word_cloud"]
    assert qs[2]["text"] == "Wikipedia started in 2001." and correct(qs[2]) == ["True"]
    assert qs[3]["text"] == "Capital of Serbia?" and correct(qs[3]) == ["Belgrade", "Beograd"]
    assert [o["text"] for o in qs[4]["options"]] == ["Wikipedia", "Wiktionary", "Wikidata"]
    assert qs[5]["options"] == [] and qs[5]["settings"] == {"unit": "m", "answer": 8849, "tolerance": 50}
    assert qs[6]["settings"] == {"lat": 44.82056, "lon": 20.46222, "radius_km": 100}
    assert qs[7]["settings"] == {"entries": None}
    assert warnings == []


def test_poll_types_from_tags(app):
    qs, warnings = parse(
        ("Favourite project?", "Wikipedia", "Commons"),
        ("[Multiple select] Which do you edit?", "Wikipedia", "Commons"),
        ("[Yes or no] First event?",),
        ("[Word cloud: 3] One word?",),
        ("[Open answers] Ideas?",),
        ("[Scale] How useful?", "1: Not at all", "5 = Very"),
        ("[Ranking] Sessions", "Keynote", "Lunch"),
        ("[Pins on a map] Where are you from?",),
        ("[Number: edits] Your edit count?",),
        kind="poll",
    )
    assert [q["type"] for q in qs] == ["poll_choice", "poll_choice", "yes_no", "word_cloud", "open_text", "scale",
                                       "ranking", "map", "number"]
    assert qs[0]["settings"] == {"multiple": False} and qs[1]["settings"] == {"multiple": True}
    assert [o["text"] for o in qs[2]["options"]] == ["Yes", "No"]
    assert qs[3]["settings"] == {"entries": 3} and qs[4]["settings"] == {"entries": None}
    assert qs[5]["settings"] == {"min": 1, "max": 5, "min_label": "Not at all", "max_label": "Very"}
    assert qs[8]["settings"] == {"unit": "edits"}
    assert warnings == []
    data = parse_gdoc_html(doc(q_html("[Word cloud] Hi")), kind="poll").data
    assert data["kind"] == "poll" and data["default_time_limit"] == 0 and data["title"] == "Imported poll"
    assert quizdata.problems(data) == []


def test_type_names_in_other_languages(app):
    qs, _w = parse(("[Wortwolke] Ein Wort?",), ("[Облак речи] Једна реч?",), ("[Oblak reči] Jedna reč?",),
                   ("[Nube de palabras] ¿Una palabra?",), ("[WORD_CLOUD] x",), kind="poll")
    assert {q["type"] for q in qs} == {"word_cloud"}


def test_type_problems_become_warnings(app):
    qs, warnings = parse(
        ("[Wordcloud] Typo in the type",),
        ("[Guess the number] No answer",),
        ("[Find on the map] Bad place", "somewhere nice"),
        ("[Open answers: many] Ideas?",),
        ("[Pins on a map] Where?", "Belgrade"),
        kind="quiz",
    )
    assert qs[0]["type"] == "single_choice" and qs[0]["text"] == "[Wordcloud] Typo in the type"
    assert len(warnings) == 5
    assert "“[Wordcloud]” is not a question type" in warnings[0]
    assert qs[1]["settings"]["answer"] is None and qs[2]["settings"]["lat"] is None
    texts = [p["text"] for p in quizdata.problems(parse_gdoc_html(doc(q_html("[Guess the number] x"))).data)]
    assert texts  # the editor will ask for the answer


@pytest.mark.parametrize("text,expected", [
    ("1969", 1969), ("-3.5", -3.5), ("7 000 000", 7000000), ("1,234,567", 1234567), ("3,5", 3.5),
    ("7.000.000", 7000000), ("1.234,5", 1234.5), ("1,234.5", 1234.5), ("about 12", 12), ("none", None),
])
def test_parse_number(text, expected):
    from wikiquiz.gdoc_import import parse_number
    assert parse_number(text) == expected


@pytest.mark.parametrize("text,expected", [
    ("44.82, 20.46", {"lat": 44.82, "lon": 20.46}),
    ("44.82 20.46", {"lat": 44.82, "lon": 20.46}),
    ("-33.8568, 151.2153 ± 25 km", {"lat": -33.8568, "lon": 151.2153, "radius_km": 25}),
    ("33°51′S 151°13′E", {"lat": -33.85, "lon": 151.21667}),
    ("40°41'21\"N 74°2'40\"W", {"lat": 40.68917, "lon": -74.04444}),
    ("20.46°E 44.82°N", {"lat": 44.82, "lon": 20.46}),
    ("95, 20", None), ("Belgrade", None), ("1 2 3", None),
])
def test_parse_coordinates(text, expected):
    from wikiquiz.gdoc_import import parse_coordinates
    assert parse_coordinates(text) == expected


def test_import_page_creates_poll_and_help_page(app, client):
    from .conftest import login
    login(client)
    html = doc('<p class="title"><span>Feedback</span></p>' + q_html("[Scale] How was it?", "1", "10"))
    with mock.patch("wikiquiz.gdoc_import.fetch_doc_html", return_value=html):
        page = client.post("/quiz/import", data={"url": DOC_URL, "kind": "poll", "action": "preview"}).get_data(as_text=True)
        assert "Scale" in page and "1–10" in page
        resp = client.post("/quiz/import", data={"url": DOC_URL, "kind": "poll", "action": "create"})
    quiz = db.session.get(Quiz, int(resp.headers["Location"].split("/")[2]))
    assert quiz.kind == "poll" and quiz.sections[0].questions[0].type == "scale"
    help_page = client.get("/quiz/import/help").get_data(as_text=True)
    for label in ("Word cloud", "Find on the map", "[Guess the number]"):
        assert label in help_page


def test_too_many_answers_are_cut(app):
    qs, warnings = parse(("Pick one", *[f"a{i}" for i in range(12)], "*right"))
    assert len(qs[0]["options"]) == quizdata.MAX_OPTIONS and len(warnings) == 1

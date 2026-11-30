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
    assert "Question 2 has 2 answers marked correct; mark exactly one." in texts
    assert "Question 3 has no correct answer marked." in texts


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

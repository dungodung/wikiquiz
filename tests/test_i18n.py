"""Translations: every message in the code is translated, and the app switches language correctly."""

import re
from pathlib import Path

import pytest

from wikiquiz import i18n
from wikiquiz.extensions import db
from wikiquiz.models import Quiz, User

from .conftest import login

PKG = Path(i18n.__file__).parent
STR = r"""(?:'([^'\\\n]*)'|"([^"\\\n]*)")"""


def _s(m, i):
    return m.group(i) if m.group(i) is not None else m.group(i + 1)


def extract() -> tuple[set[str], dict[str, str]]:
    """(plain msgids, {singular: plural}) used in Python, templates and scripts."""
    plain, plural = set(), {}
    sources = [p for p in PKG.rglob("*.py") if p.name != "i18n.py"] + list((PKG / "templates").glob("*.html"))
    for path in sources:
        src = path.read_text(encoding="utf-8")
        for m in re.finditer(r"\b(?:_|N_|_html)\(\s*" + STR, src):
            plain.add(_s(m, 1))
        for m in re.finditer(r"\b_n\(\s*" + STR + r"\s*,\s*" + STR, src):
            plural[_s(m, 1)] = _s(m, 3)
    for path in (PKG / "static" / "js").glob("*.js"):
        src = path.read_text(encoding="utf-8")
        for m in re.finditer(r"(?<![\w.$])t\(\s*" + STR, src):
            plain.add(_s(m, 1))
        for m in re.finditer(r"(?<![\w.$])tn\(\s*" + STR + r"\s*,\s*" + STR, src):
            plural[_s(m, 1)] = _s(m, 3)
    return plain - set(plural), plural


PLAIN, PLURAL = extract()
TRANSLATED = [lang for lang in i18n.LANGUAGES if lang != "en"]


def placeholders(text: str) -> set[str]:
    return set(re.findall(r"\{(\w+)\}", text))


def tags(text: str) -> list[str]:
    return sorted(re.findall(r"</?\w+", text))


def test_extraction_finds_messages():
    assert len(PLAIN) > 150 and len(PLURAL) > 10
    assert "Start quiz" in PLAIN and "Music on" in PLAIN and "{n} question" in PLURAL


@pytest.mark.parametrize("lang", TRANSLATED)
def test_catalog_is_complete(lang):
    cat = i18n.CATALOGS[lang]
    missing = sorted((PLAIN | set(PLURAL)) - set(cat))
    stale = sorted(set(cat) - PLAIN - set(PLURAL))
    assert not missing, f"{lang}: untranslated {missing}"
    assert not stale, f"{lang}: no longer used {stale}"


@pytest.mark.parametrize("lang", TRANSLATED)
def test_catalog_entries_are_well_formed(lang):
    cat = i18n.CATALOGS[lang]
    nforms = 3 if lang.startswith("sr") else 2
    for msg in PLAIN:
        tr = cat.get(msg)
        assert isinstance(tr, str) and tr.strip(), (lang, msg)
        assert placeholders(tr) == placeholders(msg), (lang, msg, tr)
        assert tags(tr) == tags(msg), (lang, msg, tr)
    for singular, plural in PLURAL.items():
        forms = cat.get(singular)
        assert isinstance(forms, list) and len(forms) == nforms, (lang, singular)
        for form in forms:
            assert placeholders(form) == placeholders(singular) | placeholders(plural), (lang, singular, form)


def test_serbian_latin_is_transliterated():
    assert i18n.to_latin("Љубав, ЊЕГОШ, Џак и ћуфте") == "Ljubav, NJEGOŠ, Džak i ćufte"
    assert i18n.gettext("Start quiz", "sr-Latn") == i18n.to_latin(i18n.gettext("Start quiz", "sr"))


def test_plural_rules():
    def form(n):
        return i18n.ngettext("{n} section", "{n} sections", n, "sr").replace(str(n), "N")

    assert form(1) == form(21) != form(2)
    assert form(2) == form(24) != form(5)
    assert form(5) == form(11) == form(12)
    assert i18n.plural_index("sr", 1) == 0 and i18n.plural_index("sr", 3) == 1
    assert i18n.plural_index("sr", 12) == 2 and i18n.plural_index("sr", 22) == 1
    assert i18n.plural_index("fr", 0) == 0 and i18n.plural_index("en", 0) == 1
    assert i18n.ngettext("{n} question", "{n} questions", 3, "en") == "3 questions"


def test_anonymous_pages_are_english(client):
    html = client.get("/").get_data(as_text=True)
    assert '<html lang="en" data-theme="auto">' in html
    assert "Live quizzes for Wikimedians" in html


def test_preferences_change_language_and_theme(app, client):
    login(client)
    resp = client.post("/preferences", data={"language": "de", "theme": "dark"}, follow_redirects=True)
    html = resp.get_data(as_text=True)
    assert '<html lang="de" data-theme="dark">' in html
    assert i18n.gettext("Preferences saved.", "de") in html
    assert i18n.gettext("My quizzes", "de") in client.get("/").get_data(as_text=True)
    user = db.session.execute(db.select(User).filter_by(username="Alice")).scalar_one()
    assert (user.language, user.theme) == ("de", "dark")
    # Unknown values are ignored.
    client.post("/preferences", data={"language": "xx", "theme": "neon"})
    db.session.refresh(user)
    assert (user.language, user.theme) == ("de", "dark")


def test_preferences_need_login(client):
    assert client.get("/preferences").status_code == 302


def test_scripts_get_their_messages(client):
    login(client)
    client.post("/preferences", data={"language": "fr", "theme": "auto"})
    html = client.get("/").get_data(as_text=True)
    assert '"lang": "fr"' in html and '"Music on": "' in html
    assert '"Start quiz"' not in html  # only what the scripts use


def _quiz(client, language):
    client.post("/quiz/new")
    quiz = db.session.execute(db.select(Quiz).order_by(Quiz.id.desc())).scalars().first()
    quiz.language = language
    db.session.commit()
    return quiz


def test_players_see_the_quiz_language(app, client):
    login(client)
    quiz = _quiz(client, "it")
    html = client.get(f"/j/{quiz.join_code}").get_data(as_text=True)
    assert '<html lang="it"' in html
    assert i18n.gettext("This page refreshes by itself. Keep it open.", "it") in html


def test_unsupported_quiz_language_falls_back_to_english(app, client):
    login(client)
    client.post("/preferences", data={"language": "es", "theme": "auto"})
    quiz = _quiz(client, "hu")
    html = client.get(f"/j/{quiz.join_code}").get_data(as_text=True)
    assert '<html lang="en"' in html and "opened this quiz yet." in html


def test_quiz_language_is_saved_and_validated(app, client):
    login(client)
    quiz = _quiz(client, "en")
    data = client.get(f"/api/quiz/{quiz.id}").get_json()["quiz"]
    data["language"] = "sr-Latn"
    assert client.put(f"/api/quiz/{quiz.id}", json=data).get_json()["ok"]
    assert db.session.get(Quiz, quiz.id).language == "sr-Latn"
    data["language"] = "klingon"
    client.put(f"/api/quiz/{quiz.id}", json=data)
    assert db.session.get(Quiz, quiz.id).language == "en"


def test_new_quiz_uses_the_users_language(app, client):
    login(client)
    client.post("/preferences", data={"language": "sr", "theme": "auto"})
    client.post("/quiz/new")
    quiz = db.session.execute(db.select(Quiz).order_by(Quiz.id.desc())).scalars().first()
    assert quiz.language == "sr"
    assert quiz.title == i18n.gettext("Untitled quiz", "sr")


def test_error_pages_are_translated(client):
    login(client)
    client.post("/preferences", data={"language": "es", "theme": "auto"})
    html = client.get("/no-such-page").get_data(as_text=True)
    assert i18n.gettext("Not found", "es") in html


def test_live_game_speaks_the_quiz_language(app, client):
    from wikiquiz import live
    from wikiquiz.models import Game

    login(client)
    quiz = _quiz(client, "de")
    game = Game(quiz=quiz)
    db.session.add(game)
    db.session.commit()
    snap = live.host_snapshot(game, live.base_snapshot(game, []))
    assert snap["next_label"] == i18n.gettext("Start quiz", "de") != "Start quiz"
    assert snap["quiz"]["language"] == "de"
    html = client.get(f"/quiz/{quiz.id}/host").get_data(as_text=True)
    assert '<html lang="de"' in html and 'data-content-lang="de"' in html

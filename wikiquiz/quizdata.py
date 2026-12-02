"""Quiz <-> JSON-able dict: serialisation, cleaning, validation and saving.

The editor, the Google Doc importer and duplication all go through the same
dict shape::

    {"title", "description", "language", "default_time_limit",
     "sections": [{"id", "tmp", "title", "description", "image",
                   "questions": [{"id", "tmp", "type", "text", "image", "time_limit", "points",
                                  "options": [{"id", "tmp", "text", "correct"}]}]}]}

``id`` is the database id of an existing row (or None); ``tmp`` is a
client-side key for new rows, echoed back in the id map after saving.
"""

from __future__ import annotations

from .commons import normalize_filename
from .i18n import QUIZ_LANGUAGES, _
from .extensions import db
from .models import QUESTION_TYPES, AnswerOption, Question, Quiz, Section

MAX_TITLE = 255
MAX_TEXT = 2000
MAX_OPTION = 500
MAX_SECTIONS = 100
MAX_QUESTIONS = 500
MAX_OPTIONS = 8
MIN_TIME, MAX_TIME = 5, 600
MAX_POINTS = 100_000
DEFAULT_TIME = 20
DEFAULT_POINTS = 1000


class QuizDataError(ValueError):
    pass


def _str(value, limit: int) -> str:
    if value is None:
        return ""
    if not isinstance(value, (str, int, float)):
        raise QuizDataError(_("Expected text."))
    return str(value).strip()[:limit]


def _int(value, lo: int, hi: int, default: int | None) -> int | None:
    if value in (None, ""):
        return default
    try:
        n = int(value)
    except (TypeError, ValueError):
        raise QuizDataError(_("Expected a number, got {value}.", value=repr(value))) from None
    return max(lo, min(hi, n))


def _list(value, what: str) -> list:
    if value is None:
        return []
    if not isinstance(value, list):
        raise QuizDataError(_("Malformed quiz data ({what}).", what=what))
    return value


def _ident(item: dict) -> tuple[int | None, str | None]:
    raw_id = item.get("id")
    ident = raw_id if isinstance(raw_id, int) and not isinstance(raw_id, bool) else None
    tmp = item.get("tmp")
    return ident, (str(tmp)[:64] if tmp not in (None, "") else None)


def clean(data) -> dict:
    """Validate the *shape* of incoming data and normalise values.

    Raises QuizDataError for malformed input. Content problems (missing
    correct answer, ...) are reported by problems(), not raised.
    """
    if not isinstance(data, dict):
        raise QuizDataError(_("Malformed quiz data ({what}).", what="quiz"))
    sections = _list(data.get("sections"), "sections")
    if len(sections) > MAX_SECTIONS:
        raise QuizDataError(_("At most {max} sections are allowed.", max=MAX_SECTIONS))
    out = {
        "title": _str(data.get("title"), MAX_TITLE),
        "description": _str(data.get("description"), MAX_TEXT),
        "language": data.get("language") if data.get("language") in QUIZ_LANGUAGES else "en",
        "default_time_limit": _int(data.get("default_time_limit"), MIN_TIME, MAX_TIME, DEFAULT_TIME),
        "sections": [],
    }
    total_q = 0
    for s in sections:
        if not isinstance(s, dict):
            raise QuizDataError(_("Malformed quiz data ({what}).", what="section"))
        sid, stmp = _ident(s)
        sec = {
            "id": sid,
            "tmp": stmp,
            "title": _str(s.get("title"), MAX_TITLE),
            "description": _str(s.get("description"), MAX_TEXT),
            "image": normalize_filename(_str(s.get("image"), 1024)),
            "questions": [],
        }
        for q in _list(s.get("questions"), "questions"):
            if not isinstance(q, dict):
                raise QuizDataError(_("Malformed quiz data ({what}).", what="question"))
            total_q += 1
            qtype = q.get("type") or "single_choice"
            if qtype not in QUESTION_TYPES:
                raise QuizDataError(_("Malformed quiz data ({what}).", what=f"type {qtype!r}"))
            qid, qtmp = _ident(q)
            options = _list(q.get("options"), "options")
            if len(options) > MAX_OPTIONS:
                raise QuizDataError(_("At most {max} answers per question are allowed.", max=MAX_OPTIONS))
            question = {
                "id": qid,
                "tmp": qtmp,
                "type": qtype,
                "text": _str(q.get("text"), MAX_TEXT),
                "image": normalize_filename(_str(q.get("image"), 1024)),
                "time_limit": _int(q.get("time_limit"), MIN_TIME, MAX_TIME, None),
                "points": _int(q.get("points"), 0, MAX_POINTS, DEFAULT_POINTS),
                "options": [],
            }
            for o in options:
                if not isinstance(o, dict):
                    raise QuizDataError(_("Malformed quiz data ({what}).", what="answer"))
                oid, otmp = _ident(o)
                question["options"].append(
                    {"id": oid, "tmp": otmp, "text": _str(o.get("text"), MAX_OPTION), "correct": bool(o.get("correct"))}
                )
            sec["questions"].append(question)
        out["sections"].append(sec)
    if total_q > MAX_QUESTIONS:
        raise QuizDataError(_("At most {max} questions are allowed.", max=MAX_QUESTIONS))
    return out


def problems(data: dict) -> list[dict]:
    """Content problems that prevent hosting. Each: {"text", "section", "question"}."""
    out: list[dict] = []

    def add(text, si=None, qi=None):
        out.append({"text": text, "section": si, "question": qi})

    if not data.get("title"):
        add(_("The quiz has no title."))
    n = 0
    for si, sec in enumerate(data.get("sections", [])):
        for qi, q in enumerate(sec.get("questions", [])):
            n += 1
            if not q.get("text"):
                add(_("Question {n} has no text.", n=n), si, qi)
            opts = q.get("options", [])
            filled = [o for o in opts if o.get("text")]
            if len(filled) < 2:
                add(_("Question {n} needs at least two answers.", n=n), si, qi)
            if len(filled) != len(opts):
                add(_("Question {n} has an empty answer.", n=n), si, qi)
            correct = sum(1 for o in opts if o.get("correct"))
            if correct == 0:
                add(_("Question {n} has no correct answer marked.", n=n), si, qi)
            elif correct > 1:
                add(_("Question {n} has {count} answers marked correct; mark exactly one.", n=n, count=correct), si, qi)
    if n == 0:
        add(_("The quiz has no questions."))
    return out


def to_dict(quiz: Quiz) -> dict:
    return {
        "id": quiz.id,
        "title": quiz.title,
        "description": quiz.description,
        "language": quiz.language,
        "default_time_limit": quiz.default_time_limit,
        "sections": [
            {
                "id": s.id,
                "title": s.title,
                "description": s.description,
                "image": s.image,
                "questions": [
                    {
                        "id": q.id,
                        "type": q.type,
                        "text": q.text,
                        "image": q.image,
                        "time_limit": q.time_limit,
                        "points": q.points,
                        "options": [{"id": o.id, "text": o.text, "correct": o.is_correct} for o in q.options],
                    }
                    for q in s.questions
                ],
            }
            for s in quiz.sections
        ],
    }


def strip_ids(data: dict) -> dict:
    """Copy of a dict with all ids removed (for duplication/import)."""
    data = clean(data)
    for s in data["sections"]:
        s["id"] = None
        for q in s["questions"]:
            q["id"] = None
            for o in q["options"]:
                o["id"] = None
    return data


def apply(quiz: Quiz, data: dict) -> dict[str, int]:
    """Write cleaned data onto quiz (upserting by id). Returns {tmp: new id}.

    Ids that don't belong to this quiz are ignored (a new row is created).
    Rows missing from data are deleted. Does not commit.
    """
    quiz.title = data["title"]
    quiz.description = data["description"]
    quiz.language = data["language"]
    quiz.default_time_limit = data["default_time_limit"]

    old_sections = {s.id: s for s in quiz.sections}
    old_questions = {q.id: q for s in quiz.sections for q in s.questions}
    old_options = {o.id: o for q in old_questions.values() for o in q.options}
    created: list[tuple[str, object]] = []

    def take(pool, item, cls):
        obj = pool.pop(item["id"], None) if item["id"] is not None else None
        if obj is None:
            obj = cls()
            if item.get("tmp"):
                created.append((item["tmp"], obj))
        return obj

    new_sections = []
    for si, sd in enumerate(data["sections"]):
        sec = take(old_sections, sd, Section)
        sec.position = si
        sec.title = sd["title"]
        sec.description = sd["description"]
        sec.image = sd["image"]
        new_questions = []
        for qi, qd in enumerate(sd["questions"]):
            q = take(old_questions, qd, Question)
            q.position = qi
            q.type = qd["type"]
            q.text = qd["text"]
            q.image = qd["image"]
            q.time_limit = qd["time_limit"]
            q.points = qd["points"]
            new_options = []
            for oi, od in enumerate(qd["options"]):
                o = take(old_options, od, AnswerOption)
                o.position = oi
                o.text = od["text"]
                o.is_correct = od["correct"]
                new_options.append(o)
            q.options = new_options
            new_questions.append(q)
        sec.questions = new_questions
        new_sections.append(sec)
    quiz.sections = new_sections
    # Anything left in the pools was removed in the editor.
    for pool in (old_options, old_questions, old_sections):
        for obj in pool.values():
            if obj in db.session:
                db.session.delete(obj)
    db.session.flush()
    return {tmp: obj.id for tmp, obj in created}


def image_names(data: dict) -> list[str]:
    names = []
    for s in data["sections"]:
        names.append(s["image"])
        names.extend(q["image"] for q in s["questions"])
    return [n for n in names if n]


def blank_quiz_data(title: str = "", language: str = "en") -> dict:
    return clean(
        {
            "title": title,
            "language": language,
            "sections": [
                {
                    "title": _("Section {n}", n=1),
                    "questions": [{"text": "", "options": [{"text": ""}, {"text": ""}, {"text": ""}]}],
                }
            ],
        }
    )

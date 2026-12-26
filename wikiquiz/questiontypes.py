"""Question types: what each one stores, how players answer it, how it is scored and summed up.

Every question has a ``type`` (a key of TYPES), answer options (``AnswerOption``
rows, used by the types that have options) and ``settings``, a small JSON dict
for everything else (a scale's range, a map target, ...).

A player's answer is stored in ``Response.value`` as a JSON dict whose shape
depends on the type's *input*:

==========  =======================================  ============================
input       answer value                             types
==========  =======================================  ============================
choice      {"options": [option id, ...]}            single_choice, multi_select,
                                                     true_false, poll_choice, yes_no
text        {"text": "..."} (short)                  type_answer
words       {"words": ["...", ...]}                  word_cloud
longtext    {"texts": [{"text": "...", "at": ms}]}   open_text  (older rows: {"text": "..."})

Word clouds and open answers take several answers per person, sent one at a time
(settings.entries is the most a person may send; None means no limit).
number      {"number": 12.5}                         number_guess, number
slider      {"number": 7}                            scale
order       {"order": [option id, ...]}              ordering, ranking
map         {"lat": 44.8, "lon": 20.5}               map_pin, map
==========  =======================================  ============================

*Scored* types have a right answer and earn points (in quizzes); the others are
opinion questions (polls, or unscored questions inside a quiz).
"""

from __future__ import annotations

import math
import random
import re
import statistics
import unicodedata
from collections import Counter
from dataclasses import dataclass

from .i18n import N_


@dataclass(frozen=True)
class QType:
    input: str
    scored: bool
    options: bool  # uses answer options
    fixed_options: int = 0  # exactly this many options (true/false, yes/no)
    multiple: bool = False  # choice: several options may be picked


TYPES: dict[str, QType] = {
    # Quiz questions (scored)
    "single_choice": QType("choice", True, True),
    "multi_select": QType("choice", True, True, multiple=True),
    "true_false": QType("choice", True, True, fixed_options=2),
    "type_answer": QType("text", True, True),
    "ordering": QType("order", True, True),
    "number_guess": QType("number", True, False),
    "map_pin": QType("map", True, False),
    # Poll / opinion questions (not scored)
    "poll_choice": QType("choice", False, True),
    "yes_no": QType("choice", False, True, fixed_options=2),
    "word_cloud": QType("words", False, False),
    "open_text": QType("longtext", False, False),
    "scale": QType("slider", False, False),
    "ranking": QType("order", False, True),
    "map": QType("map", False, False),
    "number": QType("number", False, False),
}

# Names shown to quizmasters (same as the editor's), translated with i18n.gettext.
LABELS: dict[str, str] = {
    "single_choice": N_("Single choice"),
    "multi_select": N_("Multiple select"),
    "true_false": N_("True or false"),
    "type_answer": N_("Type the answer"),
    "ordering": N_("Put in order"),
    "number_guess": N_("Guess the number"),
    "map_pin": N_("Find on the map"),
    "poll_choice": N_("Multiple choice"),
    "yes_no": N_("Yes or no"),
    "word_cloud": N_("Word cloud"),
    "open_text": N_("Open answers"),
    "scale": N_("Scale"),
    "ranking": N_("Ranking"),
    "map": N_("Pins on a map"),
    "number": N_("Number"),
}

QUIZ_TYPES = [k for k, v in TYPES.items() if v.scored]
POLL_TYPES = [k for k, v in TYPES.items() if not v.scored]

MAX_SHORT = 60
MAX_WORD = 25
MAX_LONG = 500
MAX_ENTRIES = 100  # per person, also when the quiz says "no limit"
DEFAULT_WORD_ENTRIES = 3
MAX_NUMBER = 1e12
MAX_SCALE_SPAN = 100
MAX_TEXTS_SHOWN = 200
MAX_POINTS_SHOWN = 1000
MAX_WORDS_SHOWN = 80
DEFAULT_RADIUS_KM = 500
EARTH_KM = 6371.0


class AnswerError(ValueError):
    """A malformed answer; the message is an untranslated msgid."""


def qtype(name: str) -> QType:
    return TYPES.get(name) or TYPES["single_choice"]


# --- settings ------------------------------------------------------------------------

def _num(value, lo: float, hi: float) -> float | None:
    if value in (None, "") or isinstance(value, bool):
        return None
    try:
        n = float(value)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(n):
        return None
    return max(lo, min(hi, n))


def _whole(n: float | None) -> int | float | None:
    return int(n) if n is not None and n == int(n) else n


def _text(value, limit: int) -> str:
    return " ".join(str(value).split())[:limit] if isinstance(value, (str, int, float)) else ""


def clean_settings(type_: str, raw) -> dict:
    """Keep only the settings this type uses, with sane values."""
    raw = raw if isinstance(raw, dict) else {}
    out: dict = {}
    if type_ == "poll_choice":
        out["multiple"] = bool(raw.get("multiple"))
    elif type_ in ("number_guess", "number"):
        out["unit"] = _text(raw.get("unit", ""), 20)
        if type_ == "number_guess":
            out["answer"] = _whole(_num(raw.get("answer"), -MAX_NUMBER, MAX_NUMBER))
            out["tolerance"] = _whole(_num(raw.get("tolerance"), 0, MAX_NUMBER)) or 0
    elif type_ == "map_pin":
        out["lat"] = _num(raw.get("lat"), -90, 90)
        out["lon"] = _num(raw.get("lon"), -180, 180)
        out["radius_km"] = _whole(_num(raw.get("radius_km"), 1, 20000)) or DEFAULT_RADIUS_KM
    elif type_ == "scale":
        lo = _num(raw.get("min"), -1000, 1000)
        hi = _num(raw.get("max"), -1000, 1000)
        out["min"] = int(lo) if lo is not None else 1
        out["max"] = int(hi) if hi is not None else 10
        out["min_label"] = _text(raw.get("min_label", ""), 60)
        out["max_label"] = _text(raw.get("max_label", ""), 60)
    elif type_ in ("word_cloud", "open_text"):
        n = _num(raw.get("entries"), 1, MAX_ENTRIES)
        out["entries"] = int(n) if n is not None else None
    return out


def public_settings(type_: str, settings: dict | None) -> dict:
    """Settings players may see while answering (no answer key)."""
    s = dict(settings or {})
    for secret in ("answer", "tolerance", "lat", "lon", "radius_km"):
        s.pop(secret, None)
    return s


def settings_problems(type_: str, settings: dict) -> list[str]:
    """Untranslated messages (with a {n} placeholder for the question number)."""
    if type_ == "number_guess" and settings.get("answer") is None:
        return [N_("Question {n} needs the correct number.")]
    if type_ == "map_pin" and (settings.get("lat") is None or settings.get("lon") is None):
        return [N_("Question {n} needs the correct place on the map.")]
    if type_ == "scale":
        if settings["min"] >= settings["max"]:
            return [N_("Question {n}: the scale's lowest value must be smaller than its highest.")]
        if settings["max"] - settings["min"] > MAX_SCALE_SPAN:
            return [N_("Question {n}: the scale can have at most 100 steps.")]
    return []


# --- answers ---------------------------------------------------------------------------

def normalize_text(text: str) -> str:
    """Comparison key: case, accents, punctuation and extra spaces don't matter."""
    text = unicodedata.normalize("NFKD", text.casefold())
    text = "".join(ch for ch in text if not unicodedata.combining(ch))
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def parse_answer(question, data: dict) -> dict:
    """Validate a player's answer to question and return the value to store."""
    qt = qtype(question.type)
    option_ids = [o.id for o in question.options]
    if qt.input == "choice":
        raw = data.get("options")
        if raw is None and data.get("option_id") is not None:
            raw = [data.get("option_id")]
        if not isinstance(raw, list):
            raise AnswerError(N_("Unknown answer."))
        picked = []
        for oid in raw:
            if isinstance(oid, bool) or not isinstance(oid, int) or oid not in option_ids:
                raise AnswerError(N_("Unknown answer."))
            if oid not in picked:
                picked.append(oid)
        multiple = qt.multiple or bool((question.settings or {}).get("multiple"))
        if not picked or (len(picked) > 1 and not multiple):
            raise AnswerError(N_("Unknown answer."))
        return {"options": sorted(picked, key=option_ids.index)}
    if qt.input in ("text", "longtext"):
        limit = MAX_SHORT if qt.input == "text" else MAX_LONG
        raw = data.get("text")
        text = raw.strip()[:limit] if isinstance(raw, str) else ""
        if qt.input == "text":
            text = " ".join(text.split())
        if not text:
            raise AnswerError(N_("Type an answer first."))
        return {"text": text} if qt.input == "text" else {"texts": [{"text": text}]}
    if qt.input == "words":
        raw = data.get("words")
        if isinstance(raw, str):
            raw = [raw]
        if not isinstance(raw, list):
            raise AnswerError(N_("Type an answer first."))
        words = []
        for w in raw:
            w = " ".join(w.split())[:MAX_WORD] if isinstance(w, str) else ""
            if w and normalize_text(w) and normalize_text(w) not in map(normalize_text, words):
                words.append(w)
        if not words:
            raise AnswerError(N_("Type an answer first."))
        return {"words": words[:entry_limit(question)]}
    if qt.input in ("number", "slider"):
        n = _num(data.get("number"), -math.inf, math.inf)
        if n is None or abs(n) > MAX_NUMBER:
            raise AnswerError(N_("Enter a number."))
        if qt.input == "slider":
            s = question.settings or {}
            if n != int(n) or not s.get("min", 1) <= n <= s.get("max", 10):
                raise AnswerError(N_("Enter a number."))
        return {"number": _whole(n)}
    if qt.input == "order":
        raw = data.get("order")
        if not isinstance(raw, list) or sorted(map(str, raw)) != sorted(map(str, option_ids)) or \
                any(isinstance(x, bool) or not isinstance(x, int) for x in raw):
            raise AnswerError(N_("Unknown answer."))
        return {"order": raw}
    if qt.input == "map":
        lat = _num(data.get("lat"), -math.inf, math.inf)
        lon = _num(data.get("lon"), -math.inf, math.inf)
        if lat is None or lon is None or not -90 <= lat <= 90 or not -180 <= lon <= 180:
            raise AnswerError(N_("Tap the map to place your pin."))
        return {"lat": round(lat, 4), "lon": round(lon, 4)}
    raise AnswerError(N_("Unknown answer."))


def entry_limit(question) -> int:
    """How many answers one person may send to a word cloud or open-answers question."""
    n = (question.settings or {}).get("entries")
    return min(n, MAX_ENTRIES) if isinstance(n, int) and n > 0 else MAX_ENTRIES


def entry_count(value: dict | None) -> int:
    value = value or {}
    if "words" in value:
        return len(value["words"])
    return len(_texts(value))


def _texts(value: dict) -> list[dict]:
    if "texts" in value:
        return value["texts"]
    return [{"text": value["text"], "at": 0}] if value.get("text") else []


def add_entries(question, old: dict | None, new: dict, at_ms: int) -> dict:
    """Add a newly sent answer (from parse_answer) to what the person sent before.

    Raises AnswerError when the person has used up their answers or sent nothing new."""
    limit = entry_limit(question)
    if entry_count(old) >= limit:
        raise AnswerError(N_("You already answered."))
    if "words" in new:
        words = list((old or {}).get("words", []))
        seen = {normalize_text(w) for w in words}
        fresh = [w for w in new["words"] if normalize_text(w) not in seen]
        if not fresh:
            raise AnswerError(N_("You already sent that."))
        return {"words": (words + fresh)[:limit]}
    texts = [dict(x) for x in _texts(old or {})]
    for x in new["texts"]:
        if any(y["text"] == x["text"] for y in texts):
            raise AnswerError(N_("You already sent that."))
        texts.append({"text": x["text"], "at": at_ms})
    return {"texts": texts[:limit]}


def response_value(response) -> dict | None:
    """A response's answer value (also for rows saved before answer values existed)."""
    if response.value:
        return response.value
    if response.option_id is not None:
        return {"options": [response.option_id]}
    return None


# --- scoring ----------------------------------------------------------------------------

def distance_km(lat1, lon1, lat2, lon2) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * EARTH_KM * math.asin(min(1.0, math.sqrt(a)))


def _falloff(distance: float, radius: float) -> float:
    """Full marks within radius, then linearly less, nothing beyond three times the radius."""
    if distance <= radius:
        return 1.0
    if radius <= 0:
        return 0.0
    return max(0.0, 1 - (distance - radius) / (2 * radius))


def grade(question, value: dict) -> float | None:
    """Fraction of the points the answer earns (1.0 = fully correct), or None if not scored."""
    qt = qtype(question.type)
    if not qt.scored:
        return None
    s = question.settings or {}
    if qt.input == "choice":
        right = {o.id for o in question.options if o.is_correct}
        return 1.0 if set(value.get("options", [])) == right else 0.0
    if qt.input == "text":
        accepted = {normalize_text(o.text) for o in question.options if o.text}
        return 1.0 if normalize_text(value.get("text", "")) in accepted else 0.0
    if qt.input == "order":
        right = [o.id for o in question.options]
        got = value.get("order", [])
        return sum(1 for a, b in zip(right, got) if a == b) / len(right) if right else 0.0
    if qt.input == "number":
        if s.get("answer") is None:
            return 0.0
        return _falloff(abs(value["number"] - s["answer"]), s.get("tolerance") or 0)
    if qt.input == "map":
        if s.get("lat") is None or s.get("lon") is None:
            return 0.0
        d = distance_km(value["lat"], value["lon"], s["lat"], s["lon"])
        return _falloff(d, s.get("radius_km") or DEFAULT_RADIUS_KM)
    return 0.0


def answer_key(question) -> dict:
    """The right answer, shown at the reveal."""
    qt = qtype(question.type)
    if not qt.scored:
        return {}
    s = question.settings or {}
    if qt.input == "choice":
        return {"options": [o.id for o in question.options if o.is_correct]}
    if qt.input == "text":
        return {"texts": [o.text for o in question.options if o.text]}
    if qt.input == "order":
        return {"order": [o.id for o in question.options]}
    if qt.input == "number":
        return {"number": s.get("answer"), "tolerance": s.get("tolerance") or 0, "unit": s.get("unit", "")}
    if qt.input == "map":
        return {"lat": s.get("lat"), "lon": s.get("lon"), "radius_km": s.get("radius_km")}
    return {}


def display_options(question, seed: str):
    """Options in the order players see them: shuffled for ordering/ranking (so the order isn't given away)."""
    opts = list(question.options)
    if qtype(question.type).input == "order":
        rng = random.Random(seed)
        for _ in range(5):
            rng.shuffle(opts)
            if len(opts) < 2 or opts != list(question.options):
                break
    return opts


# --- results ------------------------------------------------------------------------------

def _bins(values: list[float], lo: float, hi: float, integer_steps: bool) -> list[dict]:
    if integer_steps and hi - lo <= 20:
        counts = Counter(int(v) for v in values)
        return [{"lo": v, "hi": v, "count": counts.get(v, 0)} for v in range(int(lo), int(hi) + 1)]
    if hi == lo:
        return [{"lo": _whole(lo), "hi": _whole(hi), "count": len(values)}]
    n = 10
    width = (hi - lo) / n
    counts = [0] * n
    for v in values:
        counts[min(n - 1, int((v - lo) / width))] += 1
    return [{"lo": _whole(round(lo + i * width, 6)), "hi": _whole(round(lo + (i + 1) * width, 6)), "count": c}
            for i, c in enumerate(counts)]


def _stats(values: list[float]) -> dict:
    if not values:
        return {"mean": None, "median": None, "min": None, "max": None}
    return {
        "mean": round(statistics.fmean(values), 2),
        "median": _whole(statistics.median(values)),
        "min": _whole(min(values)),
        "max": _whole(max(values)),
    }


def hidden_key_word(word: str) -> str:
    return "w:" + normalize_text(word)


def hidden_key_response(response_id: int, index: int = 0) -> str:
    """Key for one open answer: the response, and which of the person's answers it is."""
    return f"r:{response_id}:{index}"


def summarize(question, responses, hidden: set[str] | frozenset = frozenset()) -> dict:
    """What the projector shows about the answers to question.

    responses: Response rows. hidden: moderation keys (see hidden_key_*) the host removed.
    """
    qt = qtype(question.type)
    rows = [(r, response_value(r)) for r in responses]
    rows = [(r, v) for r, v in rows if v]
    out: dict = {"input": qt.input, "total": len(rows)}
    if qt.input == "choice":
        counts = Counter(oid for _r, v in rows for oid in v.get("options", []))
        out["counts"] = {str(o.id): counts.get(o.id, 0) for o in question.options}
    elif qt.input == "text":
        groups: dict[str, Counter] = {}
        for _r, v in rows:
            groups.setdefault(normalize_text(v["text"]), Counter())[v["text"]] += 1
        accepted = {normalize_text(o.text) for o in question.options if o.text}
        items = [
            {"text": forms.most_common(1)[0][0], "count": sum(forms.values()),
             "correct": key in accepted if qt.scored else None}
            for key, forms in groups.items() if key
        ]
        items.sort(key=lambda d: (-d["count"], d["text"].casefold()))
        out["answers"] = items[:30]
    elif qt.input == "words":
        groups = {}
        for _r, v in rows:
            for w in v.get("words", []):
                key = normalize_text(w)
                if key and hidden_key_word(w) not in hidden:
                    groups.setdefault(key, Counter())[w.casefold()] += 1
        items = [[forms.most_common(1)[0][0], sum(forms.values())] for forms in groups.values()]
        items.sort(key=lambda d: (-d[1], d[0]))
        out["words"] = items[:MAX_WORDS_SHOWN]
    elif qt.input == "longtext":
        texts = []
        for r, v in rows:
            for i, x in enumerate(_texts(v)):
                key = hidden_key_response(r.id, i)
                # "r:<id>" is how one answer was hidden before people could send several.
                if key not in hidden and not (i == 0 and f"r:{r.id}" in hidden):
                    texts.append((x.get("at") or 0, r.id, i, x["text"]))
        texts.sort(reverse=True)  # newest first
        out["texts"] = [{"id": f"{rid}:{i}", "text": text} for _at, rid, i, text in texts[:MAX_TEXTS_SHOWN]]
    elif qt.input in ("number", "slider"):
        values = [float(v["number"]) for _r, v in rows]
        out.update(_stats(values))
        s = question.settings or {}
        if qt.input == "slider":
            lo, hi = s.get("min", 1), s.get("max", 10)
            out["bins"] = _bins(values, lo, hi, True)
        elif values:
            lo, hi = min(values), max(values)
            key = s.get("answer") if qt.scored else None
            if key is not None:
                lo, hi = min(lo, key), max(hi, key)
            out["bins"] = _bins(values, lo, hi, all(v == int(v) for v in values) and lo == int(lo) and hi == int(hi))
        else:
            out["bins"] = []
    elif qt.input == "order":
        n = len(question.options)
        positions: dict[int, list[int]] = {o.id: [] for o in question.options}
        for _r, v in rows:
            for pos, oid in enumerate(v.get("order", [])):
                if oid in positions:
                    positions[oid].append(pos + 1)
        avg = {oid: (statistics.fmean(p) if p else None) for oid, p in positions.items()}
        ranked = sorted(question.options, key=lambda o: (avg[o.id] is None, avg[o.id] or n, o.position))
        out["ranking"] = [{"id": o.id, "avg": round(avg[o.id], 2) if avg[o.id] is not None else None} for o in ranked]
        if qt.scored:
            out["all_right"] = sum(1 for _r, v in rows if v.get("order") == [o.id for o in question.options])
    elif qt.input == "map":
        out["points"] = [[v["lat"], v["lon"]] for _r, v in rows][:MAX_POINTS_SHOWN]
    return out

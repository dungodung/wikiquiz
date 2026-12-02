"""Interface translations and theme preferences.

Messages are written in English in the code. ``_()`` / ``_n()`` look them up in
``translations/<lang>.json``, which map the English text (the msgid) to the
translation. For a plural message the key is the singular form and the value is
a list of plural forms, in CLDR order for that language. ``{name}`` placeholders
are filled in after translating.

Serbian Latin (``sr-Latn``) is transliterated from the Cyrillic catalog.

The language of a request is ``g.lang``: the logged-in user's preference,
replaced by the quiz's language on the pages quiz players and the projector
see. Code without a request (the live game) passes the language explicitly.
"""

from __future__ import annotations

import json
import re
from pathlib import Path

from flask import g, has_app_context
from markupsafe import Markup

DEFAULT = "en"

# Interface languages, in menu order.
LANGUAGES: dict[str, str] = {
    "en": "English",
    "de": "Deutsch",
    "fr": "Français",
    "it": "Italiano",
    "es": "Español",
    "sr": "Српски (ћирилица)",
    "sr-Latn": "Srpski (latinica)",
}

# Languages a quiz can be written in. Those in LANGUAGES also switch the interface;
# for the rest, players see the interface in English.
OTHER_QUIZ_LANGUAGES: dict[str, str] = {
    "ar": "العربية",
    "bg": "Български",
    "bn": "বাংলা",
    "bs": "Bosanski",
    "ca": "Català",
    "cs": "Čeština",
    "cy": "Cymraeg",
    "da": "Dansk",
    "el": "Ελληνικά",
    "eo": "Esperanto",
    "et": "Eesti",
    "eu": "Euskara",
    "fa": "فارسی",
    "fi": "Suomi",
    "ga": "Gaeilge",
    "gl": "Galego",
    "he": "עברית",
    "hi": "हिन्दी",
    "hr": "Hrvatski",
    "hu": "Magyar",
    "hy": "Հայերեն",
    "id": "Bahasa Indonesia",
    "is": "Íslenska",
    "ja": "日本語",
    "ka": "ქართული",
    "ko": "한국어",
    "lt": "Lietuvių",
    "lv": "Latviešu",
    "mk": "Македонски",
    "ms": "Bahasa Melayu",
    "mt": "Malti",
    "nl": "Nederlands",
    "no": "Norsk",
    "pl": "Polski",
    "pt": "Português",
    "ro": "Română",
    "ru": "Русский",
    "sk": "Slovenčina",
    "sl": "Slovenščina",
    "sq": "Shqip",
    "sv": "Svenska",
    "sw": "Kiswahili",
    "ta": "தமிழ்",
    "th": "ไทย",
    "tr": "Türkçe",
    "uk": "Українська",
    "ur": "اردو",
    "vi": "Tiếng Việt",
    "zh": "中文",
}
QUIZ_LANGUAGES: dict[str, str] = {**LANGUAGES, **OTHER_QUIZ_LANGUAGES}

THEMES = ("auto", "light", "dark")

HERE = Path(__file__).parent
CATALOG_DIR = HERE / "translations"

# --- Serbian Cyrillic -> Latin ---------------------------------------------------------

_CYR = "абвгдђежзијклљмнњопрстћуфхцчџш"
_LAT = ["a", "b", "v", "g", "d", "đ", "e", "ž", "z", "i", "j", "k", "l", "lj", "m", "n", "nj", "o", "p",
        "r", "s", "t", "ć", "u", "f", "h", "c", "č", "dž", "š"]
_TRANSLIT = {c: lat for c, lat in zip(_CYR, _LAT)}
_TRANSLIT.update({c.upper(): lat.capitalize() for c, lat in zip(_CYR, _LAT)})


def to_latin(text: str) -> str:
    out = []
    for i, ch in enumerate(text):
        lat = _TRANSLIT.get(ch)
        if lat is None:
            out.append(ch)
        elif len(lat) == 2 and ch.isupper():
            # Љ/Њ/Џ: "LJ" inside an all-caps word, "Lj" otherwise.
            nxt = text[i + 1] if i + 1 < len(text) else ""
            prv = text[i - 1] if i else ""
            out.append(lat.upper() if (nxt.isupper() or (not nxt.isalpha() and prv.isupper())) else lat)
        else:
            out.append(lat)
    return "".join(out)


def _translit_value(value):
    return [to_latin(v) for v in value] if isinstance(value, list) else to_latin(value)


# --- catalogs ------------------------------------------------------------------------

def _load() -> dict[str, dict]:
    cats: dict[str, dict] = {"en": {}}
    for path in sorted(CATALOG_DIR.glob("*.json")):
        cats[path.stem] = json.loads(path.read_text(encoding="utf-8"))
    if "sr" in cats:
        cats["sr-Latn"] = {k: _translit_value(v) for k, v in cats["sr"].items()}
    return cats


CATALOGS = _load()


def plural_index(lang: str, n: int) -> int:
    """Index into the catalog's list of plural forms (CLDR cardinal rules)."""
    n = abs(int(n))
    if lang.startswith("sr"):
        if n % 10 == 1 and n % 100 != 11:
            return 0
        if 2 <= n % 10 <= 4 and not 12 <= n % 100 <= 14:
            return 1
        return 2
    if lang == "fr":
        return 0 if n <= 1 else 1
    return 0 if n == 1 else 1


def normalize(lang: str | None) -> str:
    return lang if lang in LANGUAGES else DEFAULT


def current() -> str:
    return g.get("lang", DEFAULT) if has_app_context() else DEFAULT


def gettext(msg: str, lang: str | None = None, **kw) -> str:
    text = CATALOGS.get(lang or current(), {}).get(msg, msg)
    if isinstance(text, list):
        text = text[0]
    return text.format(**kw) if kw else text


def ngettext(singular: str, plural: str, n: int, lang: str | None = None, **kw) -> str:
    lang = lang or current()
    forms = CATALOGS.get(lang, {}).get(singular)
    if isinstance(forms, list) and forms:
        text = forms[min(plural_index(lang, n), len(forms) - 1)]
    else:
        text = singular if n == 1 else plural
    return text.format(n=n, **kw)


def N_(msg: str) -> str:
    """Mark a message for translation without translating it (yet)."""
    return msg


_ = gettext
_n = ngettext


# --- Jinja helpers ----------------------------------------------------------------------

def template_gettext(msg: str, **kw) -> Markup:
    # Escape the translation, then fill in the (escaped) arguments; Markup arguments
    # such as links are kept as they are.
    text = CATALOGS.get(current(), {}).get(msg, msg)
    if isinstance(text, list):
        text = text[0]
    return Markup.escape(text).format(**kw) if kw else Markup.escape(text)


def template_ngettext(singular: str, plural: str, n: int, **kw) -> Markup:
    lang = current()
    forms = CATALOGS.get(lang, {}).get(singular)
    if isinstance(forms, list) and forms:
        text = forms[min(plural_index(lang, n), len(forms) - 1)]
    else:
        text = singular if n == 1 else plural
    return Markup.escape(text).format(n=n, **kw)


def template_html(msg: str, **kw) -> Markup:
    """A message whose translation contains (trusted) HTML such as <strong>."""
    return Markup(gettext(msg)).format(**kw) if kw else Markup(gettext(msg))


def link(href: str, text: str) -> Markup:
    return Markup('<a href="{}">{}</a>').format(href, text)


# --- messages used by the browser scripts --------------------------------------------------

_STR = r"""(?:'([^'\\\n]*)'|"([^"\\\n]*)")"""
_JS_T = re.compile(r"(?<![\w.$])t\(\s*" + _STR)
_JS_TN = re.compile(r"(?<![\w.$])tn\(\s*" + _STR + r"\s*,\s*" + _STR)


def js_message_ids() -> set[str]:
    ids: set[str] = set()
    for path in (HERE / "static" / "js").glob("*.js"):
        src = path.read_text(encoding="utf-8")
        for m in _JS_T.finditer(src):
            ids.add(m.group(1) if m.group(1) is not None else m.group(2))
        for m in _JS_TN.finditer(src):
            ids.add(m.group(1) if m.group(1) is not None else m.group(2))
    return ids


JS_IDS = js_message_ids()


def js_catalog(lang: str | None = None) -> dict:
    lang = lang or current()
    cat = CATALOGS.get(lang, {})
    return {"lang": lang, "messages": {k: cat[k] for k in sorted(JS_IDS) if k in cat}}


def init_app(app):
    app.jinja_env.globals.update(
        _=template_gettext,
        _n=template_ngettext,
        _html=template_html,
        js_catalog=js_catalog,
        link=link,
        LANGUAGES=LANGUAGES,
        quiz_language_names=QUIZ_LANGUAGES,
    )

"""Import a quiz from a Google Doc (via its public HTML export).

Expected document format:

* a paragraph in the **Title** style -> quiz title (optional **Subtitle** -> description)
* **Heading 1** (or Heading 2) -> a new section
* a top-level numbered/bulleted list item -> a question
* the nested (level 2) list items under it -> its answers; the **bold** one is correct
* a question type in square brackets at the start or end of the question, e.g.
  ``[Word cloud]`` or ``[Guess the number]`` (the type's name in any interface
  language). Without one, a question with answers is single choice (several bold
  answers: multiple select), or multiple choice in a poll. See TYPE_SYNTAX below
  for what the answers mean for each type; the help page (help_import.html)
  documents it for quizmasters.
* a line containing a Commons file (``File:Foo.jpg``, a commons.wikimedia.org or
  upload.wikimedia.org URL) -> image of the section/question just above it
* other paragraphs right after a heading -> section description; right after a
  question (before its answers) -> continuation of the question text

Images embedded in the document are not imported (only Commons images are
supported); they produce a warning.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from urllib.parse import parse_qs, urlparse

import requests
from bs4 import BeautifulSoup, NavigableString, Tag

from . import i18n
from . import questiontypes as qt
from .commons import looks_like_file, normalize_filename
from .i18n import _, _n
from .quizdata import MAX_OPTIONS, clean

DOC_ID_RE = re.compile(r"/document/(?:u/\d+/)?d/([A-Za-z0-9_-]{20,})")
EXPORT_URL = "https://docs.google.com/document/d/{id}/export?format=html"
LEVEL_RE = re.compile(r"lst-kix_[A-Za-z0-9]+-(\d+)")
COMMONS_REF_RE = re.compile(
    r"(https?://(?:commons\.wikimedia\.org|upload\.wikimedia\.org|[a-z\-]+\.wikipedia\.org)/\S+"
    r"|(?:File|Image|Datoteka|Датотека|Slika|Слика)\s*:\s*[^\n|\]]+?\.(?:jpe?g|png|gif|svg|webp|tiff?))",
    re.I,
)


class ImportFailed(Exception):
    pass


@dataclass
class ParseResult:
    data: dict
    warnings: list[str] = field(default_factory=list)


def extract_doc_id(url: str) -> str | None:
    url = (url or "").strip()
    m = DOC_ID_RE.search(url)
    if m:
        return m.group(1)
    if re.fullmatch(r"[A-Za-z0-9_-]{20,}", url):
        return url
    return None


def fetch_doc_html(url: str, user_agent: str) -> str:
    doc_id = extract_doc_id(url)
    if not doc_id:
        raise ImportFailed(_("That doesn't look like a Google Docs link (…/document/d/…)."))
    try:
        resp = requests.get(EXPORT_URL.format(id=doc_id), headers={"User-Agent": user_agent}, timeout=20)
    except requests.RequestException as e:
        raise ImportFailed(_("Could not reach Google Docs ({error}).", error=e.__class__.__name__)) from None
    if resp.status_code == 404:
        raise ImportFailed(_("Google Docs says this document doesn't exist."))
    if resp.status_code != 200:
        raise ImportFailed(_("Google Docs returned an error (HTTP {status}).", status=resp.status_code))
    html = resp.text
    if "doc-content" not in html[:200_000] or "accounts.google.com" in resp.url:
        raise ImportFailed(
            _("The document isn't public. In Google Docs, use Share → General access → “Anyone with the link” (Viewer), then try again.")
        )
    return html


# --- parsing -----------------------------------------------------------------------

def _bold_classes(soup: BeautifulSoup) -> set[str]:
    bold: set[str] = set()
    for style in soup.find_all("style"):
        css = style.get_text()
        for m in re.finditer(r"\.([A-Za-z0-9_-]+)\s*\{([^}]*)\}", css):
            weight = re.search(r"font-weight\s*:\s*(bold|[6-9]00)", m.group(2))
            if weight:
                bold.add(m.group(1))
    return bold


def _is_bold(node: Tag, bold_classes: set[str]) -> bool:
    """True if most of the visible text in node is bold."""
    total = bolded = 0
    for text in node.find_all(string=True):
        t = text.strip()
        if not t:
            continue
        total += len(t)
        parent = text.parent
        is_b = False
        while parent is not None and parent is not node.parent:
            if parent.name in ("b", "strong"):
                is_b = True
                break
            if set(parent.get("class") or []) & bold_classes:
                is_b = True
                break
            style = parent.get("style") or ""
            if re.search(r"font-weight\s*:\s*(bold|[6-9]00)", style):
                is_b = True
                break
            if parent is node:
                break
            parent = parent.parent
        if is_b:
            bolded += len(t)
    return total > 0 and bolded * 2 > total


def _text(node: Tag) -> str:
    # Google Docs splits runs into adjacent <span>s: join them without a separator.
    parts = []
    for el in node.descendants:
        if isinstance(el, NavigableString):
            parts.append(str(el))
        elif isinstance(el, Tag) and el.name == "br":
            parts.append(" ")
    return " ".join("".join(parts).split())


def _unwrap_google_url(href: str) -> str:
    u = urlparse(href)
    if u.netloc.endswith("google.com") and u.path == "/url":
        return parse_qs(u.query).get("q", [href])[0]
    return href


def _commons_ref(node: Tag) -> str | None:
    """A Commons file referenced by this paragraph (link or text), if any."""
    candidates = [_unwrap_google_url(a.get("href", "")) for a in node.find_all("a")]
    candidates.append(_text(node))
    for c in candidates:
        m = COMMONS_REF_RE.search(c or "")
        if m:
            name = normalize_filename(m.group(1))
            if looks_like_file(name):
                return name
    return None


def _list_level(li: Tag) -> int:
    for holder in (li, li.parent):
        if holder is None:
            continue
        for cls in holder.get("class") or []:
            m = LEVEL_RE.fullmatch(cls) or LEVEL_RE.match(cls)
            if m:
                return int(m.group(1))
    # Plain HTML nesting fallback: count list ancestors.
    return max(0, len([p for p in li.parents if p.name in ("ol", "ul")]) - 1)


def _iter_blocks(body: Tag):
    """Yield top-level block elements in document order, flattening lists into <li>s."""
    for child in body.children:
        if isinstance(child, NavigableString) or not isinstance(child, Tag):
            continue
        if child.name in ("ol", "ul"):
            yield from child.find_all("li")
        elif child.name == "div":
            yield from _iter_blocks(child)
        else:
            yield child


# --- question types ------------------------------------------------------------------

TAG_RE = re.compile(r"^\s*\[([^\[\]]{1,60})\]\s*|\s*\[([^\[\]]{1,60})\]\s*$")
PLUS_MINUS = r"(?:±|\+/-|\+-|\+ -)"
NUMBER_RE = re.compile(r"-?\d[\d\s.,'\u00a0\u202f]*")
COORD_RE = re.compile(
    r"(-?\d+(?:\.\d+)?)\s*°?\s*(?:(\d+(?:\.\d+)?)\s*['′’]\s*)?(?:(\d+(?:\.\d+)?)\s*(?:\"|″|''|”)\s*)?([NSEWnsew])?(?![\d.])"
)
RADIUS_RE = re.compile(PLUS_MINUS + r"\s*(\d+(?:[.,]\d+)?)\s*km\b", re.I)


def _key(name: str) -> str:
    return " ".join(name.casefold().replace("_", " ").split())


def _type_names() -> dict[str, str]:
    """Every name a question type may be called in a tag: its label in each interface language."""
    names: dict[str, str] = {}
    for type_, label in qt.LABELS.items():
        names[_key(type_)] = type_
        for lang in i18n.LANGUAGES:
            names[_key(i18n.gettext(label, lang))] = type_
    return names


def _split_tag(text: str) -> tuple[str, str | None, str]:
    """(question text without the tag, the type, what follows the type in the tag)."""
    m = TAG_RE.search(text)
    if not m:
        return text, None, ""
    inner = m.group(1) or m.group(2)
    name, extra = re.match(r"([^:,;]*)(?:[:,;](.*))?$", inner, re.S).groups()
    extra = extra or ""
    type_ = _type_names().get(_key(name))
    if type_ is None:
        return text, "?" + inner.strip(), ""
    return (text[:m.start()] + " " + text[m.end():]).strip(), type_, extra.strip()


def parse_number(text: str) -> float | None:
    """A number as people write it: 1969, -3.5, 7 000 000, 1,234,567, 3,5 (decimal comma)."""
    m = NUMBER_RE.search(text or "")
    if not m:
        return None
    raw = re.sub(r"[\s'\u00a0\u202f]", "", m.group(0)).rstrip(".,")
    if "," in raw and "." in raw:
        # The last one is the decimal separator.
        dec = "." if raw.rfind(".") > raw.rfind(",") else ","
        raw = raw.replace("," if dec == "." else ".", "").replace(",", ".")
    elif "," in raw:
        raw = raw.replace(",", "") if re.fullmatch(r"-?\d{1,3}(,\d{3})+", raw) else raw.replace(",", ".")
    elif raw.count(".") > 1:
        raw = raw.replace(".", "")  # 7.000.000
    try:
        return float(raw)
    except ValueError:
        return None


def _whole(n: float) -> int | float:
    return int(n) if n == int(n) else n


def parse_number_answer(text: str) -> dict | None:
    """"1969", "1969 ± 2", "8849 ± 50 m" -> {"answer", "tolerance", "unit"}."""
    m = re.match(r"\s*(-?\d[\d\s.,'\u00a0\u202f]*?)\s*(?:" + PLUS_MINUS + r"\s*(\d[\d.,]*))?\s*([^\d\s±.,'].*)?$",
                 text or "")
    if not m:
        return None
    answer = parse_number(m.group(1))
    if answer is None:
        return None
    tolerance = parse_number(m.group(2)) if m.group(2) else 0
    return {"answer": _whole(answer), "tolerance": _whole(abs(tolerance or 0)), "unit": (m.group(3) or "").strip()}


def parse_coordinates(text: str) -> dict | None:
    """"44.82, 20.46", "44°49′14″N 20°27′44″E", "-33.86 151.21 ± 100 km" -> {"lat", "lon", "radius_km"?}."""
    text = text or ""
    out: dict = {}
    r = RADIUS_RE.search(text)
    if r:
        out["radius_km"] = _whole(float(r.group(1).replace(",", ".")))
        text = text[:r.start()] + text[r.end():]
    parts = []
    for m in COORD_RE.finditer(text):
        deg, minutes, seconds, hemi = m.groups()
        value = abs(float(deg)) + float(minutes or 0) / 60 + float(seconds or 0) / 3600
        if deg.startswith("-") or (hemi and hemi.upper() in "SW"):
            value = -value
        parts.append((value, hemi.upper() if hemi else None))
    if len(parts) != 2:
        return None
    (a, ha), (b, hb) = parts
    if ha in ("E", "W") or hb in ("N", "S"):
        a, b = b, a
    if not (-90 <= a <= 90 and -180 <= b <= 180):
        return None
    out.update(lat=round(a, 5), lon=round(b, 5))
    return out


def parse_scale_end(text: str) -> tuple[int, str] | None:
    """"1", "1: Not at all", "10 = Completely", "0 – Never" -> (value, label)."""
    m = re.match(r"\s*(-?\d+)\s*(?:[:=–—-]\s*|\s)?(.*)$", text or "")
    if not m:
        return None
    return int(m.group(1)), m.group(2).strip()


def _finish_question(q: dict, kind: str, warnings: list[str]) -> dict:
    """Decide a question's type from its tag and answers, and read the type's settings."""
    tag, extra = q.pop("tag", None), q.pop("tag_extra", "")
    short = q["text"][:60]
    if len(q["options"]) > MAX_OPTIONS:
        warnings.append(_n("Only the first {n} answer of “{text}” was imported.",
                           "Only the first {n} answers of “{text}” were imported.", MAX_OPTIONS, text=short))
        del q["options"][MAX_OPTIONS:]
    options = q["options"]
    if tag and tag.startswith("?"):
        warnings.append(_("“[{tag}]” is not a question type, so it was kept in the question text: “{text}”.",
                          tag=tag[1:], text=short))
        tag = None
    if tag is None:
        if kind == "poll":
            tag = "poll_choice"
        else:
            tag = "multi_select" if sum(o["correct"] for o in options) > 1 else "single_choice"
    if kind == "poll":
        # In a poll, "multiple select" means people may pick several answers.
        if tag == "multi_select":
            tag, q["settings"] = "poll_choice", {"multiple": True}
        elif tag == "single_choice":
            tag = "poll_choice"
        elif tag == "true_false":
            tag = "yes_no"
    q["type"] = tag
    spec = qt.TYPES[tag]
    settings = q.setdefault("settings", {})

    def first_answer():
        if not options:
            warnings.append(_("“{text}” needs its answer as an indented item below it.", text=short))
            return None
        if len(options) > 1:
            warnings.append(_("Only the first indented item under “{text}” was used.", text=short))
        return options[0]["text"]

    if tag in ("number_guess", "map_pin"):
        raw = first_answer()
        if raw is not None:
            parsed = parse_number_answer(raw) if tag == "number_guess" else parse_coordinates(raw)
            if parsed is None:
                warnings.append(_("Could not read “{answer}” (question “{text}”). Fix it in the editor.",
                                  answer=raw[:60], text=short))
            else:
                settings.update(parsed)
    elif tag == "scale":
        ends = [parse_scale_end(o["text"]) for o in options[:2]]
        if len(options) == 2 and all(ends):
            (lo, lo_label), (hi, hi_label) = ends
            settings.update(min=lo, max=hi, min_label=lo_label, max_label=hi_label)
        elif options:
            warnings.append(_("A scale needs two indented items, for the lowest and highest value (question “{text}”).",
                              text=short))
    elif tag == "number":
        settings["unit"] = extra
        extra = ""
        if options:
            warnings.append(_("Answers under “{text}” were ignored: this type of question has none.", text=short))
    elif tag in ("word_cloud", "open_text"):
        if extra:
            n = parse_number(extra)
            if n is None or n < 1:
                warnings.append(_("“{value}” is not a number of answers per person (question “{text}”).",
                                  value=extra, text=short))
            else:
                settings["entries"] = int(n)
            extra = ""
    elif tag in ("true_false", "yes_no") and not options:
        labels = (N_TRUE, N_FALSE) if tag == "true_false" else (N_YES, N_NO)
        q["options"] = [{"text": _(label), "correct": False} for label in labels]
    if extra:
        warnings.append(_("Ignored “{extra}” in the type of question “{text}”.", extra=extra, text=short))
    if not spec.options and options and tag not in ("number_guess", "map_pin", "scale", "number"):
        warnings.append(_("Answers under “{text}” were ignored: this type of question has none.", text=short))
    return q


N_TRUE, N_FALSE, N_YES, N_NO = i18n.N_("True"), i18n.N_("False"), i18n.N_("Yes"), i18n.N_("No")


def parse_gdoc_html(html: str, kind: str = "quiz") -> ParseResult:
    soup = BeautifulSoup(html, "html.parser")
    bold = _bold_classes(soup)
    body = soup.body or soup
    warnings: list[str] = []

    quiz = {"title": "", "description": "", "kind": kind, "sections": []}
    if kind == "poll":
        quiz["default_time_limit"] = 0
    section: dict | None = None
    question: dict | None = None
    last_target: dict | None = None  # where a following Commons reference attaches
    embedded_images = 0

    def ensure_section() -> dict:
        nonlocal section
        if section is None:
            section = {"title": "", "description": "", "image": "", "questions": []}
            quiz["sections"].append(section)
        return section

    for block in _iter_blocks(body):
        embedded_images += len(block.find_all("img")) + (1 if block.name == "img" else 0)
        text = _text(block)
        classes = set(block.get("class") or [])

        if block.name == "p" and "title" in classes:
            if not quiz["title"]:
                quiz["title"] = text
            continue
        if block.name == "p" and "subtitle" in classes:
            quiz["description"] = (quiz["description"] + "\n" + text).strip()
            continue
        if block.name in ("h1", "h2"):
            if not text:
                continue
            section = {"title": text, "description": "", "image": "", "questions": []}
            quiz["sections"].append(section)
            question = None
            last_target = section
            continue
        if block.name == "li":
            if not text:
                continue
            if _list_level(block) == 0:
                text, tag, extra = _split_tag(text)
                question = {"text": text, "image": "", "options": [], "tag": tag, "tag_extra": extra}
                ensure_section()["questions"].append(question)
                last_target = question
            else:
                if question is None:
                    warnings.append(_("Answer “{text}” appears before any question; skipped.", text=text[:60]))
                    continue
                question["options"].append({"text": text, "correct": _is_bold(block, bold)})
            continue
        # Plain paragraphs (and h3+, tables, ...)
        if not text:
            continue
        ref = _commons_ref(block)
        if ref:
            if last_target is None:
                last_target = ensure_section()
            if last_target.get("image"):
                warnings.append(_("Ignored extra image {file} (only one image per section/question).", file=ref))
            else:
                last_target["image"] = ref
            continue
        if question is not None and not question["options"]:
            question["text"] = f"{question['text']}\n{text}"
        elif section is not None and not section["questions"]:
            section["description"] = (section["description"] + "\n" + text).strip()
        elif section is None and not quiz["title"]:
            quiz["title"] = text
        elif section is None:
            quiz["description"] = (quiz["description"] + "\n" + text).strip()
        else:
            warnings.append(_("Ignored text: “{text}”.", text=text[:80]))

    if embedded_images:
        warnings.append(_n(
            "{n} image embedded in the document was not imported. Use Wikimedia Commons images instead (put a File:… name or Commons link on its own line).",
            "{n} images embedded in the document were not imported. Use Wikimedia Commons images instead (put a File:… name or Commons link on its own line).",
            embedded_images,
        ))
    for i, sec in enumerate(quiz["sections"], 1):
        sec["questions"] = [_finish_question(q, kind, warnings) for q in sec["questions"]]
        if not sec["title"]:
            sec["title"] = _("Section {n}", n=i)
    if not quiz["title"]:
        quiz["title"] = _("Imported poll") if kind == "poll" else _("Imported quiz")
    return ParseResult(data=clean(quiz), warnings=warnings)

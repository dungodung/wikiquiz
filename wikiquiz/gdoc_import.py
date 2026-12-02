"""Import a quiz from a Google Doc (via its public HTML export).

Expected document format:

* a paragraph in the **Title** style -> quiz title (optional **Subtitle** -> description)
* **Heading 1** (or Heading 2) -> a new section
* a top-level numbered/bulleted list item -> a question
* the nested (level 2) list items under it -> its answers; the **bold** one is correct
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

from .commons import looks_like_file, normalize_filename
from .i18n import _, _n
from .quizdata import clean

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


def parse_gdoc_html(html: str) -> ParseResult:
    soup = BeautifulSoup(html, "html.parser")
    bold = _bold_classes(soup)
    body = soup.body or soup
    warnings: list[str] = []

    quiz = {"title": "", "description": "", "sections": []}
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
                question = {"text": text, "image": "", "options": []}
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
        if not sec["title"]:
            sec["title"] = _("Section {n}", n=i)
    if not quiz["title"]:
        quiz["title"] = _("Imported quiz")
    return ParseResult(data=clean(quiz), warnings=warnings)

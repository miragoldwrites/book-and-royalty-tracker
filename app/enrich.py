"""Fill in missing book details from free public sources, and tidy Amazon-style titles.

* Google Books (no key needed) and Open Library: blurb, subtitle, genre/subgenre, publication date.
  Matched by ISBN first, then by title + pen name. Only EMPTY fields are filled; nothing typed is overwritten.
* Title clean-up: "Title: Long Amazon subtitle (Series Book 2)" -> title, subtitle, book number.
"""
from __future__ import annotations

import difflib, html, re
import httpx

from . import db
from . import importers as imp

UA = {"User-Agent": "BookRoyaltyTracker/1.0 (personal catalog)"}


def _clean_html(s: str) -> str:
    s = re.sub(r"<\s*br\s*/?>|</p>|</div>", "\n", s or "", flags=re.I)
    s = re.sub(r"<[^>]+>", "", s)
    s = html.unescape(s)
    return re.sub(r"\n{3,}", "\n\n", s).strip()


def _similar(a, b):
    return difflib.SequenceMatcher(None, imp.norm_title(a), imp.norm_title(b)).ratio()


def _google(q: str) -> list[dict]:
    try:
        r = httpx.get("https://www.googleapis.com/books/v1/volumes", params={"q": q, "maxResults": 5, "printType": "books"},
                      headers=UA, timeout=15)
        return [i.get("volumeInfo") or {} for i in (r.json().get("items") or [])] if r.status_code == 200 else []
    except Exception:
        return []


def _openlibrary_isbn(isbn: str) -> dict:
    try:
        r = httpx.get(f"https://openlibrary.org/isbn/{isbn}.json", headers=UA, timeout=15, follow_redirects=True)
        if r.status_code != 200:
            return {}
        ed = r.json()
        desc = ed.get("description")
        if not desc and ed.get("works"):
            w = httpx.get(f"https://openlibrary.org{ed['works'][0]['key']}.json", headers=UA, timeout=15).json()
            desc = w.get("description")
        if isinstance(desc, dict):
            desc = desc.get("value")
        return {"title": ed.get("title"), "subtitle": ed.get("subtitle"), "description": desc,
                "publishedDate": ed.get("publish_date"), "categories": ed.get("subjects") or []}
    except Exception:
        return {}


def lookup(con, book: dict) -> dict | None:
    """Best public record for a book, or None. Requires a strong title match (and the pen name when searching by title)."""
    isbns = [imp.norm_id(r[0]) for r in con.execute(
        "SELECT DISTINCT l.isbn FROM listings l JOIN editions e ON e.id=l.edition_id WHERE e.book_id=? AND l.isbn IS NOT NULL", (book["id"],))]
    isbns += [imp.norm_id(r[0]) for r in con.execute(
        "SELECT i.isbn FROM isbns i JOIN editions e ON e.id=i.edition_id WHERE e.book_id=?", (book["id"],))]
    short = re.split(r"\s*[:(\[]\s*", book["title"])[0]
    for isbn in dict.fromkeys(i for i in isbns if len(i) in (10, 13)):
        for v in _google(f"isbn:{isbn}"):
            if v.get("description") and _similar(v.get("title", ""), short) > 0.6:
                return v
        v = _openlibrary_isbn(isbn)
        if v.get("description"):
            return v
    pen = book.get("pen") or ""
    q = f'intitle:"{short}"' + (f' inauthor:"{pen}"' if pen else "")
    best, score = None, 0
    for v in _google(q):
        s = _similar(v.get("title", ""), short)
        authors = " ".join(v.get("authors") or []).lower()
        if pen and pen.lower() not in authors:
            continue
        if s > score and v.get("description"):
            best, score = v, s
    return best if score >= 0.85 else None


def fill_book(con, book: dict, v: dict) -> list[str]:
    filled = []
    desc = _clean_html(v.get("description") or "")
    if desc and not (book.get("blurb") or "").strip():
        con.execute("UPDATE books SET blurb=? WHERE id=?", (desc, book["id"])); filled.append("blurb")
    sub = (v.get("subtitle") or "").strip()
    if sub and not (book.get("subtitle") or "").strip():
        con.execute("UPDATE books SET subtitle=? WHERE id=?", (sub, book["id"])); filled.append("subtitle")
    cats = [c for c in (v.get("categories") or []) if isinstance(c, str)]
    if cats:
        parts = [p.strip() for p in re.split(r"\s*/\s*", cats[0]) if p.strip() and p.strip().lower() not in ("fiction", "general")]
        if parts and not book.get("genre"):
            con.execute("UPDATE books SET genre=? WHERE id=?", (parts[0], book["id"])); filled.append("genre")
        if len(parts) > 1 and not book.get("subgenre"):
            con.execute("UPDATE books SET subgenre=? WHERE id=?", (parts[-1], book["id"])); filled.append("subgenre")
    pub = str(v.get("publishedDate") or "")
    if re.match(r"\d{4}-\d{2}-\d{2}$", pub):
        n = con.execute("UPDATE editions SET publish_date=? WHERE book_id=? AND (publish_date IS NULL OR publish_date='')",
                        (pub, book["id"])).rowcount
        if n:
            filled.append("release date")
    return filled


def fill_missing(con, ids=None, progress=None) -> dict:
    q = ("SELECT b.*, p.name pen FROM books b LEFT JOIN pen_names p ON p.id=b.pen_name_id "
         "WHERE (b.blurb IS NULL OR b.blurb='' OR b.genre IS NULL OR b.genre='')")
    books = [dict(r) for r in con.execute(q).fetchall()]
    if ids:
        books = [b for b in books if b["id"] in set(ids)]
    found, fields = 0, 0
    for i, b in enumerate(books):
        v = lookup(con, b)
        if v:
            f = fill_book(con, b, v)
            if f:
                found += 1; fields += len(f)
        if i % 5 == 0:
            con.commit()
            if progress:
                progress(f"Details: {i + 1}/{len(books)} checked, {found} filled…")
    return {"checked": len(books), "filled": found, "fields": fields,
            "_message": f"Details: filled {found} of {len(books)} books from Google Books / Open Library"}


# ---------------------------------------------------------------- title clean-up

SERIES_TAIL = re.compile(r"\s*[\(\[]\s*(?P<series>[^()\[\]]*?)\s*,?\s*(?:Book|Bk\.?|Volume|Vol\.?|#|Part)\s*(?P<num>\d+(?:\.\d+)?)\s*[\)\]]\s*$", re.I)


def split_title(title: str) -> dict:
    """'Bound, Branded, and Bought: A Dark Romance … (Billionaire Kinks Book 2)' ->
    {'title': 'Bound, Branded, and Bought', 'subtitle': 'A Dark Romance …', 'number': 2.0, 'series': 'Billionaire Kinks'}"""
    t, out = (title or "").strip(), {}
    m = SERIES_TAIL.search(t)
    if m:
        out["number"], out["series"] = float(m.group("num")), m.group("series").strip(" ,:-")
        t = t[:m.start()].strip()
    if ": " in t:
        head, tail = t.split(": ", 1)
        if len(head) >= 3:
            out["title"], out["subtitle"] = head.strip(), tail.strip()
            return out
    out["title"] = t
    return out


def split_titles(con, ids=None, dry_run=False) -> list[dict]:
    changes = []
    for b in con.execute("SELECT id, title, subtitle, series_id, series_position FROM books").fetchall():
        if ids and b["id"] not in ids:
            continue
        s = split_title(b["title"])
        ch = {"id": b["id"], "old": b["title"], "title": s["title"]}
        if s.get("subtitle") and not (b["subtitle"] or "").strip():
            ch["subtitle"] = s["subtitle"]
        if s.get("number") is not None and b["series_position"] is None:
            ch["number"] = s["number"]
        if ch["title"] == b["title"] and "subtitle" not in ch and "number" not in ch:
            continue
        changes.append(ch)
        if not dry_run:
            imp.save_alias(con, b["id"], None, b["title"], "title", "Amazon KDP")  # old full title still matches reports
            con.execute("UPDATE books SET title=?, subtitle=COALESCE(?, subtitle), series_position=COALESCE(series_position, ?) WHERE id=?",
                        (ch["title"], ch.get("subtitle"), ch.get("number"), b["id"]))
    return changes

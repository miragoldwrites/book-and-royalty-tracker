"""Book & Royalty Tracker — local API server."""
import json, csv, io, datetime, shutil, re
from pathlib import Path
from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles

from . import db
from .db import rows, row
from . import importers as imp
from . import bookreport as br

app = FastAPI(title="Book & Royalty Tracker")
STATIC = db.APP_DIR / "static"
COVERS = db.DATA_DIR / "covers"
RECEIPTS = db.DATA_DIR / "receipts"
PENDING = db.DATA_DIR / "pending"
for d in (COVERS, RECEIPTS, PENDING):
    d.mkdir(parents=True, exist_ok=True)

db.init()
db.backup()

BOOK_STATUSES = ["Idea", "Outlining", "Drafting", "Editing", "Production", "Published", "Paused", "Unpublished"]
STEP_STATUSES = ["Not started", "In progress", "Done", "Skipped"]
EDITION_STATUSES = ["Not started", "In progress", "Ready", "Pre-order", "Published", "Unpublished"]
BOOK_STATUSES.insert(BOOK_STATUSES.index("Published"), "Pre-order")
FORMAT_LABELS = {"eBook": "eBook", "Paperback": "Paperback", "Hardcover": "Hardcover", "Large Print": "Large Print",
                 "Virtual Voice": "Virtual Voice", "Audiobook": "Audiobook (ACX/Audible)", "Serial": "Serial"}

# On sale / Pre-order / Inactive / In progress, worked out from the book and its editions
AVAIL_SQL = """CASE
  WHEN b.status IN ('Unpublished','Paused') THEN 'inactive'
  WHEN EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.status='Published') THEN 'onsale'
  WHEN EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.status='Pre-order') OR b.status='Pre-order' THEN 'preorder'
  WHEN b.status='Published' AND NOT EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.status='Unpublished') THEN 'onsale'
  WHEN EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.status='Unpublished') THEN 'inactive'
  ELSE 'inprogress' END"""
TAG_KINDS = ["trope", "theme", "keyword", "heat"]
LANGS = ["EN", "DE", "ES", "FR", "IT", "PT", "NL", "JA", "Other"]


def body_fields(data, allowed):
    return {k: (v if v != "" else None) for k, v in data.items() if k in allowed}


def update(con, table, key, keyval, data, allowed):
    f = body_fields(data, allowed)
    if not f:
        return
    con.execute(f"UPDATE {table} SET {', '.join(k + '=?' for k in f)} WHERE {key}=?", (*f.values(), keyval))


def insert(con, table, data):
    con.execute(f"INSERT INTO {table}({', '.join(data)}) VALUES({', '.join('?' * len(data))})", tuple(data.values()))


def fx_table(con):
    """Currency -> USD rate: saved overrides first, else the latest rate seen in KDP payments."""
    fx = {}
    for c, f in con.execute("SELECT currency, fx_rate FROM payments WHERE fx_rate IS NOT NULL AND fx_estimated=0 "
                            "ORDER BY payment_date"):
        fx[c] = f
    fx.update(json.loads(db.get_setting(con, "fx_overrides", "{}")))
    fx["USD"] = 1.0
    return fx

# ================================================================ meta & settings

@app.get("/api/meta")
def meta():
    con = db.connect()
    out = {
        "vendors": db.VENDORS, "formats": list(db.FORMAT_CODES), "format_codes": db.FORMAT_CODES,
        "categories": json.loads(db.get_setting(con, "expense_categories", json.dumps(db.DEFAULT_EXPENSE_CATEGORIES))),
        "default_steps": db.DEFAULT_STEPS, "book_statuses": BOOK_STATUSES, "step_statuses": STEP_STATUSES,
        "edition_statuses": EDITION_STATUSES, "format_labels": FORMAT_LABELS, "tag_kinds": TAG_KINDS, "languages": LANGS,
        "pen_names": rows(con, "SELECT * FROM pen_names ORDER BY name"),
        "series": rows(con, "SELECT s.*, p.name pen FROM series s LEFT JOIN pen_names p ON p.id=s.pen_name_id ORDER BY s.title"),
        "genres": [r["genre"] for r in rows(con, "SELECT DISTINCT genre FROM books WHERE genre IS NOT NULL ORDER BY genre")],
        "subgenres": [r["subgenre"] for r in rows(con, "SELECT DISTINCT subgenre FROM books WHERE subgenre IS NOT NULL ORDER BY subgenre")],
        "tags": rows(con, "SELECT t.*, COUNT(bt.book_id) n FROM tags t LEFT JOIN book_tags bt ON bt.tag_id=t.id GROUP BY t.id ORDER BY t.name"),
        "unmatched": con.execute("SELECT COUNT(DISTINCT COALESCE(raw_identifier,'')||'|'||COALESCE(raw_title,'')) FROM royalty_active WHERE match_status='unmatched'").fetchone()[0],
    }
    con.close()
    return out


@app.get("/api/settings")
def get_settings():
    con = db.connect()
    out = {"vault_path": db.get_setting(con, "vault_path", ""),
           "fx_overrides": json.loads(db.get_setting(con, "fx_overrides", "{}")),
           "fx_effective": fx_table(con),
           "expense_categories": json.loads(db.get_setting(con, "expense_categories", json.dumps(db.DEFAULT_EXPENSE_CATEGORIES))),
           "db_path": str(db.DB_PATH)}
    con.close()
    return out


@app.put("/api/settings")
async def put_settings(req: Request):
    data = await req.json()
    con = db.connect()
    if "vault_path" in data:
        db.set_setting(con, "vault_path", data["vault_path"] or "")
    if "fx_overrides" in data:
        db.set_setting(con, "fx_overrides", json.dumps({k.upper(): float(v) for k, v in data["fx_overrides"].items() if v not in (None, "")}))
    if "expense_categories" in data:
        db.set_setting(con, "expense_categories", json.dumps([c for c in data["expense_categories"] if c.strip()]))
    con.commit(); con.close()
    return {"ok": True}


@app.post("/api/backup")
def backup_now():
    p = db.backup()
    if not p:
        raise HTTPException(500, "Backup failed — check the BookVault path in Settings.")
    return {"path": p}

# ================================================================ pen names & series

@app.get("/api/pen-names")
def pen_names():
    con = db.connect()
    out = rows(con, "SELECT p.*, (SELECT COUNT(*) FROM books b WHERE b.pen_name_id=p.id) books, "
                    "(SELECT COUNT(*) FROM series s WHERE s.pen_name_id=p.id) series_count FROM pen_names p ORDER BY name")
    con.close()
    return out


@app.post("/api/pen-names")
async def add_pen(req: Request):
    d = await req.json()
    con = db.connect()
    code = d.get("code") or "".join(w[0] for w in d["name"].split())[:4].upper()
    pid = f"PN-{re.sub(r'[^A-Z0-9]', '', code.upper())}"
    while con.execute("SELECT 1 FROM pen_names WHERE id=?", (pid,)).fetchone():
        pid += "X"
    insert(con, "pen_names", {"id": pid, "name": d["name"].strip(), "genres": d.get("genres"), "notes": d.get("notes")})
    con.commit(); con.close()
    return {"id": pid}


@app.put("/api/pen-names/{pid}")
async def edit_pen(pid: str, req: Request):
    con = db.connect(); update(con, "pen_names", "id", pid, await req.json(), {"name", "genres", "notes"})
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/pen-names/{pid}")
def del_pen(pid: str):
    con = db.connect()
    if con.execute("SELECT 1 FROM books WHERE pen_name_id=?", (pid,)).fetchone():
        raise HTTPException(400, "This pen name still has books. Move or delete them first.")
    con.execute("DELETE FROM pen_names WHERE id=?", (pid,)); con.commit(); con.close(); return {"ok": True}


@app.get("/api/series")
def series_list():
    con = db.connect()
    out = rows(con, "SELECT s.*, p.name pen, (SELECT COUNT(*) FROM books b WHERE b.series_id=s.id) books, "
                    "(SELECT COUNT(*) FROM books b WHERE b.series_id=s.id AND b.status='Published') published "
                    "FROM series s LEFT JOIN pen_names p ON p.id=s.pen_name_id ORDER BY p.name, s.title")
    con.close(); return out


@app.get("/api/series/{sid}")
def series_detail(sid: str):
    con = db.connect()
    s = row(con, "SELECT s.*, p.name pen FROM series s LEFT JOIN pen_names p ON p.id=s.pen_name_id WHERE s.id=?", (sid,))
    if not s:
        raise HTTPException(404)
    s["books"] = book_summaries(con, "WHERE b.series_id=?", (sid,), order="b.series_position, b.title")
    s["series_costs"] = con.execute("SELECT COALESCE(SUM(amount_usd),0) FROM expenses WHERE series_id=? AND level='series'", (sid,)).fetchone()[0]
    con.close(); return s


@app.post("/api/series")
async def add_series(req: Request):
    d = await req.json(); con = db.connect()
    sid = db.next_id(con, "series", "SER")
    insert(con, "series", {"id": sid, **body_fields(d, SERIES_FIELDS)})
    con.commit(); con.close(); return {"id": sid}


@app.put("/api/series/{sid}")
async def edit_series(sid: str, req: Request):
    d = await req.json(); con = db.connect()
    old = con.execute("SELECT pen_name_id FROM series WHERE id=?", (sid,)).fetchone()
    update(con, "series", "id", sid, d, SERIES_FIELDS)
    moved = 0
    if d.get("pen_name_id"):  # the series' books follow its pen name (unless a book was deliberately set to another one)
        moved = con.execute("UPDATE books SET pen_name_id=? WHERE series_id=? AND (pen_name_id IS NULL OR pen_name_id=?)",
                            (d["pen_name_id"], sid, old[0] if old else None)).rowcount
    con.commit(); con.close(); return {"ok": True, "books_updated": moved}


@app.delete("/api/series/{sid}")
def del_series(sid: str):
    con = db.connect()
    con.execute("UPDATE books SET series_id=NULL, series_position=NULL WHERE series_id=?", (sid,))
    con.execute("DELETE FROM series WHERE id=?", (sid,)); con.commit(); con.close(); return {"ok": True}

# ================================================================ books

def book_costs(con, book_id, series_id):
    own = con.execute("SELECT COALESCE(SUM(amount_usd),0) FROM expenses WHERE book_id=? AND level='book'", (book_id,)).fetchone()[0]
    share = 0
    if series_id:
        tot = con.execute("SELECT COALESCE(SUM(amount_usd),0) FROM expenses WHERE series_id=? AND level='series'", (series_id,)).fetchone()[0]
        n = con.execute("SELECT COUNT(*) FROM books WHERE series_id=?", (series_id,)).fetchone()[0] or 1
        share = tot / n
    return round(own, 2), round(share, 2)


def book_summaries(con, where="", args=(), order="b.title"):
    bs = rows(con, f"""SELECT b.*, p.name pen, s.title series_title,
        (SELECT GROUP_CONCAT(DISTINCT e.format) FROM editions e WHERE e.book_id=b.id) formats,
        (SELECT GROUP_CONCAT(DISTINCT e.language) FROM editions e WHERE e.book_id=b.id AND e.language!='EN') translations,
        (SELECT COALESCE(SUM(royalty_usd),0) FROM royalty_active r WHERE r.book_id=b.id) earned,
        (SELECT COUNT(*) FROM production_steps ps WHERE ps.book_id=b.id AND ps.status IN ('Done','Skipped')) steps_done,
        (SELECT COUNT(*) FROM production_steps ps WHERE ps.book_id=b.id) steps_total,
        (SELECT GROUP_CONCAT(e.format || '|' || COALESCE(e.status,'') || '|' || e.language, ';;') FROM editions e WHERE e.book_id=b.id) eds,
        (SELECT MAX(e.publish_date) FROM editions e WHERE e.book_id=b.id) released,
        {AVAIL_SQL} availability,
        (SELECT COALESCE(rating,'') || '|' || COALESCE(rating_count,0) || '|' || COALESCE(rank,'') || '|' || COALESCE(store,'') || '|' || marketplace || '|' || captured_at
                || '|' || COALESCE(sub_rank,'') || '|' || COALESCE(sub_category,'')
           FROM ratings r WHERE r.book_id=b.id ORDER BY captured_at DESC, marketplace='Amazon.com' DESC, rank IS NULL, rank LIMIT 1) rr
        FROM books b LEFT JOIN pen_names p ON p.id=b.pen_name_id LEFT JOIN series s ON s.id=b.series_id
        {where} ORDER BY {order}""", args)
    for b in bs:
        own, share = book_costs(con, b["id"], b["series_id"])
        b["cost"] = round(own + share, 2)
        b["profit"] = round(b["earned"] - b["cost"], 2)
        b["tags"] = rows(con, "SELECT t.name, t.kind FROM tags t JOIN book_tags bt ON bt.tag_id=t.id WHERE bt.book_id=?", (b["id"],))
        b["editions"] = [dict(zip(("format", "status", "language"), x.split("|"))) for x in (b.pop("eds") or "").split(";;") if x]
        rr = b.pop("rr")
        if rr:
            rt, cnt, rk, store, mk, when, srk, scat = (rr.split("|") + [""] * 8)[:8]
            prev = con.execute("SELECT rank FROM ratings WHERE book_id=? AND marketplace=? AND captured_at<? AND rank IS NOT NULL "
                               "ORDER BY captured_at DESC LIMIT 1", (b["id"], mk, when)).fetchone()
            b["ratings"] = {"rating": float(rt) if rt else None, "count": int(cnt or 0), "rank": int(rk) if rk else None,
                            "store": store, "marketplace": mk, "date": when, "prev_rank": prev[0] if prev else None,
                            "sub_rank": int(srk) if srk else None, "sub_category": scat}
        else:
            b["ratings"] = None
    return bs


@app.get("/api/books")
def list_books(q: str = "", pen: str = "", series: str = "", genre: str = "", subgenre: str = "", tag: str = "",
               status: str = "", standalone: str = "", fmt: str = "", lang: str = "", avail: str = "",
               fmt_state: str = "", sort: str = ""):
    con = db.connect()
    w, a = [], []
    if q:
        w.append("(b.title LIKE ? OR b.subtitle LIKE ? OR b.id LIKE ? OR EXISTS (SELECT 1 FROM listings l JOIN editions e ON e.id=l.edition_id "
                 "WHERE e.book_id=b.id AND (l.asin LIKE ? OR l.isbn LIKE ? OR l.store_id LIKE ?)))")
        a += [f"%{q}%"] * 6
    for col, val in (("b.pen_name_id", pen), ("b.series_id", series), ("b.genre", genre), ("b.subgenre", subgenre), ("b.status", status)):
        if val:
            w.append(f"{col}=?"); a.append(val)
    if standalone == "1":
        w.append("b.series_id IS NULL")
    elif standalone == "0":
        w.append("b.series_id IS NOT NULL")
    if tag:
        w.append("EXISTS (SELECT 1 FROM book_tags bt JOIN tags t ON t.id=bt.tag_id WHERE bt.book_id=b.id AND t.id=?)"); a.append(int(tag))
    if fmt:
        if fmt_state == "missing":   # books that don't have this format at all (e.g. no Virtual Voice yet)
            w.append("NOT EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.format=?)")
        elif fmt_state == "onsale":
            w.append("EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.format=? AND e.status='Published')")
        elif fmt_state == "preorder":
            w.append("EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.format=? AND e.status='Pre-order')")
        else:
            w.append("EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.format=?)")
        a.append(fmt)
    if avail:
        w.append(f"({AVAIL_SQL})=?"); a.append(avail)
    if lang:
        w.append("EXISTS (SELECT 1 FROM editions e WHERE e.book_id=b.id AND e.language=?)"); a.append(lang)
    order = {"title": "b.title COLLATE NOCASE", "added": "b.created_at DESC, b.id DESC",
             "released": "released IS NULL, released DESC, b.title"}.get(sort, "p.name, s.title, b.series_position, b.title")
    out = book_summaries(con, ("WHERE " + " AND ".join(w)) if w else "", a, order=order)
    if sort in ("earned", "profit"):
        out.sort(key=lambda b: -b[sort])
    elif sort == "rating":
        out.sort(key=lambda b: (-(b["ratings"] or {}).get("rating") if (b["ratings"] or {}).get("rating") else 1, -((b["ratings"] or {}).get("count") or 0)))
    elif sort == "ratings_count":
        out.sort(key=lambda b: -((b["ratings"] or {}).get("count") or 0))
    elif sort == "rank":
        out.sort(key=lambda b: (b["ratings"] or {}).get("rank") or 10**12)
    elif sort == "sub_rank":
        out.sort(key=lambda b: (b["ratings"] or {}).get("sub_rank") or 10**12)
    con.close(); return out


BOOK_FIELDS = {"pen_name_id", "series_id", "series_position", "title", "subtitle", "genre", "subgenre",
               "word_count", "status", "blurb", "notes", "cover_url", "tagline",
               "short_description", "amazon_keywords", "amazon_categories", "d2d_categories", "d2d_bisac",
               "google_categories", "google_bisac"}
SERIES_FIELDS = {"pen_name_id", "title", "planned_count", "status", "notes", "tagline", "blurb", "content_warning", "content_warning_short"}


def create_book(con, d, formats=("eBook",)):
    bid = db.next_id(con, "books", "BK")
    insert(con, "books", {"id": bid, **body_fields(d, BOOK_FIELDS)})
    for i, st in enumerate(db.DEFAULT_STEPS):
        insert(con, "production_steps", {"book_id": bid, "step": st, "sort": i})
    for f in formats:
        add_edition(con, bid, f, "EN")
    return bid


def add_edition(con, bid, fmt, lang="EN"):
    code = db.FORMAT_CODES.get(fmt, re.sub(r"[^A-Z]", "", fmt.upper())[:2] or "XX")
    eid = f"{bid}-{code}" + (f"-{lang.upper()}" if lang and lang.upper() != "EN" else "")
    base, k = eid, 2
    while con.execute("SELECT 1 FROM editions WHERE id=?", (eid,)).fetchone():
        eid = f"{base}{k}"; k += 1
    insert(con, "editions", {"id": eid, "book_id": bid, "format": fmt, "language": (lang or "EN").upper()})
    return eid


@app.post("/api/books")
async def add_book(req: Request):
    d = await req.json(); con = db.connect()
    bid = create_book(con, d, d.get("formats") or ["eBook"])
    con.commit(); con.close(); return {"id": bid}


@app.get("/api/books/{bid}")
def get_book(bid: str):
    con = db.connect()
    b = row(con, "SELECT b.*, p.name pen, s.title series_title FROM books b LEFT JOIN pen_names p ON p.id=b.pen_name_id "
                 "LEFT JOIN series s ON s.id=b.series_id WHERE b.id=?", (bid,))
    if not b:
        raise HTTPException(404, "Book not found")
    b["tags"] = rows(con, "SELECT t.id, t.name, t.kind FROM tags t JOIN book_tags bt ON bt.tag_id=t.id WHERE bt.book_id=? ORDER BY t.kind, t.name", (bid,))
    b["editions"] = rows(con, "SELECT * FROM editions WHERE book_id=? ORDER BY language, format", (bid,))
    for e in b["editions"]:
        e["listings"] = rows(con, "SELECT * FROM listings WHERE edition_id=? ORDER BY vendor, marketplace", (e["id"],))
        e["isbns"] = [r["isbn"] for r in rows(con, "SELECT isbn FROM isbns WHERE edition_id=?", (e["id"],))]
    b["steps"] = rows(con, "SELECT * FROM production_steps WHERE book_id=? ORDER BY sort, id", (bid,))
    b["aliases"] = rows(con, "SELECT * FROM aliases WHERE book_id=? ORDER BY alias_type, alias", (bid,))
    b["expenses"] = rows(con, "SELECT * FROM expenses WHERE book_id=? AND level='book' ORDER BY date DESC", (bid,))
    own, share = book_costs(con, bid, b["series_id"])
    b["cost_own"], b["cost_series_share"] = own, share
    b["earnings"] = rows(con, "SELECT vendor, COALESCE(format,'') format, SUBSTR(period,1,7) month, SUM(units) units, SUM(kenp) kenp, "
                              "ROUND(SUM(royalty_usd),2) usd FROM royalty_active WHERE book_id=? GROUP BY vendor, format, month ORDER BY month DESC", (bid,))
    b["earned"] = round(sum(e["usd"] or 0 for e in b["earnings"]), 2)
    b["rating_history"] = rows(con, "SELECT captured_at, marketplace, store, rank, rating, rating_count, sub_rank, sub_category, subcategories FROM ratings WHERE book_id=? "
                                    "ORDER BY captured_at DESC, marketplace LIMIT 300", (bid,))
    b["profit"] = round(b["earned"] - own - share, 2)
    con.close(); return b


@app.put("/api/books/{bid}")
async def edit_book(bid: str, req: Request):
    con = db.connect(); update(con, "books", "id", bid, await req.json(), BOOK_FIELDS)
    db.inherit_pen_names(con)
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/books/{bid}")
def del_book(bid: str):
    con = db.connect()
    con.execute("UPDATE royalty_lines SET book_id=NULL, edition_id=NULL, match_status='unmatched', match_method=NULL WHERE book_id=?", (bid,))
    con.execute("DELETE FROM books WHERE id=?", (bid,)); con.commit(); con.close(); return {"ok": True}


@app.post("/api/books/bulk")
async def bulk_edit(req: Request):
    """Edit many books at once. Only fields that are sent change; everything else stays as it is."""
    d = await req.json(); con = db.connect()
    ids = [i for i in d.get("ids") or [] if con.execute("SELECT 1 FROM books WHERE id=?", (i,)).fetchone()]
    if not ids:
        con.close(); raise HTTPException(400, "No books selected.")
    st = d.get("set") or {}
    ser_id = st.get("series_id")
    if st.get("new_series_title"):
        ser_id = db.next_id(con, "series", "SER")
        insert(con, "series", {"id": ser_id, "title": st["new_series_title"].strip(), "status": "Active",
                               "pen_name_id": st.get("pen_name_id") or con.execute("SELECT pen_name_id FROM books WHERE id=?", (ids[0],)).fetchone()[0]})
    fields = {k: st[k] for k in ("pen_name_id", "genre", "subgenre", "status") if st.get(k)}
    if st.get("standalone"):
        fields.update(series_id=None, series_position=None)
    elif ser_id:
        fields["series_id"] = ser_id
    for i, bid in enumerate(ids):
        f = dict(fields)
        if (ser_id or st.get("number_only")) and d.get("number_from") not in (None, ""):
            f["series_position"] = float(d["number_from"]) + i
        if f:
            con.execute(f"UPDATE books SET {', '.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), bid))
        for kind, names in (d.get("tags_add") or {}).items():
            for name in {n.strip() for n in names if n and n.strip()}:
                con.execute("INSERT OR IGNORE INTO tags(name, kind) VALUES(?,?)", (name, kind))
                tid = con.execute("SELECT id FROM tags WHERE name=? AND kind=?", (name, kind)).fetchone()[0]
                con.execute("INSERT OR IGNORE INTO book_tags VALUES(?,?)", (bid, tid))
        for kind, names in (d.get("tags_remove") or {}).items():
            for name in names:
                con.execute("DELETE FROM book_tags WHERE book_id=? AND tag_id IN (SELECT id FROM tags WHERE name=? AND kind=?)", (bid, name.strip(), kind))
        if d.get("edition_status") and d.get("edition_format"):
            con.execute("UPDATE editions SET status=? WHERE book_id=? AND format=?", (d["edition_status"], bid, d["edition_format"]))
    con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM book_tags)")
    db.inherit_pen_names(con)
    con.commit(); con.close()
    return {"updated": len(ids), "series_id": ser_id}


@app.put("/api/books/{bid}/tags")
async def set_tags(bid: str, req: Request):
    d = await req.json(); con = db.connect()
    kinds = [k for k in TAG_KINDS if k in d]
    for k in kinds:
        con.execute("DELETE FROM book_tags WHERE book_id=? AND tag_id IN (SELECT id FROM tags WHERE kind=?)", (bid, k))
        for name in {n.strip() for n in d[k] if n and n.strip()}:
            con.execute("INSERT OR IGNORE INTO tags(name, kind) VALUES(?,?)", (name, k))
            tid = con.execute("SELECT id FROM tags WHERE name=? AND kind=?", (name, k)).fetchone()[0]
            con.execute("INSERT OR IGNORE INTO book_tags VALUES(?,?)", (bid, tid))
    con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM book_tags)")
    con.commit(); con.close(); return {"ok": True}


@app.post("/api/books/{bid}/cover")
async def upload_cover(bid: str, file: UploadFile = File(...)):
    ext = Path(file.filename).suffix.lower() or ".jpg"
    dest = COVERS / f"{bid}_cover{ext}"
    for old in COVERS.glob(f"{bid}_cover.*"):
        old.unlink()
    dest.write_bytes(await file.read())
    con = db.connect(); con.execute("UPDATE books SET cover_path=? WHERE id=?", (dest.name, bid)); con.commit(); con.close()
    return {"cover_path": dest.name}


@app.get("/covers/{name}")
def cover(name: str):
    p = (COVERS / Path(name).name)
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)

# ================================================================ editions, listings, aliases, steps

@app.post("/api/books/{bid}/editions")
async def new_edition(bid: str, req: Request):
    d = await req.json(); con = db.connect()
    eid = add_edition(con, bid, d.get("format", "eBook"), d.get("language", "EN"))
    con.commit(); con.close(); return {"id": eid}


@app.get("/api/editions")
def all_editions():
    con = db.connect()
    out = rows(con, "SELECT e.id, e.format, e.language, b.title FROM editions e JOIN books b ON b.id=e.book_id ORDER BY b.title, e.format")
    con.close(); return out


@app.put("/api/editions/{eid}")
async def edit_edition(eid: str, req: Request):
    con = db.connect(); update(con, "editions", "id", eid, await req.json(), {"title_override", "publish_date", "price", "currency", "status"})
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/editions/{eid}")
def del_edition(eid: str):
    con = db.connect()
    con.execute("UPDATE royalty_lines SET edition_id=NULL WHERE edition_id=?", (eid,))
    con.execute("DELETE FROM editions WHERE id=?", (eid,)); con.commit(); con.close(); return {"ok": True}


LISTING_FIELDS = {"vendor", "asin", "isbn", "store_id", "url", "marketplace", "live_date", "status", "notes"}


def check_identifier_clash(con, d, listing_id=None):
    for col in ("asin", "isbn", "store_id"):
        v = d.get(col)
        if v:
            r = con.execute(f"SELECT edition_id FROM listings WHERE UPPER({col})=UPPER(?) AND id IS NOT ?", (v, listing_id)).fetchone()
            if r and col != "store_id":
                return f"{col.upper()} {v} is already on {r[0]}"
    return None


@app.post("/api/editions/{eid}/listings")
async def add_listing(eid: str, req: Request):
    d = await req.json(); con = db.connect()
    warn = check_identifier_clash(con, d)
    f = body_fields(d, LISTING_FIELDS)
    f.setdefault("vendor", "Amazon KDP")
    insert(con, "listings", {"edition_id": eid, **f})
    if d.get("isbn"):
        isbn = re.sub(r"[^0-9X]", "", d["isbn"].upper())
        if con.execute("SELECT 1 FROM isbns WHERE REPLACE(isbn,'-','')=?", (isbn,)).fetchone():
            con.execute("UPDATE isbns SET edition_id=? WHERE REPLACE(isbn,'-','')=?", (eid, isbn))
    newly = imp.rematch_unmatched(con)
    con.commit(); con.close(); return {"ok": True, "warning": warn, "rematched": newly}


@app.put("/api/listings/{lid}")
async def edit_listing(lid: int, req: Request):
    d = await req.json(); con = db.connect()
    warn = check_identifier_clash(con, d, lid)
    update(con, "listings", "id", lid, d, LISTING_FIELDS)
    newly = imp.rematch_unmatched(con)
    con.commit(); con.close(); return {"ok": True, "warning": warn, "rematched": newly}


@app.delete("/api/listings/{lid}")
def del_listing(lid: int):
    con = db.connect(); con.execute("DELETE FROM listings WHERE id=?", (lid,)); con.commit(); con.close(); return {"ok": True}


@app.post("/api/parse-link")
async def parse_link(req: Request):
    return imp.parse_link((await req.json()).get("url", ""))


@app.post("/api/books/{bid}/aliases")
async def add_alias(bid: str, req: Request):
    d = await req.json(); con = db.connect()
    imp.save_alias(con, bid, d.get("edition_id"), d["alias"], d.get("alias_type", "title"), d.get("vendor"))
    newly = imp.rematch_unmatched(con)
    con.commit(); con.close(); return {"ok": True, "rematched": newly}


@app.delete("/api/aliases/{aid}")
def del_alias(aid: int):
    con = db.connect(); con.execute("DELETE FROM aliases WHERE id=?", (aid,)); con.commit(); con.close(); return {"ok": True}


@app.post("/api/books/{bid}/steps")
async def add_step(bid: str, req: Request):
    d = await req.json(); con = db.connect()
    mx = con.execute("SELECT COALESCE(MAX(sort),0)+1 FROM production_steps WHERE book_id=?", (bid,)).fetchone()[0]
    insert(con, "production_steps", {"book_id": bid, "step": d["step"], "sort": mx})
    con.commit(); con.close(); return {"ok": True}


@app.put("/api/steps/{sid}")
async def edit_step(sid: int, req: Request):
    d = await req.json(); con = db.connect()
    if d.get("status") == "Done" and not d.get("done_date"):
        cur = con.execute("SELECT done_date FROM production_steps WHERE id=?", (sid,)).fetchone()
        if cur and not cur[0]:
            d["done_date"] = datetime.date.today().isoformat()
    update(con, "production_steps", "id", sid, d, {"step", "status", "done_date", "done_by", "file_ref", "notes"})
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/steps/{sid}")
def del_step(sid: int):
    con = db.connect(); con.execute("DELETE FROM production_steps WHERE id=?", (sid,)); con.commit(); con.close(); return {"ok": True}

# ================================================================ ISBN register

@app.get("/api/isbns")
def isbns():
    con = db.connect()
    out = rows(con, "SELECT i.*, e.book_id, e.format, b.title FROM isbns i LEFT JOIN editions e ON e.id=i.edition_id "
                    "LEFT JOIN books b ON b.id=e.book_id ORDER BY i.block_name, i.isbn")
    con.close(); return out


@app.post("/api/isbns")
async def add_isbns(req: Request):
    d = await req.json(); con = db.connect(); n = 0
    for raw in re.split(r"[\s,;]+", d.get("isbns", "")):
        isbn = re.sub(r"[^0-9X-]", "", raw.upper())
        if len(isbn.replace("-", "")) in (10, 13):
            cur = con.execute("INSERT OR IGNORE INTO isbns(isbn, block_name, purchased_date) VALUES(?,?,?)",
                              (isbn, d.get("block_name"), d.get("purchased_date")))
            n += cur.rowcount
    con.commit(); con.close(); return {"added": n}


@app.put("/api/isbns/{isbn}")
async def assign_isbn(isbn: str, req: Request):
    d = await req.json(); con = db.connect()
    eid = d.get("edition_id") or None
    if eid:
        r = con.execute("SELECT isbn FROM isbns WHERE edition_id=? AND isbn!=?", (eid, isbn)).fetchone()
        if r:
            con.close(); raise HTTPException(400, f"{eid} already has ISBN {r[0]}")
    con.execute("UPDATE isbns SET edition_id=?, notes=COALESCE(?, notes) WHERE isbn=?", (eid, d.get("notes"), isbn))
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/isbns/{isbn}")
def del_isbn(isbn: str):
    con = db.connect(); con.execute("DELETE FROM isbns WHERE isbn=?", (isbn,)); con.commit(); con.close(); return {"ok": True}

# ================================================================ expenses & subscriptions

EXP_FIELDS = {"date", "amount", "currency", "vendor", "description", "category", "level", "book_id", "series_id", "pen_name_id"}


def usd_amount(con, amount, currency):
    if amount is None:
        return None
    rate = fx_table(con).get((currency or "USD").upper())
    return round(float(amount) * rate, 2) if rate else None


@app.get("/api/expenses")
def expenses(year: str = "", category: str = "", level: str = ""):
    con = db.connect(); w, a = [], []
    if year:
        w.append("substr(x.date,1,4)=?"); a.append(year)
    if category:
        w.append("x.category=?"); a.append(category)
    if level:
        w.append("x.level=?"); a.append(level)
    out = rows(con, "SELECT x.*, b.title book_title, s.title series_title FROM expenses x LEFT JOIN books b ON b.id=x.book_id "
                    "LEFT JOIN series s ON s.id=x.series_id " + (("WHERE " + " AND ".join(w)) if w else "") + " ORDER BY x.date DESC, x.id DESC", a)
    con.close(); return out


@app.post("/api/expenses")
async def add_expense(req: Request):
    d = await req.json(); con = db.connect()
    f = body_fields(d, EXP_FIELDS)
    f["amount_usd"] = usd_amount(con, f.get("amount"), f.get("currency"))
    cur = con.execute(f"INSERT INTO expenses({', '.join(f)}) VALUES({', '.join('?' * len(f))})", tuple(f.values()))
    con.commit(); con.close(); return {"id": cur.lastrowid}


@app.put("/api/expenses/{xid}")
async def edit_expense(xid: int, req: Request):
    d = await req.json(); con = db.connect()
    update(con, "expenses", "id", xid, d, EXP_FIELDS)
    x = row(con, "SELECT amount, currency FROM expenses WHERE id=?", (xid,))
    con.execute("UPDATE expenses SET amount_usd=? WHERE id=?", (usd_amount(con, x["amount"], x["currency"]), xid))
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/expenses/{xid}")
def del_expense(xid: int):
    con = db.connect(); con.execute("DELETE FROM expenses WHERE id=?", (xid,)); con.commit(); con.close(); return {"ok": True}


@app.post("/api/expenses/{xid}/receipt")
async def receipt(xid: int, file: UploadFile = File(...)):
    x_date = datetime.date.today().isoformat()
    name = f"{xid}_{Path(file.filename).name}"
    (RECEIPTS / name).write_bytes(await file.read())
    con = db.connect(); con.execute("UPDATE expenses SET receipt_path=? WHERE id=?", (name, xid)); con.commit(); con.close()
    return {"receipt_path": name}


@app.get("/receipts/{name}")
def get_receipt(name: str):
    p = RECEIPTS / Path(name).name
    if not p.exists():
        raise HTTPException(404)
    return FileResponse(p)


SUB_FIELDS = {"name", "vendor", "amount", "currency", "cycle", "start_date", "next_renewal", "category", "pen_name_id", "active", "notes"}


@app.get("/api/subscriptions")
def subs():
    con = db.connect()
    out = rows(con, "SELECT s.*, (SELECT COUNT(*) FROM expenses x WHERE x.subscription_id=s.id) charges, "
                    "(SELECT COALESCE(SUM(amount_usd),0) FROM expenses x WHERE x.subscription_id=s.id AND substr(x.date,1,4)=?) this_year "
                    "FROM subscriptions s ORDER BY active DESC, name", (str(datetime.date.today().year),))
    con.close(); return out


@app.post("/api/subscriptions")
async def add_sub(req: Request):
    d = await req.json(); con = db.connect()
    f = body_fields(d, SUB_FIELDS)
    f.setdefault("category", "Software & subscriptions")
    if not f.get("next_renewal"):
        f["next_renewal"] = f.get("start_date") or datetime.date.today().isoformat()
    cur = con.execute(f"INSERT INTO subscriptions({', '.join(f)}) VALUES({', '.join('?' * len(f))})", tuple(f.values()))
    con.commit(); con.close(); return {"id": cur.lastrowid}


@app.put("/api/subscriptions/{sid}")
async def edit_sub(sid: int, req: Request):
    con = db.connect(); update(con, "subscriptions", "id", sid, await req.json(), SUB_FIELDS)
    con.commit(); con.close(); return {"ok": True}


@app.delete("/api/subscriptions/{sid}")
def del_sub(sid: int):
    con = db.connect(); con.execute("DELETE FROM subscriptions WHERE id=?", (sid,)); con.commit(); con.close(); return {"ok": True}


def add_months(d: datetime.date, n: int) -> datetime.date:
    m = d.month - 1 + n
    y, m = d.year + m // 12, m % 12 + 1
    import calendar
    return datetime.date(y, m, min(d.day, calendar.monthrange(y, m)[1]))


def post_subscription_charges(con):
    """Log every renewal date that has passed as an expense, then roll next_renewal forward."""
    today = datetime.date.today(); n = 0
    for s in rows(con, "SELECT * FROM subscriptions WHERE active=1 AND next_renewal IS NOT NULL"):
        nxt = datetime.date.fromisoformat(s["next_renewal"][:10])
        step = 12 if s["cycle"] == "yearly" else 3 if s["cycle"] == "quarterly" else 1
        guard = 0
        while nxt <= today and guard < 240:
            cur = con.execute("INSERT OR IGNORE INTO expenses(date, amount, currency, amount_usd, vendor, description, category, level, pen_name_id, subscription_id) "
                              "VALUES(?,?,?,?,?,?,?,?,?,?)",
                              (nxt.isoformat(), s["amount"], s["currency"], usd_amount(con, s["amount"], s["currency"]),
                               s["vendor"] or s["name"], f"{s['name']} ({s['cycle']})", s["category"], "business",
                               s["pen_name_id"], s["id"]))
            n += cur.rowcount
            nxt = add_months(nxt, step); guard += 1
        con.execute("UPDATE subscriptions SET next_renewal=? WHERE id=?", (nxt.isoformat(), s["id"]))
    return n


@app.post("/api/subscriptions/post-charges")
def post_charges():
    con = db.connect(); n = post_subscription_charges(con); con.commit(); con.close(); return {"posted": n}


try:
    _c = db.connect(); post_subscription_charges(_c); _c.commit(); _c.close()
except Exception:
    pass

# ================================================================ imports

VENDOR_FROM_NAME = [("kdp", "Amazon KDP"), ("amazon", "Amazon KDP"), ("d2d", "Draft2Digital"), ("draft2digital", "Draft2Digital"),
                    ("google", "Google Play Books"), ("novelsnack", "NovelSnack"), ("eglobal", "Eglobal"), ("dreame", "Dreame")]


@app.post("/api/import/upload")
async def import_upload(file: UploadFile = File(...)):
    data = await file.read()
    h = imp.sha256(data)
    con = db.connect()
    prev = row(con, "SELECT * FROM imports WHERE sha256=?", (h,))
    if prev:
        con.close()
        return {"status": "duplicate", "message": f"This exact file was already imported on {prev['imported_at'][:10]} ({prev['filename']}).", "import": prev}
    try:
        sheets = imp.read_table(data, file.filename)
    except Exception as e:
        con.close(); raise HTTPException(400, f"Couldn't read that file: {e}")
    if not sheets:
        con.close(); raise HTTPException(400, "The file looks empty.")
    if imp.is_kdp_payments(sheets):
        cur = con.execute("INSERT INTO imports(filename, sha256, kind, vendor, rows) VALUES(?,?,?,?,0)",
                          (file.filename, h, "kdp_payments", "Amazon KDP"))
        iid = cur.lastrowid
        n = imp.import_kdp_payments(con, iid, sheets)
        con.execute("UPDATE imports SET rows=? WHERE id=?", (n, iid))
        con.commit()
        summary = row(con, "SELECT COUNT(*) payments, MIN(period_start) first_period, MAX(period_end) last_period, "
                           "ROUND(SUM(usd),2) usd, SUM(fx_estimated) estimated FROM payments WHERE import_id=?", (iid,))
        con.close()
        return {"status": "imported", "kind": "kdp_payments", "import_id": iid, "summary": summary}
    # per-title report: hand back headers so the user can confirm the column mapping
    (PENDING / f"{h}.bin").write_bytes(data)
    (PENDING / f"{h}.name").write_text(file.filename)
    vendor = next((v for k, v in VENDOR_FROM_NAME if k in file.filename.lower()), "")
    out_sheets = []
    for sh in sheets:
        hi = imp.find_header(sh["rows"])
        headers = [imp.s(c) for c in sh["rows"][hi]]
        out_sheets.append({"name": sh["name"], "headers": headers,
                           "preview": [[imp.s(c) for c in r] for r in sh["rows"][hi + 1:hi + 6]],
                           "rows": len(sh["rows"]) - hi - 1, "guess": imp.guess_mapping(headers)})
    saved = {}
    if vendor:
        r = con.execute("SELECT mapping FROM import_mappings WHERE vendor=?", (vendor,)).fetchone()
        saved = json.loads(r[0]) if r else {}
    con.close()
    return {"status": "needs_mapping", "token": h, "filename": file.filename, "vendor": vendor,
            "sheets": out_sheets, "saved_mapping": saved, "fields": imp.MAP_FIELDS}


@app.post("/api/import/titles")
async def import_titles(req: Request):
    d = await req.json()
    h = re.sub(r"[^a-f0-9]", "", d["token"])
    p = PENDING / f"{h}.bin"
    if not p.exists():
        raise HTTPException(400, "Upload expired — please upload the file again.")
    data, filename = p.read_bytes(), (PENDING / f"{h}.name").read_text()
    sheets = imp.read_table(data, filename)
    sheet_names = d.get("sheets") or [sheets[0]["name"]]
    mapping = {k: v for k, v in d["mapping"].items() if v}
    if "royalty" not in mapping or not ({"title", "identifier"} & set(mapping)):
        raise HTTPException(400, "Map at least a royalty column and a title or ID column.")
    vendor = d.get("vendor") or "Other"
    con = db.connect()
    con.execute("INSERT INTO import_mappings(vendor, mapping) VALUES(?,?) ON CONFLICT(vendor) DO UPDATE SET mapping=excluded.mapping",
                (vendor, json.dumps(mapping)))
    cur = con.execute("INSERT INTO imports(filename, sha256, kind, vendor, rows) VALUES(?,?,?,?,0)", (filename, h, "titles", vendor))
    iid = cur.lastrowid
    fx = fx_table(con)
    total = matched = 0
    for sh in sheets:
        if sh["name"] in sheet_names:
            per_sheet = dict(mapping)
            if d.get("format_from_sheet"):
                per_sheet.pop("format", None)
            n, m = imp.import_titles(con, iid, vendor, sh["rows"], per_sheet, fx)
            if d.get("format_from_sheet"):
                con.execute("UPDATE royalty_lines SET format=? WHERE import_id=? AND format IS NULL", (imp.guess_format(sh["name"], None), iid))
            total += n; matched += m
    con.execute("UPDATE imports SET rows=? WHERE id=?", (total, iid))
    missing_fx = [r[0] for r in con.execute("SELECT DISTINCT currency FROM royalty_lines WHERE import_id=? AND royalty_usd IS NULL AND royalty IS NOT NULL", (iid,))]
    set_aside = imp.recompute_superseded(con, iid)
    if set_aside:
        matched = con.execute("SELECT COUNT(*) FROM royalty_lines WHERE import_id=? AND superseded=0 AND match_status='matched'", (iid,)).fetchone()[0]
        total = con.execute("SELECT COUNT(*) FROM royalty_lines WHERE import_id=? AND superseded=0", (iid,)).fetchone()[0]
    con.commit(); con.close()
    p.unlink(missing_ok=True); (PENDING / f"{h}.name").unlink(missing_ok=True)
    return {"status": "imported", "import_id": iid, "rows": total, "matched": matched, "unmatched": total - matched,
            "missing_fx": missing_fx, "set_aside": set_aside}


MONTH_RE = re.compile(r"^\s*(\d{4})[-/.](\d{1,2})\b")
AMOUNT_RE = re.compile(r"(-?)\$?\s*(-?[\d,]*\d(?:\.\d{1,2})?)\s*$")
SKIP_LINES = ("monthly royalty split", "income catalogue", "income details", "monthly income", "total income",
              "book", "date", "total", "action", "details", "less", "more")


def parse_paste(text, mode):
    """Turn text copied from a vendor web page into rows.
    totals: lines like '2026-10  $52.46'   titles: lines like 'Book Title  $48.88'."""
    out, seen = [], set()
    for raw in text.splitlines():
        line = re.sub(r"\s*(Details|Less|More)\s*[\^⌃∧v]?\s*$", "", raw.replace(" ", " ").strip(), flags=re.I).strip()
        if not line or "$" not in line and not re.search(r"\d+\.\d{2}\s*$", line):
            continue
        m = AMOUNT_RE.search(line)
        if not m:
            continue
        amount = imp.num(m.group(1) + m.group(2))
        label = line[:m.start()].strip(" \t:|-")
        if amount is None:
            continue
        if mode == "totals":
            mm = MONTH_RE.match(label or line)
            if mm:
                out.append({"period": f"{mm.group(1)}-{int(mm.group(2)):02d}", "amount": amount})
        else:
            if not label or label.lower().startswith(SKIP_LINES) or MONTH_RE.match(label):
                continue
            key = (label.lower(), amount)
            if key in seen:  # the details page repeats each book in its sub-table
                continue
            seen.add(key)
            out.append({"title": label, "amount": amount})
    return out


@app.post("/api/import/paste/preview")
async def paste_preview(req: Request):
    d = await req.json()
    return {"rows": parse_paste(d.get("text", ""), d.get("mode", "titles"))}


@app.post("/api/import/paste")
async def paste_import(req: Request):
    """Import income copied from a vendor's web page (for vendors with no download, e.g. NovelSnack)."""
    d = await req.json()
    vendor, mode, currency = d.get("vendor") or "Other", d.get("mode", "titles"), (d.get("currency") or "USD").upper()
    data = d.get("rows") or parse_paste(d.get("text", ""), mode)
    if not data:
        raise HTTPException(400, "No amounts found in the pasted text.")
    h = imp.sha256(json.dumps([vendor, mode, d.get("period"), data], sort_keys=True).encode())
    con = db.connect()
    if con.execute("SELECT 1 FROM imports WHERE sha256=?", (h,)).fetchone():
        con.close(); return {"status": "duplicate", "message": "That exact paste was already imported."}
    rate = fx_table(con).get(currency)
    cur = con.execute("INSERT INTO imports(filename, sha256, kind, vendor, rows) VALUES(?,?,?,?,?)",
                      (f"Pasted {mode} — {vendor}" + (f" {d.get('period')}" if d.get("period") else ""), h,
                       "paste_" + mode, vendor, len(data)))
    iid = cur.lastrowid
    matched = 0
    if mode == "totals":
        for r in data:
            y, m = r["period"].split("-")
            con.execute("DELETE FROM payments WHERE vendor=? AND period_start=?", (vendor, f"{r['period']}-01"))
            import calendar
            end = f"{r['period']}-{calendar.monthrange(int(y), int(m))[1]:02d}"
            con.execute("INSERT INTO payments(import_id, vendor, marketplace, period_start, period_end, payment_date, currency, "
                        "accrued, net, fx_rate, payout_currency, payout_amount, usd, status) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (iid, vendor, vendor, f"{r['period']}-01", end, d.get("payment_date_mode") == "period" and end or end,
                         currency, r["amount"], r["amount"], None if currency == "USD" else rate, currency,
                         r["amount"], round(r["amount"] * rate, 2) if rate else None, "Recorded"))
            con.execute("INSERT INTO payment_lines(payment_id, period, currency, accrued, net, source, usd) "
                        "VALUES(last_insert_rowid(), ?, ?, ?, ?, ?, ?)",
                        (r["period"], currency, r["amount"], r["amount"], "Royalties", round(r["amount"] * rate, 2) if rate else None))
    else:
        period = d.get("period") or ""
        for r in data:
            b, e, method = imp.match_row(con, r["title"], "", vendor)
            con.execute("INSERT INTO royalty_lines(import_id, vendor, period, book_id, edition_id, raw_title, raw_identifier, format, "
                        "royalty, currency, fx_rate, royalty_usd, match_status, match_method) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                        (iid, vendor, period, b, e, r["title"], "", "Serial", r["amount"], currency, rate,
                         round(r["amount"] * rate, 4) if rate else None, "matched" if b else "unmatched", method))
            matched += 1 if b else 0
    set_aside = imp.recompute_superseded(con, iid) if mode != "totals" else 0
    con.commit(); con.close()
    return {"status": "imported", "import_id": iid, "rows": len(data), "matched": matched,
            "unmatched": max(0, len(data) - matched - set_aside) if mode != "totals" else 0, "set_aside": set_aside}


@app.get("/api/imports")
def list_imports():
    con = db.connect()
    out = rows(con, "SELECT i.*, (SELECT COUNT(*) FROM royalty_lines r WHERE r.import_id=i.id AND r.superseded=1) set_aside "
                    "FROM imports i ORDER BY imported_at DESC, id DESC")
    con.close(); return out


@app.delete("/api/imports/{iid}")
def undo_import(iid: int):
    con = db.connect()
    con.execute("DELETE FROM payment_lines WHERE payment_id IN (SELECT id FROM payments WHERE import_id=?)", (iid,))
    con.execute("DELETE FROM payments WHERE import_id=?", (iid,))
    con.execute("DELETE FROM royalty_lines WHERE import_id=?", (iid,))
    con.execute("DELETE FROM imports WHERE id=?", (iid,))
    imp.recompute_superseded(con)
    con.commit(); con.close(); return {"ok": True}

# ================================================================ unmatched queue

@app.get("/api/unmatched")
def unmatched():
    con = db.connect()
    groups = rows(con, "SELECT vendor, raw_title, raw_identifier, GROUP_CONCAT(DISTINCT format) formats, COUNT(*) n, "
                       "ROUND(SUM(royalty_usd),2) usd, MIN(period) first, MAX(period) last, MAX(source='bookreport') from_br, "
                       "MAX(raw_author) author, MAX(raw_series) series, MAX(raw_series_number) series_number FROM royalty_active "
                       "WHERE match_status='unmatched' GROUP BY vendor, raw_title, raw_identifier ORDER BY usd DESC")
    for g in groups:
        g["suggestions"] = imp.suggest(con, g["raw_title"])
    con.close(); return groups


@app.post("/api/unmatched/assign")
async def assign(req: Request):
    """Assign a group of unmatched rows to a book (optionally a new one); saves aliases so it sticks."""
    d = await req.json(); con = db.connect()
    title, ident, vendor = d.get("raw_title") or "", d.get("raw_identifier") or "", d.get("vendor")
    bid = d.get("book_id")
    if d.get("create"):
        c = d["create"]
        fmt = imp.guess_format(d.get("format") or "", ident) or "eBook"
        if fmt not in db.FORMAT_CODES:
            fmt = "eBook"
        bid = create_book(con, {"title": c.get("title") or title, "pen_name_id": c.get("pen_name_id"),
                                "series_id": c.get("series_id"), "status": "Published"}, [fmt])
    if not bid:
        raise HTTPException(400, "Pick a book")
    assign_group(con, vendor, title, ident, d.get("format"), bid, d.get("edition_id"))
    newly = imp.rematch_unmatched(con)
    con.commit(); con.close(); return {"ok": True, "book_id": bid, "also_matched": newly}


def assign_group(con, vendor, title, ident, fmt_text, bid, eid=None):
    """Link unmatched rows (same title + identifier) to a book; record the identifier as a listing + aliases."""
    if ident and not eid:
        fmt = imp.guess_format(fmt_text or "", ident)
        e = row(con, "SELECT id FROM editions WHERE book_id=? AND format=? AND language='EN'", (bid, fmt)) if fmt else None
        if not e and fmt in db.FORMAT_CODES:
            e = {"id": add_edition(con, bid, fmt)}
        if e:
            eid = e["id"]
            nid = imp.norm_id(ident)
            kind = "asin" if nid.startswith("B0") or ((vendor or "").startswith("Amazon") and len(nid) == 10) else \
                   "isbn" if nid.isdigit() and len(nid) == 13 else "store_id"
            if not con.execute(f"SELECT 1 FROM listings WHERE edition_id=? AND UPPER({kind})=UPPER(?)", (eid, ident)).fetchone():
                insert(con, "listings", {"edition_id": eid, "vendor": vendor or "Other", kind: ident})
            if fmt and con.execute("SELECT status FROM editions WHERE id=?", (eid,)).fetchone()[0] in ("Not started", None):
                con.execute("UPDATE editions SET status='Published' WHERE id=?", (eid,))
    if ident:
        imp.save_alias(con, bid, eid, ident, "identifier", vendor)
    if title:
        imp.save_alias(con, bid, None, title, "title", vendor)
    con.execute("UPDATE royalty_lines SET book_id=?, edition_id=?, match_status='matched', match_method='manual' "
                "WHERE match_status='unmatched' AND COALESCE(raw_title,'')=? AND COALESCE(raw_identifier,'')=?", (bid, eid, title or "", ident or ""))


@app.post("/api/unmatched/ignore")
async def ignore(req: Request):
    d = await req.json(); con = db.connect()
    con.execute("UPDATE royalty_lines SET match_status='ignored' WHERE match_status='unmatched' AND COALESCE(raw_title,'')=? AND COALESCE(raw_identifier,'')=?",
                (d.get("raw_title") or "", d.get("raw_identifier") or ""))
    con.commit(); con.close(); return {"ok": True}

# ================================================================ catalog bulk import

CATALOG_COLS = ["title", "subtitle", "pen_name", "series", "series_position", "status", "genre", "subgenre",
                "tropes", "themes", "keywords", "heat", "format", "language", "edition_status", "vendor", "asin", "isbn",
                "store_id", "url", "publish_date", "steps_done", "cover_file", "manuscript_file", "tagline", "blurb", "notes",
                "series_tagline", "series_blurb", "series_content_warning", "series_content_warning_short"]


def resolve_vault_file(con, path):
    """A path in the spreadsheet: absolute, ~/..., or relative to the BookVault folder (Settings)."""
    if not path:
        return None
    p = Path(path).expanduser()
    if not p.is_absolute():
        vault = db.get_setting(con, "vault_path") or "~/Documents/BookVault"
        p = Path(vault).expanduser() / path
    if p.exists():
        return p
    # Forgive stray spaces / capitals in file and folder names (Finder hides a leading space)
    def norm(x): return " ".join(x.split()).lower()
    cur = Path(p.anchor)
    for part in p.parts[1:]:
        nxt = cur / part
        if not nxt.exists():
            try:
                nxt = next((c for c in cur.iterdir() if norm(c.name) == norm(part)), None)
            except OSError:
                nxt = None
            if nxt is None:
                return None
        cur = nxt
    return cur


@app.get("/api/catalog/template")
def catalog_template():
    buf = io.StringIO(); w = csv.writer(buf); w.writerow(CATALOG_COLS)
    w.writerow(["The Lighthouse Keeper's Bargain", "", "Jane Doe", "Harbor Lights", "1", "Published", "Romance",
                "Small Town Romance", "grumpy/sunshine; second chance", "found family; coastal", "lighthouse romance; beach read",
                "3", "eBook", "EN", "Live", "Amazon KDP", "B0XXXXXXXX", "", "", "https://www.amazon.com/dp/B0XXXXXXXX", "2026-12-01"])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": "attachment; filename=catalog-template.csv"})


@app.post("/api/catalog/import")
async def catalog_import(file: UploadFile = File(...), overwrite: str = Form("")):
    overwrite = overwrite in ("1", "true", "on", "yes")
    data = await file.read()
    sheets = imp.read_table(data, file.filename)
    rws = sheets[0]["rows"]; hi = imp.find_header(rws)
    hdr = [imp.s(h).lower().strip().replace(" ", "_") for h in rws[hi]]
    con = db.connect(); books_new = eds_new = lst_new = covers = 0
    missing_files, updated, seen_tags = [], set(), {}
    for r in rws[hi + 1:]:
        g = {hdr[i]: imp.s(r[i]) for i in range(min(len(hdr), len(r)))}
        title = g.get("title")
        if not title:
            continue
        pen_id = None
        if g.get("pen_name"):
            p = row(con, "SELECT id FROM pen_names WHERE LOWER(name)=LOWER(?)", (g["pen_name"],))
            if not p:
                code = "".join(w[0] for w in g["pen_name"].split())[:4].upper()
                pen_id = f"PN-{code}"
                while con.execute("SELECT 1 FROM pen_names WHERE id=?", (pen_id,)).fetchone():
                    pen_id += "X"
                insert(con, "pen_names", {"id": pen_id, "name": g["pen_name"]})
            else:
                pen_id = p["id"]
        ser_id = None
        if g.get("series"):
            s_ = row(con, "SELECT id FROM series WHERE LOWER(title)=LOWER(?)", (g["series"],))
            if not s_:
                ser_id = db.next_id(con, "series", "SER")
                insert(con, "series", {"id": ser_id, "title": g["series"], "pen_name_id": pen_id, "status": "Active"})
            else:
                ser_id = s_["id"]
            for col in ("tagline", "blurb", "content_warning", "content_warning_short"):
                v = g.get("series_" + col)
                if v:
                    if overwrite:
                        con.execute(f"UPDATE series SET {col}=? WHERE id=?", (v, ser_id))
                    else:
                        con.execute(f"UPDATE series SET {col}=? WHERE id=? AND ({col} IS NULL OR {col}='')", (v, ser_id))
        b = row(con, "SELECT id FROM books WHERE LOWER(title)=LOWER(?) AND COALESCE(pen_name_id,'')=COALESCE(?, '')", (title, pen_id))
        if not b and not g.get("pen_name"):  # a file without pen names still finds books that have one since
            b = row(con, "SELECT id FROM books WHERE LOWER(title)=LOWER(?)", (title,))
        if b:
            bid = b["id"]
            if overwrite:
                f = {k: g[k] for k in ("subtitle", "genre", "subgenre", "status", "tagline", "blurb", "notes") if g.get(k)}
                if ser_id:
                    f["series_id"] = ser_id
                if g.get("series_position"):
                    f["series_position"] = imp.num(g["series_position"])
                if pen_id:
                    f["pen_name_id"] = pen_id
                if f:
                    con.execute(f"UPDATE books SET {', '.join(k + '=?' for k in f)} WHERE id=?", (*f.values(), bid))
                for kind, col in (("trope", "tropes"), ("theme", "themes"), ("keyword", "keywords"), ("heat", "heat")):
                    if g.get(col) and not seen_tags.get((bid, kind)):
                        con.execute("DELETE FROM book_tags WHERE book_id=? AND tag_id IN (SELECT id FROM tags WHERE kind=?)", (bid, kind))
                        seen_tags[(bid, kind)] = True
                updated.add(bid)
        else:
            bid = create_book(con, {"title": title, "subtitle": g.get("subtitle") or None, "pen_name_id": pen_id, "series_id": ser_id,
                                    "series_position": imp.num(g.get("series_position")), "status": g.get("status") or "Published",
                                    "genre": g.get("genre") or None, "subgenre": g.get("subgenre") or None,
                                    "tagline": g.get("tagline") or None}, [])
            books_new += 1
        if True:  # tags, blurb, notes, cover and steps: added to new books, and to existing ones only where empty
            for kind, col in (("trope", "tropes"), ("theme", "themes"), ("keyword", "keywords"), ("heat", "heat")):
                for name in re.split(r"[;|]", g.get(col, "")):
                    if name.strip():
                        con.execute("INSERT OR IGNORE INTO tags(name, kind) VALUES(?,?)", (name.strip(), kind))
                        tid = con.execute("SELECT id FROM tags WHERE name=? AND kind=?", (name.strip(), kind)).fetchone()[0]
                        con.execute("INSERT OR IGNORE INTO book_tags VALUES(?,?)", (bid, tid))
            for col in ("blurb", "notes", "tagline"):
                if g.get(col):
                    con.execute(f"UPDATE books SET {col}=? WHERE id=? AND ({col} IS NULL OR {col}='')", (g[col], bid))
            if g.get("cover_file") and not con.execute("SELECT cover_path FROM books WHERE id=? AND cover_path IS NOT NULL AND cover_path!=''", (bid,)).fetchone():
                src = resolve_vault_file(con, g["cover_file"])
                if src:
                    for old in COVERS.glob(f"{bid}_cover.*"):
                        old.unlink()
                    dest = COVERS / f"{bid}_cover{src.suffix.lower() or '.jpg'}"
                    shutil.copy2(src, dest)
                    con.execute("UPDATE books SET cover_path=? WHERE id=?", (dest.name, bid)); covers += 1
                else:
                    missing_files.append(g["cover_file"])
            for st_name in re.split(r"[;|]", g.get("steps_done", "")):
                st_name = st_name.strip()
                if st_name:
                    hit = con.execute("SELECT id FROM production_steps WHERE book_id=? AND LOWER(step)=LOWER(?)", (bid, st_name)).fetchone()
                    if hit:
                        con.execute("UPDATE production_steps SET status='Done' WHERE id=? AND status!='Done'", (hit[0],))
                    else:
                        mx = con.execute("SELECT COALESCE(MAX(sort),0)+1 FROM production_steps WHERE book_id=?", (bid,)).fetchone()[0]
                        insert(con, "production_steps", {"book_id": bid, "step": st_name, "sort": mx, "status": "Done"})
            if g.get("manuscript_file"):
                con.execute("UPDATE production_steps SET file_ref=COALESCE(file_ref, ?) WHERE book_id=? AND step='Manuscript generated'",
                            (g["manuscript_file"], bid))
        fmt = g.get("format") or "eBook"
        lang = (g.get("language") or "EN").upper()
        e = row(con, "SELECT id FROM editions WHERE book_id=? AND format=? AND language=?", (bid, fmt, lang))
        if e:
            eid = e["id"]
        else:
            eid = add_edition(con, bid, fmt, lang); eds_new += 1
        if g.get("edition_status"):
            con.execute("UPDATE editions SET status=? WHERE id=?", (g["edition_status"], eid))
        if g.get("publish_date"):
            con.execute("UPDATE editions SET publish_date=?, status=? WHERE id=?",
                        (g["publish_date"], g.get("edition_status") or "Published", eid))
        if any(g.get(k) for k in ("asin", "isbn", "store_id", "url")):
            insert(con, "listings", {"edition_id": eid, "vendor": g.get("vendor") or "Amazon KDP", "asin": g.get("asin") or None,
                                     "isbn": g.get("isbn") or None, "store_id": g.get("store_id") or None, "url": g.get("url") or None})
            lst_new += 1
    newly = imp.rematch_unmatched(con)
    con.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM book_tags)")
    db.inherit_pen_names(con)
    con.commit(); con.close()
    return {"books": books_new, "updated": len(updated), "editions": eds_new, "listings": lst_new, "rematched": newly, "covers": covers,
            "missing_files": sorted(set(missing_files))[:20]}

# ================================================================ reports

@app.get("/api/dashboard")
def dashboard():
    con = db.connect()
    yr = str(datetime.date.today().year)
    out = {
        "counts": row(con, "SELECT (SELECT COUNT(*) FROM books) books, (SELECT COUNT(*) FROM series) series, "
                           "(SELECT COUNT(*) FROM pen_names) pens, (SELECT COUNT(*) FROM editions) editions, "
                           "(SELECT COUNT(*) FROM books WHERE status='Published') published, "
                           f"(SELECT COUNT(*) FROM books b WHERE ({AVAIL_SQL})='inprogress') prepub"),
        "by_status": rows(con, "SELECT status, COUNT(*) n FROM books GROUP BY status"),
        "prepub_stages": rows(con, f"SELECT b.status, COUNT(*) n FROM books b WHERE ({AVAIL_SQL})='inprogress' GROUP BY b.status ORDER BY n DESC"),
        "received_by_year": rows(con, "SELECT substr(payment_date,1,4) year, ROUND(SUM(usd),2) usd FROM payments GROUP BY year ORDER BY year"),
        "received_this_year": con.execute("SELECT ROUND(COALESCE(SUM(usd),0),2) FROM payments WHERE substr(payment_date,1,4)=?", (yr,)).fetchone()[0],
        "expenses_this_year": con.execute("SELECT ROUND(COALESCE(SUM(amount_usd),0),2) FROM expenses WHERE substr(date,1,4)=?", (yr,)).fetchone()[0],
        "royalty_by_vendor": rows(con, "SELECT vendor, ROUND(SUM(royalty_usd),2) usd FROM royalty_active WHERE substr(period,1,4)=? GROUP BY vendor ORDER BY usd DESC", (yr,)),
        "top_books": rows(con, "SELECT b.id, b.title, ROUND(SUM(r.royalty_usd),2) usd FROM royalty_active r JOIN books b ON b.id=r.book_id GROUP BY b.id ORDER BY usd DESC LIMIT 10"),
        "unmatched": con.execute("SELECT COUNT(*) FROM royalty_active WHERE match_status='unmatched'").fetchone()[0],
        "renewals": rows(con, "SELECT name, amount, currency, next_renewal FROM subscriptions WHERE active=1 AND next_renewal <= date('now','+30 day') ORDER BY next_renewal"),
        "year": yr,
    }
    con.close(); return out


@app.get("/api/reports/years")
def report_years():
    con = db.connect()
    ys = {r[0] for r in con.execute("SELECT DISTINCT substr(payment_date,1,4) FROM payments WHERE payment_date!=''")}
    ys |= {r[0] for r in con.execute("SELECT DISTINCT substr(date,1,4) FROM expenses")}
    ys |= {r[0] for r in con.execute("SELECT DISTINCT substr(period,1,4) FROM royalty_lines WHERE period!=''")}
    con.close(); return sorted((y for y in ys if y), reverse=True)


def tax_data(con, year):
    received = rows(con, "SELECT vendor, marketplace, currency, ROUND(SUM(net),2) net_local, ROUND(SUM(COALESCE(tax_withheld,0)),2) withheld_local, "
                         "ROUND(SUM(usd),2) usd, SUM(fx_estimated) estimated, COUNT(*) payments FROM payments "
                         "WHERE substr(payment_date,1,4)=? GROUP BY vendor, marketplace, currency ORDER BY vendor, usd DESC", (year,))
    by_source = rows(con, "SELECT p.vendor, l.source, ROUND(SUM(l.usd),2) usd FROM payment_lines l JOIN payments p ON p.id=l.payment_id "
                          "WHERE substr(p.payment_date,1,4)=? GROUP BY p.vendor, l.source ORDER BY usd DESC", (year,))
    withheld_usd = con.execute("SELECT ROUND(COALESCE(SUM(COALESCE(tax_withheld,0) * COALESCE(fx_rate,1)),0),2) FROM payments WHERE substr(payment_date,1,4)=?", (year,)).fetchone()[0]
    # per-title royalty lines count as income only for vendors with no recorded payments/totals that year (avoids double counting)
    other_income = rows(con, "SELECT vendor, ROUND(SUM(royalty_usd),2) usd FROM royalty_active WHERE substr(period,1,4)=? "
                             "AND match_status!='ignored' AND vendor NOT IN (SELECT DISTINCT vendor FROM payments WHERE substr(payment_date,1,4)=?) "
                             "GROUP BY vendor ORDER BY usd DESC", (year, year))
    exp = rows(con, "SELECT COALESCE(category,'Uncategorized') category, ROUND(SUM(amount_usd),2) usd, COUNT(*) n FROM expenses WHERE substr(date,1,4)=? GROUP BY category ORDER BY usd DESC", (year,))
    kdp = round(sum(r["usd"] or 0 for r in received), 2)
    other = round(sum(r["usd"] or 0 for r in other_income), 2)
    exp_total = round(sum(r["usd"] or 0 for r in exp), 2)
    return {"year": year, "kdp_received": received, "kdp_by_source": by_source, "kdp_total": kdp, "kdp_withheld_usd": withheld_usd,
            "other_income": other_income, "other_total": other, "income_total": round(kdp + other, 2),
            "expenses": exp, "expense_total": exp_total, "net": round(kdp + other - exp_total, 2),
            "estimated_payments": sum(r["estimated"] or 0 for r in received)}


@app.get("/api/reports/tax")
def tax_report(year: str):
    con = db.connect(); out = tax_data(con, year); con.close(); return out


@app.get("/api/reports/tax.csv")
def tax_csv(year: str):
    con = db.connect(); t = tax_data(con, year)
    exp = rows(con, "SELECT date, vendor, description, category, amount, currency, amount_usd, level, book_id, series_id, receipt_path "
                    "FROM expenses WHERE substr(date,1,4)=? ORDER BY date", (year,))
    con.close()
    buf = io.StringIO(); w = csv.writer(buf)
    w.writerow([f"Tax year {year} summary (payments by payment date; per-title-only vendors by sales period)"])
    w.writerow([]); w.writerow(["INCOME RECEIVED — vendor", "Marketplace", "Currency", "Net (local)", "Withheld (local)", "USD"])
    for r in t["kdp_received"]:
        w.writerow([r["vendor"], r["marketplace"], r["currency"], r["net_local"], r["withheld_local"], r["usd"]])
    w.writerow(["Payments total", "", "", "", "", t["kdp_total"]])
    w.writerow(["Tax withheld (USD)", "", "", "", "", t["kdp_withheld_usd"]])
    w.writerow([]); w.writerow(["By income type", "", "USD"])
    for r in t["kdp_by_source"]:
        w.writerow([r["vendor"], r["source"], r["usd"]])
    w.writerow([]); w.writerow(["Other vendors (from per-title reports)", "USD"])
    for r in t["other_income"]:
        w.writerow([r["vendor"], r["usd"]])
    w.writerow([]); w.writerow(["TOTAL INCOME", t["income_total"]])
    w.writerow([]); w.writerow(["EXPENSES by category", "USD", "Count"])
    for r in t["expenses"]:
        w.writerow([r["category"], r["usd"], r["n"]])
    w.writerow(["TOTAL EXPENSES", t["expense_total"]])
    w.writerow([]); w.writerow(["NET", t["net"]])
    w.writerow([]); w.writerow(["EXPENSE DETAIL"]); w.writerow(["Date", "Vendor", "Description", "Category", "Amount", "Currency", "USD", "Level", "Book", "Series", "Receipt"])
    for x in exp:
        w.writerow(list(x.values()))
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f"attachment; filename=tax-summary-{year}.csv"})


@app.get("/api/reports/income")
def income_report():
    con = db.connect()
    out = {
        "by_year_source": rows(con, "SELECT p.vendor, substr(p.payment_date,1,4) year, l.source, ROUND(SUM(l.usd),2) usd FROM payment_lines l "
                                    "JOIN payments p ON p.id=l.payment_id GROUP BY p.vendor, year, l.source ORDER BY p.vendor, year, usd DESC"),
        "by_year_market": rows(con, "SELECT vendor, substr(payment_date,1,4) year, marketplace, ROUND(SUM(usd),2) usd FROM payments GROUP BY vendor, year, marketplace ORDER BY year, usd DESC"),
        "by_month": rows(con, "SELECT vendor, substr(payment_date,1,7) month, ROUND(SUM(usd),2) usd FROM payments GROUP BY vendor, month ORDER BY month"),
        "vendors": [r["vendor"] for r in rows(con, "SELECT vendor, SUM(usd) t FROM payments GROUP BY vendor ORDER BY t DESC")],
        "payments": rows(con, "SELECT * FROM payments ORDER BY payment_date DESC, usd DESC LIMIT 3000"),
    }
    con.close(); return out


@app.get("/api/reports/books")
def books_report():
    con = db.connect(); out = book_summaries(con, order="b.title"); con.close()
    return sorted(out, key=lambda b: -b["profit"])

# ================================================================ ratings & ranks (pasted from Book Report)

@app.post("/api/ratings/preview")
async def ratings_preview(req: Request):
    d = await req.json(); con = db.connect()
    out = imp.parse_ratings(d.get("text", ""))
    for r in out:
        r["book_id"], _ = imp.match_long_title(con, r["title"])
    con.close(); return {"rows": out}


@app.post("/api/ratings/paste")
async def ratings_paste(req: Request):
    d = await req.json()
    rows_ = imp.parse_ratings(d.get("text", ""))
    if not rows_:
        raise HTTPException(400, "No ranks or ratings found in the pasted text. Copy the list from Book Report (⌘A, ⌘C) and paste it here.")
    when = d.get("date") or datetime.date.today().isoformat()
    con = db.connect(); matched = 0
    for r in rows_:
        bid, _ = imp.match_long_title(con, r["title"])
        if not bid:  # a title linked by hand before
            prev = con.execute("SELECT book_id FROM ratings WHERE raw_title=? AND book_id IS NOT NULL LIMIT 1", (r["title"],)).fetchone()
            bid = prev[0] if prev else None
        con.execute("INSERT INTO ratings(book_id, raw_title, marketplace, store, rank, rating, rating_count, captured_at, sub_rank, sub_category, subcategories) "
                    "VALUES(?,?,?,?,?,?,?,?,?,?,?) "
                    "ON CONFLICT(raw_title, marketplace, captured_at) DO UPDATE SET book_id=COALESCE(excluded.book_id, ratings.book_id), "
                    "store=excluded.store, rank=excluded.rank, rating=excluded.rating, rating_count=excluded.rating_count, "
                    "sub_rank=excluded.sub_rank, sub_category=excluded.sub_category, subcategories=excluded.subcategories",
                    (bid, r["title"], r["marketplace"], r["store"], r["rank"], r["rating"], r["count"], when,
                     r.get("sub_rank"), r.get("sub_category"), json.dumps(r.get("subcategories") or [])))
        matched += 1 if bid else 0
    con.commit(); con.close()
    return {"rows": len(rows_), "matched": matched, "unmatched": len(rows_) - matched, "date": when}


@app.get("/api/ratings/unmatched")
def ratings_unmatched():
    con = db.connect()
    out = rows(con, "SELECT raw_title, MAX(captured_at) last, MAX(rating) rating, MAX(rating_count) count FROM ratings "
                    "WHERE book_id IS NULL GROUP BY raw_title ORDER BY raw_title")
    for r in out:
        r["suggestions"] = imp.suggest(con, r["raw_title"])
    con.close(); return out


@app.post("/api/ratings/assign")
async def ratings_assign(req: Request):
    d = await req.json(); con = db.connect()
    con.execute("UPDATE ratings SET book_id=? WHERE raw_title=?", (d["book_id"], d["raw_title"]))
    imp.save_alias(con, d["book_id"], None, d["raw_title"], "title", "Amazon KDP")
    con.commit(); con.close(); return {"ok": True}


# ================================================================ Book Report connector

@app.get("/api/bookreport")
def br_status():
    con = db.connect()
    out = {"connected": bool(db.get_setting(con, "bookreport_key")),
           "key_hint": (lambda k: f"…{k[-4:]}" if k else "")(db.get_setting(con, "bookreport_key", "")),
           "interval": int(db.get_setting(con, "bookreport_interval", "60") or 0),
           "last_sync": db.get_setting(con, "bookreport_last_sync"),
           "last_error": db.get_setting(con, "bookreport_last_error"),
           "running": br.STATUS["running"], "message": br.STATUS["message"],
           "rows": con.execute("SELECT COUNT(*) FROM royalty_lines WHERE source='bookreport'").fetchone()[0],
           "unmatched": con.execute("SELECT COUNT(DISTINCT raw_title) FROM royalty_lines WHERE source='bookreport' AND match_status='unmatched'").fetchone()[0]}
    con.close(); return out


@app.put("/api/bookreport")
async def br_save(req: Request):
    d = await req.json(); con = db.connect()
    if d.get("key"):
        key = br.clean_key(d["key"])
        try:
            info = br.test(key)
        except br.BookReportError as e:
            con.close(); raise HTTPException(400, str(e))
        db.set_setting(con, "bookreport_key", key)
        db.set_setting(con, "bookreport_last_error", "")
    if "interval" in d:
        db.set_setting(con, "bookreport_interval", str(int(d["interval"] or 0)))
    if d.get("disconnect"):
        db.set_setting(con, "bookreport_key", "")
    con.commit(); con.close(); return {"ok": True}


@app.post("/api/bookreport/test")
def br_test():
    con = db.connect(); key = db.get_setting(con, "bookreport_key"); con.close()
    if not key:
        raise HTTPException(400, "No API key saved.")
    try:
        return br.test(key)
    except br.BookReportError as e:
        raise HTTPException(400, str(e))


@app.post("/api/bookreport/sync")
async def br_sync(req: Request):
    d = await req.json() if (await req.body()) else {}
    import threading
    if br.STATUS["running"]:
        return {"status": "busy"}
    threading.Thread(target=br.run_sync, args=(d.get("since_year"),), daemon=True).start()
    return {"status": "started"}


@app.post("/api/bookreport/create-books")
async def br_create_books(req: Request):
    """Create pen names, series, books, editions and listings for every unmatched Book Report title."""
    d = await req.json() if (await req.body()) else {}
    con = db.connect()
    groups = rows(con, "SELECT raw_title, raw_identifier, vendor, format, MAX(raw_author) author, MAX(raw_series) series, "
                       "MAX(raw_series_number) num FROM royalty_lines WHERE source='bookreport' AND match_status='unmatched' "
                       "AND COALESCE(raw_title,'')!='' GROUP BY raw_title, raw_identifier, vendor, format ORDER BY raw_title")
    created = linked = 0
    cache = {}
    for g in groups:
        if d.get("only_titles") and g["raw_title"] not in d["only_titles"]:
            continue
        pen_id = None
        if g["author"]:
            p = row(con, "SELECT id FROM pen_names WHERE LOWER(name)=LOWER(?)", (g["author"],))
            if p:
                pen_id = p["id"]
            else:
                code = re.sub(r"[^A-Z]", "", "".join(w[0] for w in g["author"].split()).upper())[:4] or "PN"
                pen_id = f"PN-{code}"
                while con.execute("SELECT 1 FROM pen_names WHERE id=?", (pen_id,)).fetchone():
                    pen_id += "X"
                insert(con, "pen_names", {"id": pen_id, "name": g["author"]})
        ser_id = None
        if g["series"]:
            s_ = row(con, "SELECT id FROM series WHERE LOWER(title)=LOWER(?)", (g["series"],))
            if s_:
                ser_id = s_["id"]
            else:
                ser_id = db.next_id(con, "series", "SER")
                insert(con, "series", {"id": ser_id, "title": g["series"], "pen_name_id": pen_id, "status": "Active"})
        ck = (imp.norm_title(g["raw_title"]), pen_id)
        bid = cache.get(ck)
        if not bid:
            b, _, _ = imp.match_row(con, g["raw_title"], "", None)
            bid = b
        if not bid:
            bid = create_book(con, {"title": g["raw_title"], "pen_name_id": pen_id, "series_id": ser_id,
                                    "series_position": g["num"], "status": "Published"}, [])
            created += 1
        cache[ck] = bid
        assign_group(con, g["vendor"], g["raw_title"], g["raw_identifier"] or "", g["format"], bid)
        linked += 1
    newly = imp.rematch_unmatched(con)
    con.commit(); con.close()
    return {"created": created, "linked": linked, "also_matched": newly}


@app.post("/api/bookreport/catalog")
async def br_catalog(req: Request):
    """Import books, pen names, series, editions, IDs and covers from Book Report's catalog (background job)."""
    d = await req.json() if (await req.body()) else {}
    con = db.connect(); key = db.get_setting(con, "bookreport_key"); con.close()
    if not key:
        raise HTTPException(400, "Connect Book Report first.")
    def job(con, progress):
        progress("Reading your Book Report catalog…")
        out = br.import_catalog(con, key, create=d.get("create", True), progress=progress)
        con.commit()
        covers = out.pop("covers")
        if d.get("covers", True):
            out.update(br.fetch_covers(con, covers, progress=progress))
        out["_message"] = (f"Catalog: {out['created']} books created, {out['updated']} updated, {out['listings']} IDs added"
                           + (f", {out.get('covers_saved', 0)} covers saved" if d.get("covers", True) else ""))
        return out
    return br.run_job("Importing from Book Report", job)


@app.post("/api/covers/fetch")
def covers_fetch():
    """Find covers for books that don't have one: Amazon (by ASIN), then Open Library (by ISBN)."""
    def job(con, progress):
        out = br.fetch_covers(con, [], progress=progress)
        out["_message"] = f"Covers: {out['covers_saved']} saved of {out['covers_checked']} books checked"
        return out
    return br.run_job("Fetching covers", job)


@app.post("/api/books/fill-details")
async def fill_details(req: Request):
    """Blurb, subtitle, genre/subgenre, release date from Google Books / Open Library — empty fields only."""
    d = await req.json() if (await req.body()) else {}
    from . import enrich
    return br.run_job("Filling in book details", lambda con, progress: enrich.fill_missing(con, d.get("ids"), progress))


@app.post("/api/books/split-titles")
async def split_titles_ep(req: Request):
    """Split 'Title: subtitle (Series Book 2)' into title, subtitle and book number. dry_run=true previews."""
    d = await req.json() if (await req.body()) else {}
    from . import enrich
    con = db.connect()
    out = enrich.split_titles(con, d.get("ids"), dry_run=d.get("dry_run", False))
    if not d.get("dry_run"):
        con.commit()
    con.close(); return {"changes": out}


@app.get("/api/jobs")
def job_status():
    return {"running": br.STATUS["running"], "message": br.STATUS["message"], "result": br.STATUS.get("result")}


br.start_background()

# ================================================================ AI (same providers/keys as Manuscript Editor)
from . import ai, cloud


@app.get("/api/ai")
def ai_status():
    con = db.connect(); s = ai.settings(con); con.close()
    return {**s, "providers": {p: {"name": v["name"], "key_url": v["key_url"]} for p, v in cloud.TEXT_PROVIDERS.items()},
            "keys": cloud.key_status(), "local_presets": ai.LOCAL_PRESETS, "preset_names": ai.PRESET_NAMES,
            "keys_path": str(cloud.KEYS_PATH)}


@app.put("/api/ai")
async def ai_save(req: Request):
    d = await req.json(); con = db.connect()
    for k, setting in (("provider", "ai_provider"), ("model", "ai_model"), ("local_preset", "ai_local_preset"), ("local_base_url", "ai_local_base_url")):
        if k in d:
            db.set_setting(con, setting, d[k] or "")
    if d.get("local_preset") and "local_base_url" not in d:
        db.set_setting(con, "ai_local_base_url", ai.LOCAL_PRESETS.get(d["local_preset"], ""))
    con.commit(); con.close()
    return {"ok": True}


@app.put("/api/ai/keys/{provider}")
async def ai_key(provider: str, req: Request):
    if provider not in cloud.TEXT_PROVIDERS:
        raise HTTPException(404, "Unknown provider")
    cloud.set_key(provider, (await req.json()).get("key") or None)
    return {"ok": True, "keys": cloud.key_status()}


@app.get("/api/ai/models")
def ai_models():
    con = db.connect(); out = ai.all_models(con); con.close(); return out


@app.post("/api/ai/import-siblings")
def ai_import():
    con = db.connect()
    try:
        out = ai.import_from_siblings(con)
    except ai.AIError as e:
        con.close(); raise HTTPException(404, str(e))
    con.commit(); con.close(); return out


@app.post("/api/ai/test")
def ai_test():
    con = db.connect()
    try:
        out = ai.complete(con, "You are a terse assistant.", "Reply with exactly: OK, ready.", max_tokens=200)
    except ai.AIError as e:
        con.close(); raise HTTPException(400, str(e))
    con.close(); return {"reply": out[:200]}


@app.post("/api/ai/suggest-book/{bid}")
async def ai_suggest_book(bid: str, req: Request):
    d = await req.json() if (await req.body()) else {}
    b = get_book(bid)
    b.update({k: v for k, v in d.items() if k in ("title", "subtitle", "blurb", "notes", "genre", "subgenre") and v})
    if not (b.get("blurb") or "").strip() and not (b.get("notes") or "").strip():
        raise HTTPException(400, "Add a blurb (or notes) first — that's what the AI reads.")
    con = db.connect()
    existing = {k: [t["name"] for t in rows(con, "SELECT name FROM tags WHERE kind=? ORDER BY name", (k,))][:80] for k in TAG_KINDS}
    try:
        out = ai.suggest_book(con, b, existing)
    except ai.AIError as e:
        con.close(); raise HTTPException(400, str(e))
    con.close(); return out


@app.post("/api/ai/suggest-category")
async def ai_suggest_category(req: Request):
    d = await req.json(); con = db.connect()
    cats = json.loads(db.get_setting(con, "expense_categories", json.dumps(db.DEFAULT_EXPENSE_CATEGORIES)))
    try:
        out = ai.suggest_category(con, d.get("vendor", ""), d.get("description", ""), d.get("amount"), cats)
    except ai.AIError as e:
        con.close(); raise HTTPException(400, str(e))
    con.close(); return out

# ================================================================ static UI

@app.get("/api/update-check")
def update_check():
    """Is a newer version on GitHub? (Cached for 6 hours; offline just means no banner.)"""
    from . import updates
    return updates.check()


@app.post("/api/update-install")
def update_install():
    """Desktop app only: download the new release, swap it in and reopen."""
    from . import updates
    return updates.install()


@app.get("/api/update-status")
def update_status():
    from . import updates
    return updates.status()


app.mount("/static", StaticFiles(directory=STATIC), name="static")


@app.get("/")
def index():
    return FileResponse(STATIC / "index.html")

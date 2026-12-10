"""Book Report API connector (https://www.getbookreport.com/api-reference).

Pulls per-book earnings by distributor / identifier / format / marketplace / month and stores them
as royalty_lines (source='bookreport'). Each sync replaces the Book Report rows for the months it
covers, so revised numbers (late KENP, refunds) overwrite older ones instead of adding to them.
"""
import json, re, datetime, ssl, urllib.request, urllib.error, threading, time

from . import db
from . import importers as imp

BASE = "https://app.getbookreport.com/api/v1"
ATTRS = ["distributor", "book_id", "book", "author", "series", "series_number", "format", "marketplace", "month"]
METRICS = ["earnings", "units", "pages_read", "borrows"]

VENDOR_MAP = [("kindle", "Amazon KDP"), ("kdp", "Amazon KDP"), ("amazon", "Amazon KDP"), ("draft2digital", "Draft2Digital"),
              ("d2d", "Draft2Digital"), ("smashwords", "Draft2Digital"), ("google", "Google Play Books"),
              ("apple", "Apple Books"), ("kobo", "Kobo"), ("barnes", "Barnes & Noble"), ("acx", "Audible / ACX"),
              ("audible", "Audible / ACX"), ("findaway", "Audible / ACX")]


class BookReportError(Exception):
    pass


def vendor_name(distributor):
    d = (distributor or "").lower()
    for k, v in VENDOR_MAP:
        if k in d:
            return v
    return distributor or "Book Report"


def _ssl_context():
    """Python from python.org on a Mac has no certificates until 'Install Certificates' is run, so every
    https call fails. certifi (installed with httpx) carries its own, so use that when it's there."""
    try:
        import certifi
        return ssl.create_default_context(cafile=certifi.where())
    except Exception:
        return ssl.create_default_context()


_SSL = _ssl_context()


def clean_key(key):
    """Forgive a pasted 'Bearer ' prefix, quotes or spaces around the key."""
    k = (key or "").strip().strip('"').strip("'").strip()
    if k.lower().startswith("bearer "):
        k = k[7:].strip()
    return k


def call(key, method, path, body=None, timeout=90):
    key = clean_key(key)
    req = urllib.request.Request(BASE + path, method=method,
                                 data=json.dumps(body).encode() if body is not None else None,
                                 headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json",
                                          "Accept": "application/json", "User-Agent": "BookRoyaltyTracker/1.0"})
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout, context=_SSL) as r:
                raw = r.read().decode(errors="replace")
            try:
                return json.loads(raw or "{}")
            except ValueError:
                raise BookReportError(f"Book Report sent back something that isn't data: {raw[:200]}")
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code == 429 and attempt < 2:
                time.sleep(min(int(e.headers.get("Retry-After", "30") or 30), 120)); continue
            msg = ""
            try:
                j = json.loads(detail)
                msg = j.get("message") or j.get("error") or j.get("detail") or ""
                if isinstance(msg, dict):
                    msg = msg.get("message") or json.dumps(msg)
            except Exception:
                msg = detail
            extra = f" Book Report said: {str(msg)[:200]}" if msg else ""
            if e.code == 401:
                raise BookReportError("Book Report didn't accept the API key (401). Copy it again from Book Report → Settings → API, "
                                      "or create a new one, and paste the whole key." + extra)
            if e.code in (402, 403):
                raise BookReportError(f"Book Report says this account doesn't have API access ({e.code}). API access may need a paid "
                                      "Book Report plan or an active API trial. Check your plan in Book Report, or ask their support." + extra)
            if e.code in (500, 504) and attempt < 2:
                time.sleep(5); continue
            raise BookReportError(f"Book Report error {e.code}: {detail}")
        except urllib.error.URLError as e:
            if attempt < 2:
                time.sleep(3); continue
            reason = str(e.reason)
            if "CERTIFICATE_VERIFY_FAILED" in reason:
                raise BookReportError("Your computer couldn't verify Book Report's security certificate. On a Mac, open "
                                      "Applications → Python 3.x and double-click 'Install Certificates.command', then try again.")
            raise BookReportError(f"Couldn't reach Book Report: {reason}. Check your internet connection.")
    raise BookReportError("Book Report didn't respond.")


def test(key):
    ctx = call(key, "GET", "/account-context")
    try:
        upd = call(key, "GET", "/account-updates")
    except BookReportError:
        upd = None
    return {"context": ctx, "updates": upd}


def month_key(v):
    s = str(v or "")
    if len(s) >= 7 and s[4] in "-/" and s[:4].isdigit():
        return f"{s[:4]}-{int(s[5:7]):02d}"
    for fmt in ("%B %Y", "%b %Y", "%Y-%m-%d"):
        try:
            return datetime.datetime.strptime(s, fmt).strftime("%Y-%m")
        except ValueError:
            pass
    return s[:7]


def fetch(key, start, end):
    body = {"start": start, "end": end, "attributes": ATTRS, "metrics": METRICS, "currency": "USD", "limit": 50000}
    res = call(key, "POST", "/report", body)
    win = res.get("rowWindow") or {}
    return res.get("rows", []), bool(win.get("truncated"))


def month_ranges(start_year, end_date):
    y, m = start_year, 1
    while (y, m) <= (end_date.year, end_date.month):
        first = datetime.date(y, m, 1)
        nxt = datetime.date(y + (m == 12), m % 12 + 1, 1)
        yield first, min(nxt - datetime.timedelta(days=1), end_date)
        y, m = nxt.year, nxt.month


def sync(con, key, since_year=None, progress=None):
    """Pull Book Report data from since_year (default: last 3 months) through today."""
    today = datetime.date.today()
    if since_year:
        chunks = []
        for y in range(int(since_year), today.year + 1):
            chunks.append((datetime.date(y, 1, 1), min(datetime.date(y, 12, 31), today)))
    else:
        start = (today.replace(day=1) - datetime.timedelta(days=62)).replace(day=1)
        chunks = [(start, today)]
    all_rows, months = [], set()
    for a, b in chunks:
        rows_, truncated = fetch(key, a.isoformat(), b.isoformat())
        if truncated:  # too many rows for one request -> go month by month
            rows_ = []
            for ma, mb in month_ranges(a.year, b):
                if ma < a:
                    continue
                r2, t2 = fetch(key, ma.isoformat(), mb.isoformat())
                rows_ += r2
        all_rows += rows_
        # every month in the chunk counts as covered, even with no sales, so stale rows get cleared
        for ma, mb in month_ranges(a.year, b):
            if ma >= a.replace(day=1):
                months.add(ma.strftime("%Y-%m"))
        if progress:
            progress(f"{a.year}: {len(rows_)} rows")

    cur = con.execute("INSERT INTO imports(filename, sha256, kind, vendor, rows) VALUES(?,?,?,?,?)",
                      (f"Book Report sync {min(months) if months else ''} → {max(months) if months else ''}",
                       f"bookreport-{datetime.datetime.now().isoformat()}", "bookreport", "Book Report", 0))
    iid = cur.lastrowid
    # carry manual matches forward, then replace the covered months
    if months:
        q = ",".join("?" * len(months))
        con.execute(f"DELETE FROM royalty_lines WHERE source='bookreport' AND substr(period,1,7) IN ({q})", tuple(months))
        con.execute("DELETE FROM imports WHERE kind='bookreport' AND id!=? AND id NOT IN (SELECT DISTINCT import_id FROM royalty_lines WHERE import_id IS NOT NULL)", (iid,))
    n = matched = 0
    for r in all_rows:
        earn = imp.num(r.get("earnings"))
        units, pages, borrows = imp.num(r.get("units")), imp.num(r.get("pages_read")), imp.num(r.get("borrows"))
        if not any((earn, units, pages, borrows)):
            continue
        title, ident = imp.s(r.get("book")), imp.s(r.get("book_id"))
        vendor = vendor_name(r.get("distributor"))
        b, e, method = imp.match_row(con, title, ident, vendor)
        con.execute(
            "INSERT INTO royalty_lines(import_id, vendor, period, marketplace, book_id, edition_id, raw_title, raw_identifier, format, "
            "units, kenp, borrows, royalty, currency, fx_rate, royalty_usd, match_status, match_method, raw_author, raw_series, "
            "raw_series_number, source) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (iid, vendor, month_key(r.get("month")), imp.s(r.get("marketplace")), b, e, title, ident,
             imp.guess_format(imp.s(r.get("format")), ident), units, pages, borrows, earn, "USD", 1.0, earn,
             "matched" if b else "unmatched", method, imp.s(r.get("author")) or None, (imp.s(r.get("series")) if imp.s(r.get("series")).lower() not in NO_SERIES else "") or None,
             imp.num(r.get("series_number")), "bookreport"))
        n += 1; matched += 1 if b else 0
    con.execute("UPDATE imports SET rows=? WHERE id=?", (n, iid))
    imp.recompute_superseded(con)  # file/paste rows for the same platform + month are now set aside
    db.set_setting(con, "bookreport_last_sync", datetime.datetime.now().isoformat(timespec="seconds"))
    db.set_setting(con, "bookreport_last_result", json.dumps({"rows": n, "matched": matched, "months": sorted(months)[:1] + sorted(months)[-1:]}))
    return {"rows": n, "matched": matched, "unmatched": n - matched, "months": len(months)}


# ---------------------------------------------------------------- background auto-sync

_lock = threading.Lock()
STATUS = {"running": False, "message": ""}


def run_sync(since_year=None):
    if not _lock.acquire(blocking=False):
        return {"status": "busy"}
    STATUS.update(running=True, message="Syncing…")
    try:
        con = db.connect()
        key = db.get_setting(con, "bookreport_key")
        if not key:
            raise BookReportError("No Book Report API key saved.")
        out = sync(con, key, since_year, progress=lambda m: STATUS.update(message=m))
        con.commit(); con.close()
        STATUS.update(message=f"Synced {out['rows']} rows ({out['unmatched']} need matching)")
        return {"status": "ok", **out}
    except BookReportError as e:
        STATUS.update(message=str(e))
        try:
            c2 = db.connect(); db.set_setting(c2, "bookreport_last_error", str(e)); c2.commit(); c2.close()
        except Exception:
            pass
        return {"status": "error", "message": str(e)}
    finally:
        STATUS["running"] = False
        _lock.release()


def _loop():
    while True:
        try:
            con = db.connect()
            key = db.get_setting(con, "bookreport_key")
            mins = int(db.get_setting(con, "bookreport_interval", "60") or 0)
            last = db.get_setting(con, "bookreport_last_sync")
            con.close()
            due = not last or (datetime.datetime.now() - datetime.datetime.fromisoformat(last)).total_seconds() >= mins * 60
            if key and mins > 0 and due:
                run_sync()
        except Exception:
            pass
        time.sleep(60)


def start_background():
    threading.Thread(target=_loop, daemon=True).start()


# ---------------------------------------------------------------- catalog + covers

NO_SERIES = {"not set", "none", "n/a", "na", "-", "—", "standalone", "no series"}


def attr(o, k):
    """Book Report wraps most catalog fields as {value, inferred}."""
    v = (o or {}).get(k)
    return v.get("value") if isinstance(v, dict) else v


def fetch_catalog(key):
    books, offset = [], 0
    while True:
        qs = f"/catalog?includeEditions=true&limit=500&offset={offset}"
        res = call(key, "GET", qs)
        page = res.get("books") or []
        books += page
        meta = res.get("meta") or {}
        if not page or not meta.get("truncated") and len(page) < 500:
            break
        offset += len(page)
        if offset > 20000:
            break
    return [b for b in books if not b.get("nonBook") and not b.get("archived")]


LANGS = {"english": "EN", "german": "DE", "deutsch": "DE", "spanish": "ES", "español": "ES", "french": "FR", "français": "FR",
         "italian": "IT", "italiano": "IT", "portuguese": "PT", "dutch": "NL", "japanese": "JA", "chinese": "ZH",
         "polish": "PL", "swedish": "SV", "danish": "DA", "norwegian": "NO", "finnish": "FI", "turkish": "TR", "korean": "KO"}


def lang_code(v):
    v = (v or "").strip()
    if not v:
        return "EN"
    if len(v) <= 3 and v.isalpha():
        return v[:2].upper()
    return LANGS.get(v.lower().split()[0].split("(")[0], v[:2].upper())


def id_kind(ident, vendor=""):
    n = imp.norm_id(ident)
    if n.startswith("B0") or (vendor.startswith("Amazon") and len(n) == 10):
        return "asin"
    if n.isdigit() and len(n) in (10, 13) and n[:3] in ("978", "979") or (n.isdigit() and len(n) == 10 and not vendor.startswith("Amazon")):
        return "isbn"
    return "store_id"


def import_catalog(con, key, create=True, progress=None):
    """Create/update books, pen names, series, editions and listings from Book Report's catalog.
    Existing books are matched by edition ID first, then by title + pen name. Returns counts and covers to fetch."""
    from .main import create_book, add_edition, insert  # reuse the app's own helpers
    cat = fetch_catalog(key)
    out = {"books_in_catalog": len(cat), "created": 0, "updated": 0, "editions": 0, "listings": 0, "covers": []}
    for i, bk in enumerate(cat):
        title = imp.s(attr(bk, "title"))
        if not title:
            continue
        author, series = imp.s(attr(bk, "author")), imp.s(attr(bk, "series"))
        if series.strip().lower() in NO_SERIES:
            series = ""
        pos, image, pub = attr(bk, "seriesPosition"), attr(bk, "image"), imp.s(attr(bk, "publicationDate"))[:10]
        eds = bk.get("editions") or []
        # --- find the local book
        bid = None
        for e in eds:
            b, _, _ = imp.match_row(con, "", imp.s(e.get("editionKey")))
            if b:
                bid = b; break
        pen_id = None
        if author:
            p = con.execute("SELECT id FROM pen_names WHERE LOWER(name)=LOWER(?)", (author,)).fetchone()
            if p:
                pen_id = p[0]
            elif create:
                code = re.sub(r"[^A-Z]", "", "".join(w[0] for w in author.split()).upper())[:4] or "PN"
                pen_id = f"PN-{code}"
                while con.execute("SELECT 1 FROM pen_names WHERE id=?", (pen_id,)).fetchone():
                    pen_id += "X"
                con.execute("INSERT INTO pen_names(id, name) VALUES(?,?)", (pen_id, author))
        if not bid:
            nt = imp.norm_title(title)
            for r in con.execute("SELECT id, title, pen_name_id FROM books"):
                if imp.norm_title(r[1]) == nt and (not pen_id or not r[2] or r[2] == pen_id):
                    bid = r[0]; break
        ser_id = None
        if series:
            s_ = con.execute("SELECT id FROM series WHERE LOWER(title)=LOWER(?)", (series,)).fetchone()
            if s_:
                ser_id = s_[0]
            elif create:
                ser_id = db.next_id(con, "series", "SER")
                con.execute("INSERT INTO series(id, title, pen_name_id, status) VALUES(?,?,?,?)", (ser_id, series, pen_id, "Active"))
        if not bid:
            if not create:
                continue
            bid = create_book(con, {"title": title, "pen_name_id": pen_id, "series_id": ser_id, "series_position": pos,
                                    "status": "Published"}, [])
            out["created"] += 1
        else:
            # fill gaps only — never overwrite what you typed
            con.execute("UPDATE books SET pen_name_id=COALESCE(pen_name_id, ?), series_id=COALESCE(series_id, ?), "
                        "series_position=COALESCE(series_position, ?) WHERE id=?", (pen_id, ser_id, pos, bid))
            out["updated"] += 1
        imp.save_alias(con, bid, None, title, "title", "Book Report")
        # --- editions + listings
        for e in eds:
            ident = imp.s(e.get("editionKey"))
            vendor = vendor_name(attr(e, "distributor"))
            fmt = imp.guess_format(imp.s(attr(e, "format")), ident)
            fmt = fmt if fmt in db.FORMAT_CODES else "eBook"
            lang = lang_code(imp.s(attr(e, "language")))
            ed = con.execute("SELECT id FROM editions WHERE book_id=? AND format=? AND language=?", (bid, fmt, lang)).fetchone()
            if ed:
                eid = ed[0]
            else:
                eid = add_edition(con, bid, fmt, lang); out["editions"] += 1
            con.execute("UPDATE editions SET status='Published', publish_date=COALESCE(publish_date, ?), "
                        "title_override=COALESCE(title_override, ?) WHERE id=?",
                        (pub or None, imp.s(e.get("sourceTitle")) if lang != "EN" else None, eid))
            if ident:
                kind = id_kind(ident, vendor)
                if not con.execute(f"SELECT 1 FROM listings WHERE edition_id=? AND UPPER({kind})=UPPER(?)", (eid, ident)).fetchone():
                    insert(con, "listings", {"edition_id": eid, "vendor": vendor, kind: ident, "url": imp.s(attr(e, "url")) or None, "status": "Live"})
                    out["listings"] += 1
                imp.save_alias(con, bid, eid, ident, "identifier", vendor)
            if not image:
                image = attr(e, "image")
        has = con.execute("SELECT cover_path FROM books WHERE id=?", (bid,)).fetchone()[0]
        if image and not has:
            out["covers"].append((bid, image))
        if progress and i % 25 == 0:
            progress(f"Catalog: {i + 1}/{len(cat)} books…")
    imp.rematch_unmatched(con)
    imp.recompute_superseded(con)
    return out


def download_cover(url, bid):
    """Save a cover image into the covers folder. Returns the file name, or None if it isn't a real image."""
    import httpx
    try:
        r = httpx.get(url, timeout=20, follow_redirects=True, headers={"User-Agent": "Mozilla/5.0 BookRoyaltyTracker"})
    except Exception:
        return None
    ct = r.headers.get("content-type", "")
    if r.status_code != 200 or not ct.startswith("image/") or len(r.content) < 1500:  # Amazon sends a tiny gif for "no image"
        return None
    ext = {"image/png": ".png", "image/webp": ".webp", "image/gif": ".gif"}.get(ct.split(";")[0], ".jpg")
    covers = db.DATA_DIR / "covers"
    covers.mkdir(parents=True, exist_ok=True)
    for old in covers.glob(f"{bid}_cover.*"):
        old.unlink()
    (covers / f"{bid}_cover{ext}").write_bytes(r.content)
    return f"{bid}_cover{ext}"


def cover_candidates(con, bid):
    """Where to look for a book's cover when Book Report doesn't have one: Amazon by ASIN, Open Library by ISBN."""
    urls = []
    for (asin,) in con.execute("SELECT DISTINCT l.asin FROM listings l JOIN editions e ON e.id=l.edition_id "
                               "WHERE e.book_id=? AND l.asin IS NOT NULL ORDER BY e.format='eBook' DESC", (bid,)):
        a = imp.norm_id(asin)
        urls += [f"https://m.media-amazon.com/images/P/{a}.01.LZZZZZZZ.jpg",
                 f"https://images-na.ssl-images-amazon.com/images/P/{a}.01.L.jpg"]
    for (isbn,) in con.execute("SELECT DISTINCT l.isbn FROM listings l JOIN editions e ON e.id=l.edition_id "
                               "WHERE e.book_id=? AND l.isbn IS NOT NULL", (bid,)):
        urls.append(f"https://covers.openlibrary.org/b/isbn/{imp.norm_id(isbn)}-L.jpg?default=false")
    return urls


def fetch_covers(con, pairs=None, progress=None):
    """Download covers. pairs = [(book_id, url)] from Book Report; plus every other book still without a cover."""
    done, tried = 0, 0
    pairs = list(pairs or [])
    seen = {b for b, _ in pairs}
    for (bid,) in con.execute("SELECT id FROM books WHERE cover_path IS NULL OR cover_path=''").fetchall():
        if bid not in seen:
            pairs.append((bid, None))
    for i, (bid, url) in enumerate(pairs):
        tried += 1
        name = None
        for u in ([url] if url else []) + cover_candidates(con, bid):
            name = download_cover(u, bid)
            if name:
                break
        if name:
            con.execute("UPDATE books SET cover_path=? WHERE id=?", (name, bid)); done += 1
            if url:
                con.execute("UPDATE books SET cover_url=COALESCE(cover_url, ?) WHERE id=?", (url, bid))
        if i % 10 == 0:
            con.commit()
            if progress:
                progress(f"Covers: {i + 1}/{len(pairs)} checked, {done} saved…")
    return {"covers_saved": done, "covers_checked": tried}


def run_job(name, fn):
    """Run a long job in the background (one at a time), reporting progress in STATUS."""
    if not _lock.acquire(blocking=False):
        return {"status": "busy"}
    def go():
        STATUS.update(running=True, message=f"{name}…")
        try:
            con = db.connect()
            out = fn(con, lambda m: STATUS.update(message=m))
            con.commit(); con.close()
            STATUS.update(message=out.pop("_message", "Done"), result=out)
        except BookReportError as e:
            STATUS.update(message=str(e))
        except Exception as e:
            STATUS.update(message=f"{name} stopped: {type(e).__name__}: {e}")
        finally:
            STATUS["running"] = False
            _lock.release()
    threading.Thread(target=go, daemon=True).start()
    return {"status": "started"}

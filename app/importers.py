"""Report readers, the KDP Payments importer, the per-title importer and matching."""
import csv, io, re, hashlib, json, difflib
from urllib.parse import urlparse, parse_qs
import openpyxl

# ---------------------------------------------------------------- helpers

def sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def num(v):
    if v is None or v == "":
        return None
    if isinstance(v, (int, float)):
        return float(v)
    s = str(v).strip().replace(",", "").replace("$", "")
    if s.startswith("(") and s.endswith(")"):
        s = "-" + s[1:-1]
    try:
        return float(s)
    except ValueError:
        return None


def s(v):
    if v is None:
        return ""
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def norm_title(t: str) -> str:
    """Normalise a title for matching: lowercase, drop series tags and punctuation."""
    t = (t or "").lower()
    t = re.sub(r"\((?:[^)]*\bbook\b[^)]*|[^)]*\bseries\b[^)]*)\)", " ", t)  # (X Series Book 1)
    t = re.sub(r"\[[^\]]*\]", " ", t)
    t = t.replace("&", " and ")
    t = re.sub(r"[^a-z0-9 ]+", " ", t)
    t = re.sub(r"^(the|a|an) ", "", t.strip())
    return re.sub(r"\s+", " ", t).strip()


def norm_id(v: str) -> str:
    return re.sub(r"[^A-Za-z0-9]", "", v or "").upper()


def read_table(data: bytes, filename: str):
    """Return list of sheets: [{name, rows:[[...]]}]."""
    name = filename.lower()
    if name.endswith((".csv", ".tsv", ".txt")):
        text = data.decode("utf-8-sig", errors="replace")
        dialect = csv.excel_tab if name.endswith(".tsv") or text.count("\t") > text.count(",") else csv.excel
        return [{"name": "Sheet1", "rows": [r for r in csv.reader(io.StringIO(text), dialect)]}]
    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    sheets = []
    for ws in wb.worksheets:
        rws = [list(r) for r in ws.iter_rows(values_only=True)]
        rws = [r for r in rws if any(c not in (None, "") for c in r)]
        if rws:
            sheets.append({"name": ws.title, "rows": rws})
    return sheets


def find_header(rows):
    """Index of the first row with 3+ non-empty text cells."""
    for i, r in enumerate(rows[:30]):
        if sum(1 for c in r if isinstance(c, str) and c.strip()) >= 3:
            return i
    return 0

# ---------------------------------------------------------------- store links

def parse_link(url: str) -> dict:
    """Pull vendor + identifier out of a store URL."""
    out = {"url": url.strip()}
    try:
        u = urlparse(url.strip())
    except ValueError:
        return out
    host = (u.netloc or "").lower()
    path = u.path
    q = parse_qs(u.query)
    if "amazon." in host or "amzn." in host:
        out["vendor"] = "Amazon KDP"
        m = re.search(r"/(?:dp|gp/product|gp/aw/d|product|d)/([A-Z0-9]{10})", path, re.I)
        if m:
            asin = m.group(1).upper()
            if asin.isdigit() or (asin[:9].isdigit() and asin[9] in "0123456789X"):
                out["isbn"] = asin  # ISBN-10 used as ASIN for print
            out["asin"] = asin
        out["marketplace"] = "Amazon." + host.split("amazon.", 1)[-1] if "amazon." in host else None
    elif "audible." in host:
        out["vendor"] = "Audible / ACX"
        m = re.search(r"/([A-Z0-9]{10})(?:[/?]|$)", path)
        if m:
            out["asin"] = m.group(1)
    elif "play.google." in host or "books.google." in host:
        out["vendor"] = "Google Play Books"
        if q.get("id"):
            out["store_id"] = q["id"][0]
    elif "books2read." in host or "draft2digital." in host:
        out["vendor"] = "Draft2Digital"
        m = re.search(r"/(?:u|b)/([A-Za-z0-9]+)", path)
        if m:
            out["store_id"] = m.group(1)
    elif "apple.com" in host:
        out["vendor"] = "Apple Books"
        m = re.search(r"id(\d+)", path)
        if m:
            out["store_id"] = m.group(1)
    elif "kobo." in host:
        out["vendor"] = "Kobo"
        out["store_id"] = path.rstrip("/").split("/")[-1]
    elif "barnesandnoble." in host:
        out["vendor"] = "Barnes & Noble"
        m = re.search(r"/(\d{13})", path) or re.search(r"ean=(\d{13})", u.query)
        if m:
            out["isbn"] = m.group(1)
        m2 = re.search(r"/(\d{10})(?:[/?]|$)", path)
        if m2:
            out["store_id"] = m2.group(1)
    elif "dreame." in host:
        out["vendor"] = "Dreame"
        m = re.search(r"(\d{4,})", path)
        if m:
            out["store_id"] = m.group(1)
    elif "novelsnack" in host:
        out["vendor"] = "NovelSnack"
        m = re.search(r"(\d{3,})", path)
        if m:
            out["store_id"] = m.group(1)
    m = re.search(r"97[89]\d{10}", url)
    if m and not out.get("isbn"):
        out["isbn"] = m.group(0)
    return out

# ---------------------------------------------------------------- KDP Payments

KDP_PAYMENTS_SIGNATURE = {"sales period - start date", "payment number", "accrued royalty", "payout amount"}


def is_kdp_payments(sheets):
    for sh in sheets:
        h = {s(c).lower() for c in sh["rows"][find_header(sh["rows"])]}
        if KDP_PAYMENTS_SIGNATURE <= h:
            return True
    return False


def import_kdp_payments(con, import_id, sheets):
    """Header rows = one payment per marketplace; following rows = detail lines by income source."""
    sh = next(sh for sh in sheets
              if KDP_PAYMENTS_SIGNATURE <= {s(c).lower() for c in sh["rows"][find_header(sh["rows"])]})
    hi = find_header(sh["rows"])
    data = sh["rows"][hi + 1:]
    payments, cur = [], None
    for r in data:
        r = list(r) + [None] * (16 - len(r))
        if s(r[0]):  # payment header
            fx = num(r[12])
            cur = {"marketplace": s(r[2]), "payment_number": s(r[3]), "period_start": s(r[0])[:10],
                   "period_end": s(r[1])[:10], "payment_date": s(r[5])[:10], "method": s(r[6]),
                   "currency": s(r[7]), "accrued": num(r[8]), "tax_withheld": num(r[9]),
                   "net": num(r[10]), "fx_rate": fx, "payout_currency": s(r[13]),
                   "payout_amount": num(r[14]), "status": s(r[15]), "lines": []}
            payments.append(cur)
        elif cur is not None and (s(r[11]) or num(r[10]) is not None):
            cur["lines"].append({"period": s(r[4]), "currency": s(r[7]), "accrued": num(r[8]),
                                 "tax_withheld": num(r[9]), "net": num(r[10]), "source": s(r[11]) or "Other"})

    # latest known FX per currency, used to estimate payments still "pending info from bank"
    latest_fx = {}
    for p in sorted(payments, key=lambda p: p["payment_date"]):
        if p["currency"] != "USD" and p["fx_rate"]:
            latest_fx[p["currency"]] = p["fx_rate"]
    prior = con.execute("SELECT currency, fx_rate FROM payments WHERE fx_rate IS NOT NULL AND fx_estimated=0 "
                        "ORDER BY payment_date").fetchall()
    for c, f in prior:
        latest_fx.setdefault(c, f)

    n = 0
    for p in payments:
        est = 0
        if p["currency"] == "USD":
            rate = 1.0
        elif p["fx_rate"]:
            rate = p["fx_rate"]
        else:
            rate = latest_fx.get(p["currency"])
            est = 1
        if p["payout_currency"] == "USD" and p["payout_amount"] is not None and not est:
            usd = p["payout_amount"]
        else:
            usd = round(p["net"] * rate, 2) if (rate and p["net"] is not None) else None
        # Skip duplicates already imported from another file (same payment number + marketplace + date)
        dup = con.execute("SELECT id FROM payments WHERE vendor='Amazon KDP' AND payment_number=? AND marketplace=? "
                          "AND payment_date=? AND period_start=?",
                          (p["payment_number"], p["marketplace"], p["payment_date"], p["period_start"])).fetchone()
        if dup:
            continue
        cur_ = con.execute(
            "INSERT INTO payments(import_id,vendor,marketplace,payment_number,period_start,period_end,payment_date,"
            "method,currency,accrued,tax_withheld,net,fx_rate,fx_estimated,payout_currency,payout_amount,usd,status) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (import_id, "Amazon KDP", p["marketplace"], p["payment_number"], p["period_start"], p["period_end"],
             p["payment_date"], p["method"], p["currency"], p["accrued"], p["tax_withheld"], p["net"],
             rate if p["currency"] != "USD" else None, est, p["payout_currency"],
             p["payout_amount"], usd, p["status"]))
        pid = cur_.lastrowid
        for ln in p["lines"]:
            lusd = round(ln["net"] * rate, 2) if (rate and ln["net"] is not None) else None
            con.execute("INSERT INTO payment_lines(payment_id,period,currency,accrued,tax_withheld,net,source,usd) "
                        "VALUES(?,?,?,?,?,?,?,?)",
                        (pid, ln["period"], ln["currency"], ln["accrued"], ln["tax_withheld"], ln["net"],
                         ln["source"], lusd))
        n += 1
    return n

# ---------------------------------------------------------------- per-title importer

MAP_FIELDS = ["title", "identifier", "format", "marketplace", "period", "units", "kenp", "royalty", "currency"]

GUESS = {
    "title": ["title", "book title", "product title", "name"],
    "identifier": ["asin", "asin/isbn", "isbn", "ean", "product id", "book id", "d2d id", "identifier", "sku"],
    "format": ["format", "transaction type", "type", "product type"],
    "marketplace": ["marketplace", "store", "retailer", "country", "channel"],
    "period": ["royalty date", "date", "sales date", "period", "month", "sale date", "transaction date"],
    "units": ["net units sold", "units sold", "units", "quantity", "qty", "net units"],
    "kenp": ["kenp read", "kindle edition normalized pages (kenp) read", "kenp", "pages read"],
    "royalty": ["royalty", "royalties", "earnings", "net earnings", "author earnings", "amount", "revenue",
                "your earnings", "net royalty"],
    "currency": ["currency", "royalty currency"],
}


def guess_mapping(headers):
    low = [s(h).lower() for h in headers]
    m = {}
    for f, cands in GUESS.items():
        for c in cands:
            if c in low:
                m[f] = headers[low.index(c)]
                break
        else:
            for i, h in enumerate(low):
                if any(c in h for c in cands):
                    m[f] = headers[i]
                    break
    return m


def match_row(con, title, identifier, vendor=None):
    """Matching cascade. Returns (book_id, edition_id, method) or (None, None, None)."""
    ident = norm_id(identifier)
    if ident:
        r = con.execute("SELECT l.edition_id, e.book_id FROM listings l JOIN editions e ON e.id=l.edition_id "
                        "WHERE UPPER(REPLACE(REPLACE(l.asin,'-',''),' ',''))=? "
                        "OR UPPER(REPLACE(REPLACE(l.isbn,'-',''),' ',''))=? "
                        "OR UPPER(REPLACE(REPLACE(l.store_id,'-',''),' ',''))=? LIMIT 1",
                        (ident, ident, ident)).fetchone()
        if r:
            return r["book_id"], r["edition_id"], "identifier"
        r = con.execute("SELECT edition_id FROM isbns WHERE REPLACE(isbn,'-','')=? AND edition_id IS NOT NULL",
                        (ident,)).fetchone()
        if r:
            b = con.execute("SELECT book_id FROM editions WHERE id=?", (r[0],)).fetchone()
            return b[0], r[0], "isbn register"
        r = con.execute("SELECT book_id, edition_id FROM aliases WHERE alias_norm=? AND alias_type='identifier'",
                        (ident,)).fetchone()
        if r:
            return r["book_id"], r["edition_id"], "alias"
    nt = norm_title(title)
    if nt:
        r = con.execute("SELECT book_id, edition_id FROM aliases WHERE alias_norm=? AND alias_type='title'",
                        (nt,)).fetchone()
        if r:
            return r["book_id"], r["edition_id"], "alias"
        for b in con.execute("SELECT id, title FROM books"):
            if norm_title(b["title"]) == nt:
                return b["id"], None, "title"
    return None, None, None


def suggest(con, title, limit=3):
    nt = norm_title(title)
    if not nt:
        return []
    cands = []
    for b in con.execute("SELECT b.id, b.title, p.name pen FROM books b LEFT JOIN pen_names p ON p.id=b.pen_name_id"):
        score = difflib.SequenceMatcher(None, nt, norm_title(b["title"])).ratio()
        bt = norm_title(b["title"])
        if bt and (bt in nt or nt in bt):
            score = max(score, 0.9)
        if score >= 0.55:
            cands.append({"book_id": b["id"], "title": b["title"], "pen": b["pen"], "score": round(score, 2)})
    return sorted(cands, key=lambda c: -c["score"])[:limit]


def guess_format(fmt_text, ident):
    f = (fmt_text or "").lower()
    if "paperback" in f or "print" in f:
        return "Paperback"
    if "hardcover" in f:
        return "Hardcover"
    if "audio" in f or "virtual voice" in f:
        return "Virtual Voice" if "virtual" in f else "Audiobook"
    if "kenp" in f or "kindle" in f or "ebook" in f or "e-book" in f:
        return "eBook"
    if ident and norm_id(ident).startswith("B0"):
        return "eBook"
    if ident and norm_id(ident).isdigit():
        return "Paperback"
    return fmt_text or None


def import_titles(con, import_id, vendor, sheet_rows, mapping, fx_rates):
    """Import per-title rows using a column mapping {field: header}."""
    hi = find_header(sheet_rows)
    headers = [s(h) for h in sheet_rows[hi]]
    idx = {f: headers.index(h) for f, h in mapping.items() if h in headers}
    n = matched = 0
    for r in sheet_rows[hi + 1:]:
        get = lambda f: r[idx[f]] if f in idx and idx[f] < len(r) else None
        title, ident = s(get("title")), s(get("identifier"))
        roy = num(get("royalty"))
        if not title and not ident:
            continue
        if title.lower().startswith(("total", "grand total")):
            continue
        cur = s(get("currency")).upper() or "USD"
        rate = 1.0 if cur == "USD" else fx_rates.get(cur)
        period = get("period")
        period = period.strftime("%Y-%m-%d") if hasattr(period, "strftime") else s(period)
        b, e, method = match_row(con, title, ident, vendor)
        con.execute(
            "INSERT INTO royalty_lines(import_id,vendor,period,marketplace,book_id,edition_id,raw_title,raw_identifier,"
            "format,units,kenp,royalty,currency,fx_rate,royalty_usd,match_status,match_method) "
            "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (import_id, vendor, period, s(get("marketplace")), b, e, title, ident,
             guess_format(s(get("format")), ident), num(get("units")), num(get("kenp")), roy, cur, rate,
             round(roy * rate, 4) if (roy is not None and rate) else None,
             "matched" if b else "unmatched", method))
        n += 1
        matched += 1 if b else 0
    return n, matched


def save_alias(con, book_id, edition_id, alias, kind, vendor=None):
    a_norm = norm_id(alias) if kind == "identifier" else norm_title(alias)
    if not a_norm:
        return
    con.execute("INSERT INTO aliases(book_id,edition_id,alias,alias_norm,alias_type,vendor) VALUES(?,?,?,?,?,?) "
                "ON CONFLICT(alias_norm, alias_type) DO UPDATE SET book_id=excluded.book_id, "
                "edition_id=COALESCE(excluded.edition_id, aliases.edition_id)",
                (book_id, edition_id, alias, a_norm, kind, vendor))


def rematch_unmatched(con):
    n = 0
    for r in con.execute("SELECT id, raw_title, raw_identifier, vendor FROM royalty_lines "
                         "WHERE match_status='unmatched'").fetchall():
        b, e, m = match_row(con, r["raw_title"], r["raw_identifier"], r["vendor"])
        if b:
            con.execute("UPDATE royalty_lines SET book_id=?, edition_id=?, match_status='matched', match_method=? "
                        "WHERE id=?", (b, e, m, r["id"]))
            n += 1
    return n


def recompute_superseded(con, import_id=None):
    """Book Report is the source of truth for per-book earnings on any platform + month it covers.
    Rows from uploaded files / pastes for the same platform + month are set aside (kept, not counted),
    so the same sales can never be counted twice. Returns how many rows of `import_id` were set aside."""
    con.execute("UPDATE royalty_lines SET superseded=0 WHERE COALESCE(superseded,0)!=0")
    con.execute("""UPDATE royalty_lines SET superseded=1
                   WHERE COALESCE(source,'')!='bookreport' AND EXISTS (
                     SELECT 1 FROM royalty_lines b WHERE b.source='bookreport' AND b.vendor=royalty_lines.vendor
                     AND substr(b.period,1,7)=substr(royalty_lines.period,1,7))""")
    if import_id is None:
        return 0
    return con.execute("SELECT COUNT(*) FROM royalty_lines WHERE import_id=? AND superseded=1", (import_id,)).fetchone()[0]


# ---------------------------------------------------------------- ratings & ranks (pasted from Book Report)

MARKET_RE = re.compile(r"\b(Amazon\.(?:com\.au|com\.br|com\.mx|co\.uk|co\.jp|com|ca|de|fr|it|es|nl|in|se|pl))\b")
RANK_RE = re.compile(r"#\s*([\d,]+)\s+in\s+(Audible Books & Originals|Kindle Store|Kindle eBooks|Books|Audible|(?:[A-Za-z][A-Za-z &]*?\s)?(?:Store|Books))", re.I)
RATING_RE = re.compile(r"\b([1-5](?:\.\d)?)\s*[★☆✩✭⭐\s]*\(\s*([\d,]+)\s*\)")
NO_RATING_RE = re.compile(r"No ratings", re.I)


MAIN_STORES = {"kindle store", "books", "audible books & originals", "audible", "kindle ebooks", "free kindle store"}
NOISE_RE = re.compile(r"^(edit layout|customize|update|book|rank|ranks|rating|ratings|marketplace|categories|history|"
                      r"subcategories|top subcategory|show more|show less|more|less|\d+ more)$", re.I)


def parse_ratings(text):
    """Parse text copied from Book Report's 'Ranks and Ratings' list.

    Works line by line: each book = title lines, then its main rank, rating and marketplace, followed by
    any subcategory ranks ("#6,219 in Two-Hour Romance Short Reads"). Subcategory ranks that appear before
    the next title belong to the book above them."""
    text = (text or "").replace("\u00a0", " ")
    text = re.sub(r"[▲▼△▽↑↓▴▾]", " ", text)
    parts = [re.sub(r"\s+", " ", x).strip() for x in re.split(r"[\n\t]+", text)]
    parts = [x for x in parts if x and not NOISE_RE.match(x)]
    out, cur, title_buf = [], None, []

    def finish():
        nonlocal cur
        if cur and cur["title"] and (cur["rank"] or cur["rating"] is not None or cur["no_rating"] or cur["subs"]):
            subs = sorted(cur["subs"], key=lambda x: x[0])
            cur["sub_rank"], cur["sub_category"] = (subs[0] if subs else (None, None))
            cur["subcategories"] = [{"rank": r, "category": c} for r, c in subs]
            for k in ("subs", "no_rating"):
                cur.pop(k)
            out.append(cur)
        cur = None

    for x in parts:
        mk = MARKET_RE.search(x)
        rks = list(RANK_RE.finditer(x)) or list(re.finditer(r"#\s*([\d,]+)\s+in\s+(.+?)(?=\s*#|$)", x))
        rt = RATING_RE.search(x)
        nor = NO_RATING_RE.search(x)
        is_data = bool(mk or rks or rt or nor)
        if not is_data:
            # a title line: if the current book already has its data, this starts the next book
            if cur and (cur["rank"] or cur["rating"] is not None or cur["no_rating"] or cur["market_seen"]):
                finish()
            title_buf.append(x)
            continue
        if title_buf:  # data after title lines -> new book
            if cur:
                finish()
            cur = {"title": " ".join(title_buf), "marketplace": "Amazon.com", "rank": None, "store": None,
                   "rating": None, "count": 0, "subs": [], "no_rating": False, "market_seen": False}
            title_buf = []
        if not cur:
            continue
        for m in rks:
            n, cat = int(m.group(1).replace(",", "")), m.group(2).strip(" .")
            if cat.lower() in MAIN_STORES and not cur["rank"]:
                cur["rank"], cur["store"] = n, cat
            elif cat.lower() in MAIN_STORES:
                continue
            else:
                cur["subs"].append((n, cat))
        if rt:
            cur["rating"], cur["count"] = float(rt.group(1)), int(rt.group(2).replace(",", ""))
        if nor:
            cur["no_rating"] = True
        if mk:
            cur["marketplace"], cur["market_seen"] = mk.group(1), True
    finish()
    for r in out:
        r.pop("market_seen", None)
    return out


def match_long_title(con, title):
    """Amazon titles carry the subtitle/series; try the full title, then the part before ':' / '(' / ' - '."""
    b, e, m = match_row(con, title, "")
    if b:
        return b, m
    for sep in (":", "(", " - ", " – ", "["):
        if sep in title:
            b, e, m = match_row(con, title.split(sep)[0], "")
            if b:
                return b, "title (short)"
    best = suggest(con, title, 1)
    if best and best[0]["score"] >= 0.92:
        return best[0]["book_id"], "fuzzy"
    return None, None

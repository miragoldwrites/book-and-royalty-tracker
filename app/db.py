"""SQLite database: schema, connection, ID generation, backups."""
import sqlite3, os, shutil, datetime, glob
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent.parent
# Data lives OUTSIDE the app folder (like Manuscript Editor), so git pull / re-downloading never touches it.
# Not in Documents: iCloud syncing a live SQLite database can corrupt it.
DATA_DIR = Path(os.environ.get("BOOKTRACKER_DATA") or Path.home() / "BookTracker Data").expanduser()
DB_PATH = DATA_DIR / "booktracker.db"


def _adopt_old_data():
    """First run after the move: copy data/ from inside the app folder (v1 zip) — copies only, never deletes."""
    old = APP_DIR / "data"
    if DB_PATH.exists() or not (old / "booktracker.db").exists() or old.resolve() == DATA_DIR.resolve():
        return
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    for item in old.iterdir():
        dest = DATA_DIR / item.name
        if not dest.exists():
            (shutil.copytree if item.is_dir() else shutil.copy2)(item, dest)


_adopt_old_data()

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT);

CREATE TABLE IF NOT EXISTS pen_names (
  id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE, genres TEXT, notes TEXT);

CREATE TABLE IF NOT EXISTS series (
  id TEXT PRIMARY KEY, pen_name_id TEXT REFERENCES pen_names(id),
  title TEXT NOT NULL, planned_count INTEGER, status TEXT DEFAULT 'Planned', notes TEXT);

CREATE TABLE IF NOT EXISTS books (
  id TEXT PRIMARY KEY, pen_name_id TEXT REFERENCES pen_names(id),
  series_id TEXT REFERENCES series(id), series_position REAL,
  title TEXT NOT NULL, subtitle TEXT, genre TEXT, subgenre TEXT,
  word_count INTEGER, status TEXT DEFAULT 'Idea', blurb TEXT, notes TEXT,
  cover_path TEXT, cover_url TEXT, created_at TEXT DEFAULT CURRENT_TIMESTAMP);

CREATE TABLE IF NOT EXISTS tags (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, kind TEXT NOT NULL, UNIQUE(name, kind));
CREATE TABLE IF NOT EXISTS book_tags (
  book_id TEXT REFERENCES books(id) ON DELETE CASCADE,
  tag_id INTEGER REFERENCES tags(id) ON DELETE CASCADE, PRIMARY KEY(book_id, tag_id));

CREATE TABLE IF NOT EXISTS editions (
  id TEXT PRIMARY KEY, book_id TEXT REFERENCES books(id) ON DELETE CASCADE,
  format TEXT NOT NULL, language TEXT DEFAULT 'EN', title_override TEXT,
  publish_date TEXT, price REAL, currency TEXT DEFAULT 'USD', status TEXT DEFAULT 'Not started');

CREATE TABLE IF NOT EXISTS listings (
  id INTEGER PRIMARY KEY, edition_id TEXT REFERENCES editions(id) ON DELETE CASCADE,
  vendor TEXT NOT NULL, asin TEXT, isbn TEXT, store_id TEXT, url TEXT,
  marketplace TEXT, live_date TEXT, status TEXT DEFAULT 'Live', last_checked TEXT, notes TEXT);

CREATE TABLE IF NOT EXISTS aliases (
  id INTEGER PRIMARY KEY, book_id TEXT REFERENCES books(id) ON DELETE CASCADE,
  edition_id TEXT REFERENCES editions(id) ON DELETE CASCADE,
  alias TEXT NOT NULL, alias_norm TEXT NOT NULL, alias_type TEXT, vendor TEXT,
  UNIQUE(alias_norm, alias_type));

CREATE TABLE IF NOT EXISTS production_steps (
  id INTEGER PRIMARY KEY, book_id TEXT REFERENCES books(id) ON DELETE CASCADE,
  step TEXT NOT NULL, sort INTEGER, status TEXT DEFAULT 'Not started',
  done_date TEXT, done_by TEXT, file_ref TEXT, notes TEXT);

CREATE TABLE IF NOT EXISTS isbns (
  isbn TEXT PRIMARY KEY, block_name TEXT, purchased_date TEXT,
  edition_id TEXT REFERENCES editions(id) ON DELETE SET NULL, notes TEXT);

CREATE TABLE IF NOT EXISTS subscriptions (
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, vendor TEXT, amount REAL NOT NULL,
  currency TEXT DEFAULT 'USD', cycle TEXT DEFAULT 'monthly', start_date TEXT,
  next_renewal TEXT, category TEXT, pen_name_id TEXT, active INTEGER DEFAULT 1, notes TEXT);

CREATE TABLE IF NOT EXISTS expenses (
  id INTEGER PRIMARY KEY, date TEXT NOT NULL, amount REAL NOT NULL, currency TEXT DEFAULT 'USD',
  amount_usd REAL, vendor TEXT, description TEXT, category TEXT,
  level TEXT DEFAULT 'business', book_id TEXT REFERENCES books(id) ON DELETE SET NULL,
  series_id TEXT REFERENCES series(id) ON DELETE SET NULL, pen_name_id TEXT,
  receipt_path TEXT, subscription_id INTEGER REFERENCES subscriptions(id) ON DELETE SET NULL,
  UNIQUE(subscription_id, date));

CREATE TABLE IF NOT EXISTS imports (
  id INTEGER PRIMARY KEY, filename TEXT, sha256 TEXT UNIQUE, kind TEXT, vendor TEXT,
  imported_at TEXT DEFAULT CURRENT_TIMESTAMP, rows INTEGER);

CREATE TABLE IF NOT EXISTS import_mappings (vendor TEXT PRIMARY KEY, mapping TEXT);

-- Account-level payments (e.g. KDP Payments report): money actually received
CREATE TABLE IF NOT EXISTS payments (
  id INTEGER PRIMARY KEY, import_id INTEGER REFERENCES imports(id) ON DELETE CASCADE,
  vendor TEXT, marketplace TEXT, payment_number TEXT, period_start TEXT, period_end TEXT,
  payment_date TEXT, method TEXT, currency TEXT, accrued REAL, tax_withheld REAL, net REAL,
  fx_rate REAL, fx_estimated INTEGER DEFAULT 0, payout_currency TEXT, payout_amount REAL,
  usd REAL, status TEXT);
CREATE TABLE IF NOT EXISTS payment_lines (
  id INTEGER PRIMARY KEY, payment_id INTEGER REFERENCES payments(id) ON DELETE CASCADE,
  period TEXT, currency TEXT, accrued REAL, tax_withheld REAL, net REAL, source TEXT, usd REAL);

-- Per-title royalty rows (matched to books/editions)
CREATE TABLE IF NOT EXISTS royalty_lines (
  id INTEGER PRIMARY KEY, import_id INTEGER REFERENCES imports(id) ON DELETE CASCADE,
  vendor TEXT, period TEXT, marketplace TEXT,
  book_id TEXT REFERENCES books(id) ON DELETE SET NULL,
  edition_id TEXT REFERENCES editions(id) ON DELETE SET NULL,
  raw_title TEXT, raw_identifier TEXT, format TEXT, units REAL, kenp REAL,
  royalty REAL, currency TEXT, fx_rate REAL, royalty_usd REAL,
  match_status TEXT DEFAULT 'unmatched', match_method TEXT);

-- Ratings & ranks snapshots (pasted from Book Report's list)
CREATE TABLE IF NOT EXISTS ratings (
  id INTEGER PRIMARY KEY, book_id TEXT REFERENCES books(id) ON DELETE CASCADE, raw_title TEXT,
  marketplace TEXT, store TEXT, rank INTEGER, rating REAL, rating_count INTEGER, captured_at TEXT,
  UNIQUE(raw_title, marketplace, captured_at));

CREATE INDEX IF NOT EXISTS ix_listings_asin ON listings(asin);
CREATE INDEX IF NOT EXISTS ix_listings_isbn ON listings(isbn);
CREATE INDEX IF NOT EXISTS ix_listings_store ON listings(store_id);
CREATE INDEX IF NOT EXISTS ix_roy_status ON royalty_lines(match_status);
CREATE INDEX IF NOT EXISTS ix_roy_book ON royalty_lines(book_id);
"""

DEFAULT_STEPS = [
    "Outline / series bible", "Manuscript generated", "Developmental edit", "Line edit",
    "Steam pass", "Copyedit", "Proofread", "Cover: eBook", "Cover: print wrap",
    "Cover: audio", "Formatted: EPUB", "Formatted: print interior", "Metadata ready",
]

DEFAULT_EXPENSE_CATEGORIES = [
    "Advertising", "Contract labor (editing, covers, narration)", "Software & subscriptions",
    "AI tools & API usage", "ISBNs & registrations", "Education & courses", "Memberships & dues",
    "Office supplies", "Equipment", "Website & hosting", "Printing & author copies",
    "Postage & shipping", "Travel & conferences", "Bank & payment fees", "Other",
]

FORMAT_CODES = {
    "eBook": "EB", "Paperback": "PB", "Hardcover": "HC", "Large Print": "LP",
    "Virtual Voice": "VV", "Audiobook": "AB", "Serial": "SR",
}

VENDORS = ["Amazon KDP", "Virtual Voice", "Draft2Digital", "Google Play Books", "NovelSnack",
           "Eglobal", "Dreame", "Apple Books", "Kobo", "Barnes & Noble", "Audible / ACX", "Other"]


def connect():
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(DB_PATH)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    return con


MIGRATIONS = [
    "ALTER TABLE royalty_lines ADD COLUMN raw_author TEXT",
    "ALTER TABLE royalty_lines ADD COLUMN raw_series TEXT",
    "ALTER TABLE royalty_lines ADD COLUMN raw_series_number REAL",
    "ALTER TABLE royalty_lines ADD COLUMN source TEXT",
    "ALTER TABLE royalty_lines ADD COLUMN borrows REAL",
    # 1 = set aside because Book Report already covers this platform + month (kept, never counted)
    "ALTER TABLE royalty_lines ADD COLUMN superseded INTEGER DEFAULT 0",
    "ALTER TABLE ratings ADD COLUMN sub_rank INTEGER",
    "ALTER TABLE ratings ADD COLUMN sub_category TEXT",
    "ALTER TABLE ratings ADD COLUMN subcategories TEXT",
    "ALTER TABLE books ADD COLUMN tagline TEXT",
    "ALTER TABLE series ADD COLUMN tagline TEXT",
    "ALTER TABLE series ADD COLUMN blurb TEXT",
    "ALTER TABLE series ADD COLUMN content_warning TEXT",
    "ALTER TABLE series ADD COLUMN content_warning_short TEXT",
    # Publishing metadata (newline-separated lists)
    "ALTER TABLE books ADD COLUMN short_description TEXT",
    "ALTER TABLE books ADD COLUMN amazon_keywords TEXT",
    "ALTER TABLE books ADD COLUMN amazon_categories TEXT",
    "ALTER TABLE books ADD COLUMN d2d_categories TEXT",
    "ALTER TABLE books ADD COLUMN d2d_bisac TEXT",
    "ALTER TABLE books ADD COLUMN google_categories TEXT",
    "ALTER TABLE books ADD COLUMN google_bisac TEXT",
]


def inherit_pen_names(con):
    """A book in a series with no pen name of its own uses the series' pen name."""
    return con.execute("UPDATE books SET pen_name_id=(SELECT s.pen_name_id FROM series s WHERE s.id=books.series_id) "
                       "WHERE pen_name_id IS NULL AND series_id IN (SELECT id FROM series WHERE pen_name_id IS NOT NULL)").rowcount


def init():
    con = connect()
    con.executescript(SCHEMA)
    for m in MIGRATIONS:
        try:
            con.execute(m)
        except sqlite3.OperationalError:
            pass  # column already exists
    con.execute("CREATE INDEX IF NOT EXISTS ix_roy_source ON royalty_lines(source, period)")
    # Book Report sends "Not set" for books with no series; earlier versions created a real series from it
    junk = [r[0] for r in con.execute("SELECT id FROM series WHERE LOWER(TRIM(title)) IN ('not set','none','n/a','-','no series')")]
    for sid in junk:
        con.execute("UPDATE books SET series_id=NULL, series_position=NULL WHERE series_id=?", (sid,))
        con.execute("DELETE FROM series WHERE id=?", (sid,))
    inherit_pen_names(con)
    # Every total reads this view, so rows set aside never count
    con.execute("CREATE VIEW IF NOT EXISTS royalty_active AS SELECT * FROM royalty_lines WHERE COALESCE(superseded,0)=0")
    con.commit()
    con.close()


def rows(con, sql, args=()):
    return [dict(r) for r in con.execute(sql, args).fetchall()]


def row(con, sql, args=()):
    r = con.execute(sql, args).fetchone()
    return dict(r) if r else None


def get_setting(con, key, default=None):
    r = con.execute("SELECT value FROM settings WHERE key=?", (key,)).fetchone()
    return r[0] if r else default


def set_setting(con, key, value):
    con.execute("INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (key, value))


def next_id(con, table, prefix, width=4):
    """Next sequential ID like BK-0001. IDs are never reused (tracked in settings)."""
    key = f"seq_{table}"
    cur = int(get_setting(con, key, "0"))
    # also respect any existing IDs (e.g. after manual import)
    for (rid,) in con.execute(f"SELECT id FROM {table}"):
        try:
            n = int(str(rid).split("-")[1])
            cur = max(cur, n)
        except (IndexError, ValueError):
            pass
    cur += 1
    set_setting(con, key, str(cur))
    return f"{prefix}-{cur:0{width}d}"


def backup():
    """Copy the database to the BookVault _Backups folder (or ./backups). Keeps 30 copies."""
    if not DB_PATH.exists():
        return None
    con = connect()
    vault = get_setting(con, "vault_path")
    con.close()
    dest_dir = Path(vault).expanduser() / "_Backups" if vault else DATA_DIR / "backups"
    try:
        dest_dir.mkdir(parents=True, exist_ok=True)
        stamp = datetime.date.today().isoformat()
        dest = dest_dir / f"booktracker-{stamp}.db"
        src = sqlite3.connect(DB_PATH)
        dst = sqlite3.connect(dest)
        src.backup(dst)
        src.close(); dst.close()
        old = sorted(glob.glob(str(dest_dir / "booktracker-*.db")))
        for f in old[:-30]:
            os.remove(f)
        return str(dest)
    except OSError:
        return None

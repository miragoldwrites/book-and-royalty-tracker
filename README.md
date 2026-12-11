# Book & Royalty Tracker

**by [Mira Gold's Writing Forge™](https://miragoldswritingforge.com)**

A free, local app for indie authors that keeps every book in one place: manuscripts and production steps, editions and store listings, royalty reports from every vendor, expenses, and a year-end tax summary. It runs on your own computer, in your browser. Your books, numbers and API keys never leave your machine.

Made for authors who publish a lot of books across many pen names, series and stores, and are tired of juggling royalty spreadsheets.

---

## What it does

- **One record per book.** Title, tagline, blurb, pen name, series and position, genre, subgenre, tropes, themes, keywords, heat level, cover, production checklist, notes.
- **IDs that stay put.** Pen names get `PN-XX`, series `SER-0001`, books `BK-0001`, and each edition its own ID (`BK-0001-EB` for the ebook, `-PB` paperback, `-HC` hardcover, `-VV` Virtual Voice, `-SR` serial, plus a language suffix such as `-DE` for translations).
- **Library view.** Filter by pen name, series, standalone, genre, subgenre, trope, theme, keyword, status, format or language, and switch between a table and a cover grid.
- **Store listings.** ASIN, ISBN, store ID and link for every edition. Paste a store URL and it fills in the IDs.
- **Royalty imports:**
  - **Amazon KDP Payments reports** import automatically, covering every marketplace, income type and exchange rate.
  - **Per-title reports from any vendor** (Draft2Digital, Google Play Books, Kobo and others): confirm the columns once and the mapping is saved for that vendor.
  - **Paste import** for sites with no download button: copy the income page and paste it in.
  - **Book Report sync** (optional), if you use Book Report.
- **Unmatched queue.** When a report mentions a title or ID the tracker doesn't know, you link it to a book once and it's remembered for every future report.
- **Expenses and subscriptions.** Costs per book, per series or for the whole business, with receipts. Subscriptions log their own renewals.
- **Taxes.** A yearly summary of income by vendor, marketplace and income type, tax withheld, expenses by category and net, with a CSV export for your accountant.
- **ISBN register.** The ISBNs you own, which edition each one is assigned to, and how many you have left.
- **Optional AI help.** ✨ Suggest genre, tropes, themes, heat and seven KDP keywords from a blurb, and categories for expenses. Works with free local models or your own API key. Suggestions only fill in the form; nothing saves until you click Save.

---

## Download the app (easiest)

No Python, no Terminal. Download, install, and open it like any other app.

| Your computer | Download |
|---|---|
| **Mac with Apple Silicon** (M1, M2, M3, M4; most Macs from 2020 on) | [⬇ Download for Mac (Apple Silicon)](https://github.com/miragoldwrites/book-and-royalty-tracker/releases/latest/download/BookRoyaltyTracker-mac-apple-silicon.dmg) |
| **Mac with Intel** (older Macs) | [⬇ Download for Mac (Intel)](https://github.com/miragoldwrites/book-and-royalty-tracker/releases/latest/download/BookRoyaltyTracker-mac-intel.dmg) |
| **Windows 10 or 11** | [⬇ Download for Windows](https://github.com/miragoldwrites/book-and-royalty-tracker/releases/latest/download/BookRoyaltyTracker-windows-setup.exe) |

Not sure which Mac you have? Click the Apple menu → **About This Mac**. "Chip: Apple M…" means Apple Silicon. "Processor: … Intel" means Intel. All versions are also on the [Releases page](https://github.com/miragoldwrites/book-and-royalty-tracker/releases/latest).

**Mac:** open the downloaded `.dmg` and drag **Book and Royalty Tracker** into **Applications**. The first time you open it, macOS says it can't verify the app, because the app isn't signed by Apple yet. Click **Done**, then open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway** next to Book and Royalty Tracker. Confirm, and it opens. You only have to do this once.

**Windows:** run the downloaded installer. If Windows shows "Windows protected your PC," click **More info → Run anyway**. It installs for your user only (no admin password needed) and adds the app to the Start menu.

The app opens in its own window. Your books, keys and settings are stored in the same data folder as the source version, so you can switch between them anytime. When a new version is out, the app shows a banner with a link to the new download.

Prefer to run it from the source code (or want automatic updates through Git)? Follow the steps below instead.

## Run from source

### What you need

- A **Mac** or a **Windows PC** (Linux works too, using the Mac steps)
- **Python 3.11 or newer.** Check by opening Terminal (Mac) or Command Prompt (Windows) and typing `python3 --version` (Mac) or `py --version` (Windows). If you don't have it, install it from [python.org](https://www.python.org/downloads/). **On Windows, tick "Add python.exe to PATH" on the first screen of the installer.**
- **Git** (recommended, so you get updates). Macs prompt you to install it the first time you type `git` in Terminal. On Windows, install it from [git-scm.com](https://git-scm.com/download/win) and accept the default options.

### Install on a Mac

Open **Terminal** and paste these lines one at a time:

```bash
cd ~
git clone https://github.com/miragoldwrites/book-and-royalty-tracker.git BookTracker
cd BookTracker
bash start.sh
```

The first start sets itself up, which takes about a minute. Then the tracker opens in your browser at **http://localhost:8795**. Leave the Terminal window open while you work. Closing it stops the app.

**No Git?** Click the green **Code** button on this page → **Download ZIP**, unzip it, move the folder to your home folder, rename it `BookTracker`, then open Terminal and run `cd ~/BookTracker` and `bash start.sh`. You won't get automatic updates this way. To update, download the ZIP again. Your data isn't stored in the app folder, so replacing the folder is safe.

### Install on Windows

Open **Command Prompt** (press the Windows key, type `cmd`, press Enter) and paste these lines one at a time:

```bat
cd %USERPROFILE%
git clone https://github.com/miragoldwrites/book-and-royalty-tracker.git BookTracker
cd BookTracker
start.bat
```

The first start sets itself up, which takes about a minute, then opens the app in your browser at **http://localhost:8795**. Leave the black Command Prompt window open while you work. Closing it stops the app.

**No Git?** Click the green **Code** button on this page → **Download ZIP**, unzip it, move the folder to your user folder, rename it `BookTracker`, and double-click **`start.bat`** inside it.

If Windows shows "Windows protected your PC" the first time, click **More info → Run anyway**. You only have to do this once.

### Start it again later

**Mac:** double-click **`Book Tracker.command`** in the BookTracker folder. It checks for updates, then opens the app.

The first time, macOS may say it can't verify the file. Right-click it → **Open** → **Open**. You only have to do this once.

**Windows:** double-click **`start.bat`** in the app folder. It checks for updates, then opens the app.

### Restart after an update

When a newer version is out, the app shows a small banner saying so. If you installed with Git, restarting gets it. If you installed from a ZIP, the banner links to the new download.


1. In the Terminal (Mac) or Command Prompt (Windows) window, press **Ctrl+C** (on Windows, type `Y` and press Enter when it asks to terminate)
2. Run `bash start.sh` (Mac) or `start.bat` (Windows)
3. Refresh the browser tab

---

## Try it with the example files

The `examples/` folder has made-up data so you can see how everything works before you load your own books.

1. **Load a catalog:** go to **Import → 3 · Bulk-load your catalog** and choose `examples/catalog-example.csv`. It creates two pen names, a series, three books, four editions and their store listings.
2. **Import a royalty report:** go to **Import → 1 · Upload a royalty or payment report**, choose `examples/royalty-report-example.csv`, and pick a vendor. The tracker guesses which column is which (title, ASIN/ISBN, period, units, KENP, royalty, currency). Check its guesses and confirm.
3. **Clear the unmatched queue:** the report includes a title the catalog doesn't have. Open **Unmatched** to link it to a book, click **+ Create new book from this**, or ignore it.
4. Open **The Lighthouse Keeper's Bargain** to see its editions, listings and earnings together.

When you're ready for your own books, click **Download template** under **Import → 3 · Bulk-load your catalog** and fill it in, or add books one at a time.

To start fresh after trying the examples, stop the app, delete the `~/BookTracker Data` folder, and start it again.

---

## AI models (optional)

Go to **Settings → AI models**. Everything works without AI. If you want suggestions, these options are free:

- A small local model in **LM Studio** or **Ollama** (runs on your computer; nothing is sent anywhere)
- **Google Gemini's** free tier
- **NVIDIA's** free developer tier
- **Groq's** free tier
- **OpenRouter** models marked free

You can also use a paid key from Anthropic, OpenAI, xAI, Google and others. Keys are stored in `keys.json` in your data folder, never in the database and never in Git.

If you also use [Manuscript Editor](https://github.com/miragoldwrites/manuscript-editor), **Copy keys & local server from Manuscript Editor** brings over the keys you've already set up.

## Book Report sync (optional)

1. In Book Report, go to **Settings → API** and create a key. The read-only "View all data" permission is enough.
2. In the tracker, go to **Settings → Book Report connection**, paste the key, and click **Connect**.
3. Click **Sync full history** once. After that it stays current while the app is open, or you can click **⟳ Sync Book Report** in the sidebar.
4. Go to **Unmatched** and click **Create & link all from Book Report** to create your pen names, series, books, editions and ASIN listings in one go.

Each sync replaces the months it covers, so revised numbers (late KENP, refunds) update in place instead of doubling. For taxes, KDP Payments reports stay the record of money received.

---

## Your data

- Everything lives in **`~/BookTracker Data`** (in your home folder), outside the app folder, so updating or reinstalling the app never touches it: the database, `keys.json`, covers, receipts and backups.
- It's kept out of Documents on purpose: iCloud syncing a live database can corrupt it.
- In **Settings**, point the tracker at the folder where you keep your book files (it calls this your BookVault). A dated backup of the database is copied to `_Backups` inside it every time the app starts, and the last 30 are kept.
- To store the data somewhere else, set `BOOKTRACKER_DATA=/path/to/folder` before running `start.sh`.

## Running it by hand (if the launchers don't suit you)

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows   (Mac/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python -m uvicorn app.main:app --host 127.0.0.1 --port 8795
```

Then open http://localhost:8795.

## What's inside

```
app/main.py         the API
app/db.py           database (SQLite) and backups
app/importers.py    KDP, per-title and paste imports, title matching
app/bookreport.py   Book Report sync
app/ai.py           local and cloud model calls
app/cloud.py        cloud providers (bring your own key)
VERSION             this copy's version (the update banner compares it with GitHub)
desktop.py          the downloadable desktop app (opens the app in its own window)
packaging/          Windows installer script; .github/workflows builds the .dmg and installer
static/             the interface (plain HTML/CSS/JS, no build step)
examples/           made-up sample data
```

---

## Support

This app is free and provided **as-is**. Free support isn't offered. Read [SUPPORT.md](SUPPORT.md) before asking for help. Found a bug or have an idea? Open an issue using the **Bug report** or **Feature suggestion** form.

Paid setup help and custom work are coming. **[Join the waitlist](https://docs.google.com/forms/d/e/1FAIpQLSe0BeJKkPScyZjW1PbiUOdLPovWKEu0GcTd0Ocv1k4HovOaEQ/viewform)** to hear when they open.

## How it was built

Designed by **Mira Gold**, an author with 200+ published books and the founder of [Mira Gold's Writing Forge™](https://miragoldswritingforge.com), to run her own catalog. She designed the system; the code was written with AI.

## License

[GNU AGPL-3.0](LICENSE). You're free to use, study, change and share it. If you distribute a changed version, or run one for other people over a network, you must share your changes under the same license.

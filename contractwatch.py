#!/usr/bin/env python3
"""contractwatch: track contract end dates and notice deadlines from a CSV. Stdlib only, local SQLite, no network."""
import argparse, csv, html, os, re, sqlite3, sys
from datetime import date, datetime, timedelta

__version__ = "0.1.9"
AR = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")
MAX_BYTES = 20_000_000
MAX_ROWS = 100_000
FIELDS = ("name", "party", "end_date", "notice_days", "value", "note")
MONTHS = {m: i + 1 for i, m in enumerate("jan feb mar apr may jun jul aug sep oct nov dec".split())}


class UserError(Exception):
    pass


def parse_date(s, mdy=False):
    """Return a date or None. Accepts 2027-01-31, 31/01/2027, 31-1-27, 31 Jan 2027, Arabic digits.
    Slash dates are day first unless mdy is set."""
    s = str(s).translate(AR).strip()[:40]
    if not s:
        return None
    m = re.fullmatch(r"(\d{4})[-/.](\d{1,2})[-/.](\d{1,2})", s)
    if m:
        y, mo, d = map(int, m.groups())
    else:
        m = re.fullmatch(r"(\d{1,2})[-/.](\d{1,2})[-/.](\d{2}|\d{4})", s)
        if m:
            a, b, y = m.groups()
            d, mo = (int(b), int(a)) if mdy else (int(a), int(b))
            y = int(y)
            y += 2000 if y < 100 else 0
        else:
            m = re.fullmatch(r"(\d{1,2})\s+([A-Za-z]{3})[A-Za-z]*\.?,?\s+(\d{4})", s)
            if not m or m.group(2).lower() not in MONTHS:
                return None
            d, mo, y = int(m.group(1)), MONTHS[m.group(2).lower()], int(m.group(3))
    try:
        return date(y, mo, d)
    except ValueError:
        return None


def connect(path):
    db = sqlite3.connect(path)
    db.execute("""CREATE TABLE IF NOT EXISTS contracts(id INTEGER PRIMARY KEY, name TEXT, party TEXT, end_date TEXT,
                  notice_days INTEGER, value TEXT, note TEXT, UNIQUE(name, party, end_date))""")
    return db


def clip(s, n=200):
    s = "" if s is None else s
    s = re.sub(r"\s+", " ", str(s)).strip()
    return s if len(s) <= n else s[:n] + "..."


def safe_cell(v):
    v = str(v)
    return "'" + v if v and v[0] in "=+-@\t\r" and not re.fullmatch(r"[+-]?\d+(\.\d+)?", v) else v


def _open_out(path, encoding="utf-8-sig"):
    """Open an output file without following a symlink swapped in after the guard (no-op where unsupported)."""
    flags = os.O_WRONLY | os.O_CREAT   # no O_TRUNC yet: check the file we really opened first
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(path, flags, 0o666)
    try:
        if os.fstat(fd).st_nlink > 1:
            raise UserError(f"{clip(path)}: the file has other hard links (it may be another file of yours); refusing to overwrite it")
        os.ftruncate(fd, 0)
    except BaseException:
        os.close(fd)
        raise
    return os.fdopen(fd, "w", newline="", encoding=encoding)


def refuse_overwrite(out_path, input_paths):
    """Refuse to write out_path when it is an input file, a hard link to one, or any symlink."""
    for inp in input_paths:
        if os.path.normcase(os.path.realpath(out_path)) == os.path.normcase(os.path.realpath(inp)):
            raise UserError(f"the output file {clip(out_path)} is your input file {clip(inp)}; choose a different output folder so nothing is overwritten")
        try:
            if os.path.samefile(out_path, inp):
                raise UserError(f"the output file {clip(out_path)} is your input file {clip(inp)} (hard link); choose a different output folder")
        except OSError:
            pass
    if os.path.islink(out_path):
        raise UserError(f"{clip(out_path)}: a symlink already exists there; refusing to write through it")
    try:
        if os.stat(out_path).st_nlink > 1:
            raise UserError(f"{clip(out_path)}: the file has other hard links (it may be another file of yours); refusing to overwrite it")
    except FileNotFoundError:
        pass


_FOLD = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ئ": "ي", "ؤ": "و", "ة": "ه", "ی": "ي", "ک": "ك"})


def ckey(s):
    """Comparison key for a name or party: case, spacing, diacritics and hamza/ya/ta marbuta variants fold together."""
    import unicodedata
    s = unicodedata.normalize("NFKC", str(s or "")).translate(_FOLD).casefold()
    s = re.sub(r"[\u064b-\u065f\u0670\u0640]", "", s)
    return re.sub(r"\s+", " ", s).strip()


def days(s):
    """argparse type: whole days, 0 to 36500."""
    try:
        n = int(s)
    except ValueError:
        raise argparse.ArgumentTypeError(f"not a number of days: {clip(s, 30)}")
    if not 0 <= n <= 36500:
        raise argparse.ArgumentTypeError("days must be between 0 and 36500")
    return n


def do_import(a):
    if os.path.getsize(a.csv) > MAX_BYTES:
        raise UserError("file too large")
    # every file this command may write is checked against the database and the input before anything is opened
    cp = os.path.join(os.path.dirname(os.path.abspath(a.db)), "conflicts.csv")
    refuse_overwrite(cp, [a.csv, a.db])
    db = connect(a.db)
    # contracts already stored before this run: a new end date for one of them is a renewal or a changed
    # date, which needs a human look, not a second record that would also show up in the due report
    known = {}
    for n_, p_, e_, nd_, v_, no_ in db.execute("SELECT name, party, end_date, notice_days, value, note FROM contracts"):
        known.setdefault((ckey(n_), ckey(p_)), []).append((e_, nd_, v_, no_))
    added = dup = 0
    bad = []
    conflicts = []
    with open(a.csv, encoding="utf-8-sig", newline="") as f:
        rd = csv.DictReader(f)
        names = [h for h in (rd.fieldnames or []) if h]
        repeated = sorted({h for h in names if names.count(h) > 1})
        if repeated:
            raise UserError(f"the column name \"{clip(repeated[0], 80)}\" appears more than once; rename one so no data is lost")
        cols = {k: (getattr(a, k + "_col") or k) for k in FIELDS}
        for need in ("name", "end_date"):
            if cols[need] not in (rd.fieldnames or []):
                raise UserError(f"column '{clip(cols[need], 60)}' not found; use --{need.replace('_', '-')}-col. Found: {clip(', '.join(rd.fieldnames or []), 200)}")
        for n, r in enumerate(rd, start=2):
            if n > MAX_ROWS:
                raise UserError("too many rows")
            g = lambda k, w=200: clip(r.get(cols[k]), w)  # short rows give None: treat as empty
            d = parse_date(g("end_date", 40), a.mdy)
            nm = g("name")
            if not nm or not d:
                bad.append((n, "no name" if not nm else f"unreadable date '{g('end_date', 40)}'"))
                continue
            raw_nd = str(r.get(cols["notice_days"]) or "").translate(AR).strip()
            if not raw_nd:
                nd = a.default_notice
            else:
                try:
                    nd = int(raw_nd)
                except ValueError:
                    bad.append((n, f"unreadable notice days '{clip(raw_nd, 30)}'"))
                    continue
                if not 0 <= nd <= 3650:
                    bad.append((n, f"notice days {nd} outside the accepted range 0-3650"))
                    continue
            val, note = g("value", 60), g("note", 300)
            # a contract is (name, party, end_date): a different end date is a distinct contract,
            # an amendment is the same name+party+end_date with changed details
            prev = db.execute("SELECT notice_days,value,note FROM contracts WHERE name=? AND party=? AND end_date=?",
                              (nm, g("party"), d.isoformat())).fetchone()
            if prev:
                if tuple(prev) == (nd, val, note):
                    dup += 1
                else:
                    conflicts.append((n, nm, g("party"), d.isoformat(), prev[0], prev[1], prev[2], d.isoformat(), nd, val, note))
                continue
            if (ckey(nm), ckey(g("party"))) in known and not a.accept_new_end_dates:
                old = max(known[(ckey(nm), ckey(g("party")))], key=lambda x: str(x[0]))
                conflicts.append((n, nm, g("party"), old[0], old[1], old[2], old[3], d.isoformat(), nd, val, note))
                continue
            db.execute("INSERT INTO contracts(name,party,end_date,notice_days,value,note) VALUES(?,?,?,?,?,?)",
                       (nm, g("party"), d.isoformat(), nd, val, note))
            added += 1
    db.commit()
    if conflicts:
        with _open_out(cp) as f:
            w = csv.writer(f)
            w.writerow(["line", "name", "party", "stored_end_date", "stored_notice_days", "stored_value", "stored_note",
                        "new_end_date", "new_notice_days", "new_value", "new_note"])
            for c in conflicts:
                w.writerow([safe_cell(x) for x in c])
    print(f"Imported {added}, duplicates skipped {dup}, rows skipped (bad data) {len(bad)}.")
    if not conflicts and os.path.exists(cp):
        print(f"Note: no conflicts in this import. {cp} is left over from an earlier import and does not describe this one.")
    if conflicts:
        print(f"{len(conflicts)} possible amendment(s) or changed end date(s) NOT imported: a contract with the same name and party is already stored with other details or another end date. "
              "Review conflicts.csv next to the database. If a row is a real renewal, import again with --accept-new-end-dates.")
    for n, why in bad[:20]:
        print(f"  line {n}: {why}")
    return 0


def rows_due(db, today, within, expired_days=30):
    out = []
    corrupt = 0
    try:
        horizon = today + timedelta(days=within)
    except OverflowError:
        horizon = date.max  # --today near the end of the calendar: everything ahead is within range
    for i, name, party, e, nd, val, note in db.execute(
            "SELECT id,name,party,end_date,notice_days,value,note FROM contracts ORDER BY end_date,name"):
        # every stored value is untrusted: a damaged database must be skipped and counted, never crash the run
        try:
            end = date.fromisoformat(e)
            nd = int(nd)
            if not 0 <= nd <= 3650:
                raise ValueError("notice days out of range")
            notice = end - timedelta(days=nd)
            days_to_notice = (notice - today).days
            expired_for = (today - end).days
        except (ValueError, TypeError, OverflowError):
            corrupt += 1
            continue
        name, party, val, note = (str(x).replace("\x00", "") if x is not None else "" for x in (name, party, val, note))
        if end < today:
            if expired_for > expired_days:
                continue
            st = "expired"
        elif notice < today:
            st = "notice_passed"  # end still ahead but the notice window already closed
        elif notice <= horizon:
            st = "notice_soon"
        elif end <= horizon:
            st = "ends_soon"
        else:
            continue
        out.append({"status": st, "name": name, "party": party, "end_date": e, "notice_deadline": notice.isoformat(),
                    "days_to_notice": days_to_notice, "value": val, "note": note})
    order = {"notice_passed": 0, "notice_soon": 1, "ends_soon": 2, "expired": 3}
    return sorted(out, key=lambda r: (order[r["status"]], r["notice_deadline"])), corrupt


def do_due(a):
    today = parse_date(a.today) if a.today else date.today()
    if not today:
        raise UserError("--today must be a date like 2027-01-31")
    rows, corrupt = rows_due(connect(a.db), today, a.within, a.expired_days)
    if corrupt:
        print(f"Warning: {corrupt} stored row(s) have an unreadable end date or notice days and were skipped; check the database.")
    os.makedirs(a.out, exist_ok=True)
    cols = ["status", "name", "party", "end_date", "notice_deadline", "days_to_notice", "value", "note"]
    due_csv = os.path.join(a.out, "due.csv")
    due_html = os.path.join(a.out, "due.html")
    refuse_overwrite(due_csv, [a.db])
    refuse_overwrite(due_html, [a.db])
    with _open_out(due_csv) as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] if c == "days_to_notice" else (r[c] if a.raw else safe_cell(r[c])) for c in cols])
    label = {"notice_passed": "Notice window already closed", "notice_soon": "Notice deadline soon",
             "ends_soon": "Ends soon", "expired": "Expired"}
    tr = "".join(f"<tr class='{r['status']}'><td>{label[r['status']]}</td><td>{html.escape(r['name'])}</td>"
                 f"<td>{html.escape(r['party'])}</td><td>{r['end_date']}</td><td>{r['notice_deadline']}</td>"
                 f"<td>{r['days_to_notice']}</td><td>{html.escape(r['value'])}</td><td>{html.escape(r['note'])}</td></tr>" for r in rows)
    marker = os.path.abspath(a.db) + ".lastrun"
    stale_warn = ""
    if a.stale_days:
        try:
            with open(marker, encoding="utf-8") as mf:
                prev_run = parse_date(mf.read().strip())
        except (OSError, ValueError, UnicodeDecodeError):
            prev_run = None  # missing or corrupt marker: treat as no previous run
        if prev_run and (today - prev_run).days > a.stale_days:
            stale_warn = f"Last check was {(today - prev_run).days} days ago; a scheduled run may have been missed."
            print("Warning:", stale_warn)
    page = (f"<!doctype html><meta charset=utf-8><title>Contracts due</title><style>body{{font:15px sans-serif;margin:2em}}"
            f"table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:4px 8px;text-align:start}}"
            f".notice_passed{{background:#fdd}}.notice_soon{{background:#ffe9b8}}.expired{{color:#777}}</style>"
            f"<h1>Contracts due within {a.within} days of {today}</h1>"
            + (f"<p><strong>Warning: {html.escape(stale_warn)}</strong></p>" if stale_warn else "")
            + f"<table><tr><th>Status<th>Contract<th>Party<th>Ends"
              f"<th>Notice deadline<th>Days to notice<th>Value<th>Notes</tr>{tr}</table>")
    with _open_out(due_html, encoding="utf-8") as f:
        f.write(page)
    refuse_overwrite(marker, [a.db])
    with _open_out(marker, encoding="utf-8") as mf:
        mf.write(today.isoformat() + "\n")
    counts = {}
    for r in rows:
        counts[r["status"]] = counts.get(r["status"], 0) + 1
    print(f"{len(rows)} contracts need attention as of {today}: " + (", ".join(f"{k} {v}" for k, v in sorted(counts.items())) or "none"))
    print(f"Wrote {a.out}/due.csv and due.html")
    return 0


def main(argv=None):
    p = argparse.ArgumentParser(prog="contractwatch", description="Track contract end dates and notice deadlines.")
    p.add_argument("--version", action="version", version=__version__)
    sp = p.add_subparsers(dest="cmd", required=True)
    i = sp.add_parser("import", help="load a CSV into the local database")
    i.add_argument("csv")
    i.add_argument("--db", default="contracts.db")
    for k in FIELDS:
        i.add_argument(f"--{k.replace('_', '-')}-col")
    i.add_argument("--default-notice", type=int, default=30, help="notice days when the file has none")
    i.add_argument("--mdy", action="store_true", help="read 01/02/2027 as month first")
    i.add_argument("--accept-new-end-dates", action="store_true",
                   help="import a row whose name and party are already stored but whose end date is new (a renewal); default is to hold it back for review")
    d = sp.add_parser("due", help="list what needs action")
    d.add_argument("--db", default="contracts.db")
    d.add_argument("--within", type=days, default=60)
    d.add_argument("--expired-days", type=days, default=30, help="show contracts that ended this many days ago or less")
    d.add_argument("--today")
    d.add_argument("--out", default="out")
    d.add_argument("--raw", action="store_true", help="no apostrophe guard on CSV cells")
    d.add_argument("--stale-days", type=days, default=2, help="warn when the previous check is older than this many days (0 disables)")
    a = p.parse_args(argv)
    try:
        return do_import(a) if a.cmd == "import" else do_due(a)
    except (UserError, OSError, csv.Error, sqlite3.Error) as e:
        print("Error:", clip(e, 300), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

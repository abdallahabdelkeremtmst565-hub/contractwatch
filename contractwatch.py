#!/usr/bin/env python3
"""contractwatch: track contract end dates and notice deadlines from a CSV. Stdlib only, local SQLite, no network."""
import argparse, csv, html, os, re, sqlite3, sys
from datetime import date, datetime, timedelta

__version__ = "0.1.2"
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
    db = connect(a.db)
    added = dup = 0
    bad = []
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
            try:
                nd = int(str(r.get(cols["notice_days"]) or a.default_notice).translate(AR))
            except ValueError:
                nd = a.default_notice
            cur = db.execute("INSERT OR IGNORE INTO contracts(name,party,end_date,notice_days,value,note) VALUES(?,?,?,?,?,?)",
                             (nm, g("party"), d.isoformat(), max(0, min(nd, 3650)), g("value", 60), g("note", 300)))
            added += cur.rowcount
            dup += 1 - cur.rowcount
    db.commit()
    print(f"Imported {added}, duplicates skipped {dup}, rows skipped (no name or unreadable date) {len(bad)}.")
    for n, why in bad[:20]:
        print(f"  line {n}: {why}")
    return 0


def rows_due(db, today, within, expired_days=30):
    out = []
    for i, name, party, e, nd, val, note in db.execute(
            "SELECT id,name,party,end_date,notice_days,value,note FROM contracts ORDER BY end_date,name"):
        end = date.fromisoformat(e)
        notice = end - timedelta(days=nd)
        if end < today:
            if (today - end).days > expired_days:
                continue
            st = "expired"
        elif notice < today:
            st = "notice_passed"  # end still ahead but the notice window already closed
        elif notice <= today + timedelta(days=within):
            st = "notice_soon"
        elif end <= today + timedelta(days=within):
            st = "ends_soon"
        else:
            continue
        out.append({"status": st, "name": name, "party": party, "end_date": e, "notice_deadline": notice.isoformat(),
                    "days_to_notice": (notice - today).days, "value": val, "note": note})
    order = {"notice_passed": 0, "notice_soon": 1, "ends_soon": 2, "expired": 3}
    return sorted(out, key=lambda r: (order[r["status"]], r["notice_deadline"]))


def do_due(a):
    today = parse_date(a.today) if a.today else date.today()
    if not today:
        raise UserError("--today must be a date like 2027-01-31")
    rows = rows_due(connect(a.db), today, a.within, a.expired_days)
    os.makedirs(a.out, exist_ok=True)
    cols = ["status", "name", "party", "end_date", "notice_deadline", "days_to_notice", "value", "note"]
    with open(os.path.join(a.out, "due.csv"), "w", encoding="utf-8-sig", newline="") as f:
        w = csv.writer(f)
        w.writerow(cols)
        for r in rows:
            w.writerow([r[c] if c == "days_to_notice" else (r[c] if a.raw else safe_cell(r[c])) for c in cols])
    label = {"notice_passed": "Notice window already closed", "notice_soon": "Notice deadline soon",
             "ends_soon": "Ends soon", "expired": "Expired"}
    tr = "".join(f"<tr class='{r['status']}'><td>{label[r['status']]}</td><td>{html.escape(r['name'])}</td>"
                 f"<td>{html.escape(r['party'])}</td><td>{r['end_date']}</td><td>{r['notice_deadline']}</td>"
                 f"<td>{r['days_to_notice']}</td><td>{html.escape(r['value'])}</td></tr>" for r in rows)
    page = (f"<!doctype html><meta charset=utf-8><title>Contracts due</title><style>body{{font:15px sans-serif;margin:2em}}"
            f"table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:4px 8px;text-align:start}}"
            f".notice_passed{{background:#fdd}}.notice_soon{{background:#ffe9b8}}.expired{{color:#777}}</style>"
            f"<h1>Contracts due within {a.within} days of {today}</h1><table><tr><th>Status<th>Contract<th>Party<th>Ends"
            f"<th>Notice deadline<th>Days to notice<th>Value</tr>{tr}</table>")
    with open(os.path.join(a.out, "due.html"), "w", encoding="utf-8") as f:
        f.write(page)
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
    d = sp.add_parser("due", help="list what needs action")
    d.add_argument("--db", default="contracts.db")
    d.add_argument("--within", type=days, default=60)
    d.add_argument("--expired-days", type=days, default=30, help="show contracts that ended this many days ago or less")
    d.add_argument("--today")
    d.add_argument("--out", default="out")
    d.add_argument("--raw", action="store_true", help="no apostrophe guard on CSV cells")
    a = p.parse_args(argv)
    try:
        return do_import(a) if a.cmd == "import" else do_due(a)
    except (UserError, OSError, csv.Error, sqlite3.Error) as e:
        print("Error:", clip(e, 300), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())

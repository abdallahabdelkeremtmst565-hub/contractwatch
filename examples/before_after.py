"""Repeatable before/after on the invented sample (seeded ids: Contract 001 to 025 have a notice deadline in the next 60 days).
BEFORE: what a spreadsheet filter does: reads only ISO-looking dates and flags contracts that END within 60 days.
AFTER: contractwatch (all five date styles, notice deadlines). Run: python3 examples/before_after.py"""
import os, re, sys, tempfile
from datetime import date, timedelta
here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(here, ".."))
import contractwatch as cw, csv
today = date(2027, 1, 15)
truth = {f"Contract {i:03d}" for i in range(1, 26)}
with open(os.path.join(here, "contracts_sample.csv"), encoding="utf-8") as f:
    rows = list(csv.DictReader(f))
before = set()
for r in rows:
    if re.fullmatch(r"\d{4}-\d\d-\d\d", r["end_date"]):
        e = date.fromisoformat(r["end_date"])
        if today <= e <= today + timedelta(days=60):
            before.add(r["name"])
d = tempfile.mkdtemp(); p = os.path.join(d, "c.db")
cw.main(["import", os.path.join(here, "contracts_sample.csv"), "--db", p])
db = cw.connect(p)
after = {r["name"] for r in cw.rows_due(db, today, 60)[0] if r["status"] in ("notice_soon", "notice_passed")}
def score(x):
    return f"found {len(x & truth)}/25, false alarms {len(x - truth)}"
print("BEFORE (ISO-only, end date within 60 days):", score(before))
print("AFTER  (contractwatch, notice deadline):    ", score(after))

"""Regenerates examples/contracts_sample.csv: 200 invented contracts, five date styles, 25 whose notice deadline
falls in the 60 days after 2027-01-15. Run: python3 examples/make_sample.py"""
import csv, os, random
from datetime import date, timedelta
random.seed(7)
today = date(2027, 1, 15)
AR = str.maketrans("0123456789", "٠١٢٣٤٥٦٧٨٩")
fm = [lambda d: d.isoformat(), lambda d: d.strftime("%d/%m/%Y"), lambda d: f"{d.day}-{d.month}-{d.year}",
      lambda d: d.strftime("%d %b %Y"), lambda d: d.strftime("%d/%m/%Y").translate(AR)]
rows = []
for i in range(200):
    if i < 25:
        end = today + timedelta(days=random.randint(5, 59) + 30)
        nd = 30
    else:
        end = today + timedelta(days=random.choice([-200, -90, 200, 300, 500, 700]) + random.randint(0, 40))
        nd = random.choice([30, 60, 90])
    rows.append([f"Contract {i+1:03d}", f"Vendor {chr(65 + i % 26)}", fm[i % 5](end), nd, 1000 + i * 10, ""])
here = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(here, "contracts_sample.csv"), "w", encoding="utf-8", newline="") as f:
    w = csv.writer(f)
    w.writerow(["name", "party", "end_date", "notice_days", "value", "note"])
    w.writerows(rows)

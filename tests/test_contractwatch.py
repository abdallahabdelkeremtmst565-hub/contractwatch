import csv, os, subprocess, sys, tempfile, unittest
from datetime import date
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import contractwatch as cw

ROOT = os.path.join(os.path.dirname(__file__), "..")


def rd(path):
    with open(path, encoding="utf-8-sig") as f:
        return list(csv.DictReader(f))


def slurp(path, enc="utf-8"):
    with open(path, encoding=enc) as f:
        return f.read()


def tmp(text):
    d = tempfile.mkdtemp(); p = os.path.join(d, "c.csv")
    with open(p, "w", encoding="utf-8") as f:
        f.write(text)
    return d, p


def run(d, p, today="2027-01-15", *extra):
    db = os.path.join(d, "c.db")
    assert cw.main(["import", p, "--db", db, *extra]) == 0
    assert cw.main(["due", "--db", db, "--today", today, "--out", os.path.join(d, "o")]) == 0
    return rd(os.path.join(d, "o", "due.csv"))


class Dates(unittest.TestCase):
    def test_formats(self):
        for s in ["2027-01-31", "31/01/2027", "31-1-27", "31 Jan 2027", "٣١/٠١/٢٠٢٧", "31.01.2027", "31 January 2027"]:
            self.assertEqual(cw.parse_date(s), date(2027, 1, 31), s)

    def test_day_first_default_and_mdy(self):
        self.assertEqual(cw.parse_date("03/04/2027"), date(2027, 4, 3))
        self.assertEqual(cw.parse_date("03/04/2027", mdy=True), date(2027, 3, 4))

    def test_bad(self):
        for s in ["", "31/02/2027", "soon", "2027-13-01", "99/99/9999", "x" * 500]:
            self.assertIsNone(cw.parse_date(s), s)


class Flow(unittest.TestCase):
    def test_notice_window(self):
        d, p = tmp("name,party,end_date,notice_days\nA,x,2027-03-01,30\nB,x,2027-02-05,30\nC,x,2027-06-01,30\nD,x,2027-01-10,30\n")
        rows = {r["name"]: r["status"] for r in run(d, p)}
        self.assertEqual(rows["A"], "notice_soon")      # notice deadline 2027-01-30
        self.assertEqual(rows["B"], "notice_passed")    # notice deadline 2027-01-06, ends in future
        self.assertNotIn("C", rows)
        self.assertEqual(rows["D"], "expired")

    def test_old_expired_hidden(self):
        d, p = tmp("name,end_date\nA,2026-01-01\n")
        self.assertEqual(run(d, p), [])

    def test_duplicates_skipped(self):
        d, p = tmp("name,party,end_date\nA,x,2027-03-01\nA,x,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db]); cw.main(["import", p, "--db", db])
        c = cw.connect(db)
        self.assertEqual(c.execute("select count(*) from contracts").fetchone()[0], 1)
        c.close()

    def test_bad_rows_reported_not_fatal(self):
        d, p = tmp("name,end_date\nA,2027-03-01\nB,later\n,2027-03-01\n")
        self.assertEqual(len(run(d, p)), 1)

    def test_formula_guard(self):
        d, p = tmp("name,end_date,note\n=HYPERLINK(1),2027-03-01,-1+1\n")
        r = run(d, p)[0]
        self.assertTrue(r["name"].startswith("'=")); self.assertTrue(r["note"].startswith("'-"))

    def test_empty_cells_not_prefixed(self):
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        self.assertEqual(run(d, p)[0]["party"], "")

    def test_html_escaped(self):
        d, p = tmp("name,end_date\n<script>alert(1)</script>,2027-03-01\n")
        run(d, p)
        h = slurp(os.path.join(d, "o", "due.html"))
        self.assertNotIn("<script>alert", h); self.assertIn("&lt;script&gt;", h)

    def test_missing_column_message(self):
        d, p = tmp("title,when\nA,2027-03-01\n")
        self.assertEqual(cw.main(["import", p, "--db", os.path.join(d, "x.db")]), 2)
        self.assertEqual(cw.main(["import", p, "--db", os.path.join(d, "x.db"), "--name-col", "title", "--end-date-col", "when"]), 0)

    def test_unreadable_today(self):
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        self.assertEqual(cw.main(["due", "--db", os.path.join(d, "n.db"), "--today", "zzz"]), 2)


class Fixes(unittest.TestCase):
    def test_huge_days_refused_cleanly(self):
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db"); cw.main(["import", p, "--db", db])
        for flag in ("--within", "--expired-days"):
            for v in ("99999999999", "-1", "x"):
                with self.assertRaises(SystemExit) as e:
                    cw.main(["due", "--db", db, flag, v])
                self.assertEqual(e.exception.code, 2)
        self.assertEqual(cw.main(["due", "--db", db, "--within", "36500", "--out", os.path.join(d, "o")]), 0)

    def test_short_rows_store_empty_not_none(self):
        d, p = tmp("name,party,end_date,notice_days,value,note\nA,x,2027-03-01\n")
        db = os.path.join(d, "c.db"); cw.main(["import", p, "--db", db])
        c = cw.connect(db)
        self.assertEqual(c.execute("select value,note,notice_days from contracts").fetchone(), ("", "", 30))
        c.close()

    def test_bad_row_reason(self):
        import io, contextlib
        d, p = tmp("name,end_date\n,2027-03-01\nB,later\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cw.main(["import", p, "--db", os.path.join(d, "c.db")])
        out = buf.getvalue()
        self.assertIn("line 2: no name", out); self.assertIn("line 3: unreadable date 'later'", out)

    def test_ci_actions_pinned(self):
        import re
        ci = slurp(os.path.join(ROOT, ".github", "workflows", "ci.yml"))
        uses = re.findall(r"uses:\s*(\S+)", ci)
        self.assertTrue(uses)
        for u in uses:
            self.assertRegex(u, r"@[0-9a-f]{40}$")


class DupHeader(unittest.TestCase):
    def test_duplicate_column_names_refused(self):
        d, p = tmp("name,end_date,end_date\nA,2027-03-01,2028-01-01\n")
        self.assertEqual(cw.main(["import", p, "--db", os.path.join(d, "c.db")]), 2)

    def test_blank_column_names_allowed(self):
        d, p = tmp("name,end_date,,\nA,2027-03-01,x,y\n")
        self.assertEqual(cw.main(["import", p, "--db", os.path.join(d, "c.db")]), 0)


class Sample(unittest.TestCase):
    def test_before_after_numbers(self):
        out = subprocess.run([sys.executable, os.path.join(ROOT, "examples", "before_after.py")], capture_output=True, text=True).stdout
        self.assertIn("found 4/25", out); self.assertIn("found 25/25, false alarms 0", out)

    def test_sample_output_matches(self):
        d = tempfile.mkdtemp(); db = os.path.join(d, "c.db")
        cw.main(["import", os.path.join(ROOT, "examples", "contracts_sample.csv"), "--db", db])
        cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", d])
        want = slurp(os.path.join(ROOT, "examples", "output", "due.csv"), "utf-8-sig")
        self.assertEqual(slurp(os.path.join(d, "due.csv"), "utf-8-sig"), want)


if __name__ == "__main__":
    unittest.main()

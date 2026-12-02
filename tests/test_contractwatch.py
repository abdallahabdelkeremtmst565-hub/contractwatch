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
        # family-standard pins (checkout v5.0.0 / setup-python v6.0.0)
        self.assertIn("actions/checkout@08c6903cd8c0fde910a37f88322edcfb5dd907a8", ci)
        self.assertIn("actions/setup-python@e797f83bcb11b83ae66e0230d6156d7c80228e7c", ci)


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


class V13(unittest.TestCase):
    def test_bad_notice_days_rejected_not_defaulted(self):
        d, p = tmp("name,end_date,notice_days\nA,2027-03-01,soon\nB,2027-03-01,99999\nC,2027-03-01,-5\nD,2027-03-01,45\n")
        db = os.path.join(d, "c.db")
        self.assertEqual(cw.main(["import", p, "--db", db]), 0)
        c = cw.connect(db)
        self.assertEqual(c.execute("select name,notice_days from contracts").fetchall(), [("D", 45)])
        c.close()

    def test_empty_notice_days_still_defaults(self):
        d, p = tmp("name,end_date,notice_days\nA,2027-03-01,\n")
        db = os.path.join(d, "c.db")
        self.assertEqual(cw.main(["import", p, "--db", db]), 0)
        c = cw.connect(db)
        self.assertEqual(c.execute("select notice_days from contracts").fetchone(), (30,))
        c.close()

    def test_amendment_flagged_not_duplicated(self):
        import io, contextlib
        d = tempfile.mkdtemp()
        p1 = os.path.join(d, "a.csv"); p2 = os.path.join(d, "b.csv")
        with open(p1, "w", encoding="utf-8") as f:
            f.write("name,party,end_date,note\nLease,ACME,2027-03-01,old rent\n")
        with open(p2, "w", encoding="utf-8") as f:
            f.write("name,party,end_date,note\nLease,ACME,2027-03-01,new rent\n")
        db = os.path.join(d, "c.db")
        self.assertEqual(cw.main(["import", p1, "--db", db]), 0)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cw.main(["import", p2, "--db", db]), 0)
        self.assertIn("possible amendment", buf.getvalue())
        c = cw.connect(db)
        self.assertEqual(c.execute("select count(*) from contracts").fetchone()[0], 1)
        self.assertEqual(c.execute("select note from contracts").fetchone(), ("old rent",))
        c.close()
        conf = rd(os.path.join(d, "conflicts.csv"))
        self.assertEqual(len(conf), 1)
        self.assertEqual(conf[0]["stored_note"], "old rent")
        self.assertEqual(conf[0]["new_note"], "new rent")

    def test_different_end_date_is_a_distinct_contract(self):
        # cyber: same contract listed for 2027 and 2028 in one file is two contracts, not an amendment
        d, p = tmp("name,party,end_date\nLease,ACME,2027-03-01\nLease,ACME,2028-03-01\n")
        db = os.path.join(d, "c.db")
        self.assertEqual(cw.main(["import", p, "--db", db]), 0)
        c = cw.connect(db)
        self.assertEqual(c.execute("select count(*) from contracts").fetchone()[0], 2)
        c.close()
        self.assertFalse(os.path.exists(os.path.join(d, "conflicts.csv")))

    def test_conflicts_csv_cells_guarded(self):
        d = tempfile.mkdtemp()
        p1 = os.path.join(d, "a.csv"); p2 = os.path.join(d, "b.csv")
        with open(p1, "w", encoding="utf-8") as f:
            f.write("name,party,end_date,note\n=1+1,ACME,2027-03-01,old\n")
        with open(p2, "w", encoding="utf-8") as f:
            f.write("name,party,end_date,note,value\n=1+1,ACME,2027-03-01,@note,+changed\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p1, "--db", db]); cw.main(["import", p2, "--db", db])
        conf = rd(os.path.join(d, "conflicts.csv"))[0]
        self.assertTrue(conf["name"].startswith("'="))
        self.assertTrue(conf["new_note"].startswith("'@"))
        self.assertTrue(conf["new_value"].startswith("'+"))

    def test_corrupt_db_row_skipped_not_fatal(self):
        import io, contextlib
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db])
        c = cw.connect(db)
        c.execute("INSERT INTO contracts(name,party,end_date,notice_days,value,note) VALUES('B','x','not-a-date',30,NULL,NULL)")
        c.commit(); c.close()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", os.path.join(d, "o")]), 0)
        self.assertIn("unreadable end date", buf.getvalue())
        rows = rd(os.path.join(d, "o", "due.csv"))
        self.assertEqual([r["name"] for r in rows], ["A"])

    def test_corrupt_notice_days_skipped_not_fatal(self):
        import io, contextlib
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db])
        c = cw.connect(db)
        c.execute("INSERT INTO contracts(name,party,end_date,notice_days) VALUES('B','x','2027-02-01',NULL)")
        c.execute("INSERT INTO contracts(name,party,end_date,notice_days) VALUES('C','x','2027-02-01','abc')")
        c.commit(); c.close()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", os.path.join(d, "o")]), 0)
        self.assertIn("2 stored row(s)", buf.getvalue())
        self.assertEqual([r["name"] for r in rd(os.path.join(d, "o", "due.csv"))], ["A"])

    def test_corrupt_marker_treated_as_no_previous_run(self):
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db])
        with open(db + ".lastrun", "w", encoding="utf-8") as f:
            f.write("garbage\xff not a date")
        self.assertEqual(cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", os.path.join(d, "o")]), 0)

    def test_html_shows_notes(self):
        d, p = tmp("name,end_date,note\nA,2027-03-01,renewal price went up\n")
        run(d, p)
        self.assertIn("renewal price went up", slurp(os.path.join(d, "o", "due.html")))

    def test_stale_run_warning(self):
        import io, contextlib
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db])
        cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", os.path.join(d, "o")])
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            cw.main(["due", "--db", db, "--today", "2027-01-20", "--out", os.path.join(d, "o")])
        self.assertIn("Last check was 5 days ago", buf.getvalue())
        buf2 = io.StringIO()
        with contextlib.redirect_stdout(buf2):
            cw.main(["due", "--db", db, "--today", "2027-01-25", "--out", os.path.join(d, "o"), "--stale-days", "0"])
        self.assertNotIn("Warning", buf2.getvalue())

    def test_symlink_output_refused(self):
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db])
        out = os.path.join(d, "o")
        os.makedirs(out)
        os.symlink(p, os.path.join(out, "due.csv"))
        self.assertEqual(cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", out]), 2)
        self.assertEqual(slurp(p), "name,end_date\nA,2027-03-01\n")

    def _due_with_rows(self, rows, today="2027-01-15"):
        import io, contextlib
        d, p = tmp("name,end_date\nA,2027-03-01\n")
        db = os.path.join(d, "c.db")
        cw.main(["import", p, "--db", db])
        c = cw.connect(db)
        for r in rows:
            c.execute("INSERT INTO contracts(name,party,end_date,notice_days,value,note) VALUES(?,?,?,?,?,?)", r)
        c.commit(); c.close()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rc = cw.main(["due", "--db", db, "--today", today, "--out", os.path.join(d, "o")])
        return rc, buf.getvalue(), [r["name"] for r in rd(os.path.join(d, "o", "due.csv"))]

    def test_huge_and_out_of_range_notice_days_skipped(self):
        rc, out, names = self._due_with_rows([
            ("B", "x", "2027-02-01", 10**15, "", ""), ("C", "x", "2027-02-01", -10**15, "", ""),
            ("D", "x", "2027-02-01", 3651, "", ""), ("E", "x", "2027-02-01", -1, "", "")])
        self.assertEqual(rc, 0)
        self.assertIn("4 stored row(s)", out)
        self.assertEqual(names, ["A"])

    def test_inf_notice_days_string_skipped(self):
        # a 5000-digit numeric string is read by SQLite as REAL inf; int(inf) raises OverflowError
        rc, out, names = self._due_with_rows([("B", "x", "2027-02-01", "9" * 5000, "", "")])
        self.assertEqual(rc, 0)
        self.assertIn("1 stored row(s)", out)
        self.assertEqual(names, ["A"])

    def test_date_min_overflow_skipped(self):
        rc, out, names = self._due_with_rows([("B", "x", "0001-01-05", 3650, "", "")])
        self.assertEqual(rc, 0)
        self.assertIn("1 stored row(s)", out)
        self.assertEqual(names, ["A"])

    def test_today_at_calendar_end_does_not_crash(self):
        rc, out, names = self._due_with_rows([("B", "x", "9999-12-30", 30, "", "")], today="9999-12-31")
        self.assertEqual(rc, 0)

    def test_null_text_and_non_text_values_do_not_crash(self):
        rc, out, names = self._due_with_rows([(None, None, "2027-02-01", 30, 12345, 6.5)])
        self.assertEqual(rc, 0)
        self.assertEqual(len(names), 2)

    def test_nul_byte_in_stored_text_stripped_not_fatal(self):
        rc, out, names = self._due_with_rows([("B\x00x", "p\x00", "2027-02-01", 30, "v\x00", "n\x00ote")])
        self.assertEqual(rc, 0)
        self.assertEqual(sorted(names), ["A", "Bx"])


class Round4(unittest.TestCase):
    def test_db_named_conflicts_csv_is_refused_and_never_overwritten(self):
        d = tempfile.mkdtemp()
        db = os.path.join(d, "conflicts.csv")
        p1 = os.path.join(d, "a.csv")
        with open(p1, "w", encoding="utf-8") as f:
            f.write("name,party,end_date,note\nLease,ACME,2027-03-01,old\n")
        self.assertEqual(cw.main(["import", p1, "--db", db]), 2)
        self.assertFalse(os.path.exists(db))
        # an existing SQLite file with that name stays readable
        import sqlite3
        c = sqlite3.connect(db); c.execute("create table t(x)"); c.commit(); c.close()
        self.assertEqual(cw.main(["import", p1, "--db", db]), 2)
        c = sqlite3.connect(db); self.assertEqual(c.execute("select count(*) from sqlite_master").fetchone()[0], 1); c.close()

    def test_renewal_with_new_end_date_is_held_for_review(self):
        d = tempfile.mkdtemp()
        p1 = os.path.join(d, "a.csv"); p2 = os.path.join(d, "b.csv")
        with open(p1, "w", encoding="utf-8") as f:
            f.write("name,party,end_date\nLease,ACME,2027-03-01\n")
        with open(p2, "w", encoding="utf-8") as f:
            f.write("name,party,end_date\nLease,ACME,2028-03-01\nOther,ZED,2027-05-01\n")
        db = os.path.join(d, "c.db")
        self.assertEqual(cw.main(["import", p1, "--db", db]), 0)
        self.assertEqual(cw.main(["import", p2, "--db", db]), 0)
        c = cw.connect(db)
        self.assertEqual(sorted(c.execute("select name,end_date from contracts").fetchall()), [("Lease", "2027-03-01"), ("Other", "2027-05-01")])
        c.close()
        conf = rd(os.path.join(d, "conflicts.csv"))
        self.assertEqual((conf[0]["stored_end_date"], conf[0]["new_end_date"]), ("2027-03-01", "2028-03-01"))
        # the explicit flag imports the renewal
        self.assertEqual(cw.main(["import", p2, "--db", db, "--accept-new-end-dates"]), 0)
        c = cw.connect(db)
        self.assertEqual(c.execute("select count(*) from contracts").fetchone()[0], 3)
        c.close()


class Round4b(unittest.TestCase):
    def _two(self, first, second, extra=()):
        d = tempfile.mkdtemp()
        p1 = os.path.join(d, "a.csv"); p2 = os.path.join(d, "b.csv")
        for pth, txt in ((p1, first), (p2, second)):
            with open(pth, "w", encoding="utf-8") as f:
                f.write(txt)
        db = os.path.join(d, "c.db")
        self.assertEqual(cw.main(["import", p1, "--db", db]), 0)
        return d, db, p2

    def test_hardlinked_conflicts_csv_is_refused_not_overwritten(self):
        d, db, p2 = self._two("name,party,end_date,note\nLease,ACME,2027-03-01,old\n", "name,party,end_date,note\nLease,ACME,2027-03-01,new\n")
        victim = os.path.join(d, "victim.txt")
        with open(victim, "w") as f:
            f.write("keep")
        os.link(victim, os.path.join(d, "conflicts.csv"))
        self.assertEqual(cw.main(["import", p2, "--db", db]), 2)
        self.assertEqual(slurp(victim), "keep")

    def test_hardlinked_due_outputs_refused(self):
        d, db, p2 = self._two("name,end_date\nLease,2027-03-01\n", "name,end_date\nX,2027-03-01\n")
        out = os.path.join(d, "o"); os.makedirs(out)
        victim = os.path.join(d, "victim.txt")
        with open(victim, "w") as f:
            f.write("keep")
        os.link(victim, os.path.join(out, "due.html"))
        self.assertEqual(cw.main(["due", "--db", db, "--today", "2027-01-15", "--out", out]), 2)
        self.assertEqual(slurp(victim), "keep")

    def test_spelling_variants_do_not_bypass_the_held_back_check(self):
        for variant in ("lease ", "LEASE", "  Lease"):
            d, db, p2 = self._two("name,party,end_date\nLease,ACME,2027-03-01\n", f"name,party,end_date\n{variant},acme,2028-03-01\n")
            self.assertEqual(cw.main(["import", p2, "--db", db]), 0)
            c = cw.connect(db)
            self.assertEqual(c.execute("select count(*) from contracts").fetchone()[0], 1, variant)
            c.close()
            self.assertEqual(len(rd(os.path.join(d, "conflicts.csv"))), 1)
        d, db, p2 = self._two("name,end_date\nمدرسة,2027-03-01\n", "name,end_date\nمدرسه,2028-03-01\n")
        self.assertEqual(cw.main(["import", p2, "--db", db]), 0)
        c = cw.connect(db); self.assertEqual(c.execute("select count(*) from contracts").fetchone()[0], 1); c.close()

    def test_stale_conflicts_csv_is_called_out(self):
        import io, contextlib
        d, db, p2 = self._two("name,party,end_date,note\nLease,ACME,2027-03-01,old\n", "name,party,end_date,note\nLease,ACME,2027-03-01,new\n")
        self.assertEqual(cw.main(["import", p2, "--db", db]), 0)
        self.assertTrue(os.path.exists(os.path.join(d, "conflicts.csv")))
        p3 = os.path.join(d, "c.csv")
        with open(p3, "w", encoding="utf-8") as f:
            f.write("name,party,end_date\nNew,ZED,2027-05-01\n")
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            self.assertEqual(cw.main(["import", p3, "--db", db]), 0)
        self.assertIn("left over from an earlier import", buf.getvalue())


if __name__ == "__main__":
    unittest.main()

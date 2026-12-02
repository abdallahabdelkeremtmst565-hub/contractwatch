# contractwatch

Never miss a contract notice deadline. Load a spreadsheet export (CSV) of contracts, get a list of what needs action: notice windows already closed, notice deadlines coming, contracts ending soon. Python 3.9+, standard library only, everything stays on your machine.

```
python3 contractwatch.py import contracts.csv --db contracts.db
python3 contractwatch.py due --db contracts.db --within 60 --out out
```

Writes `out/due.csv` and `out/due.html` (open in a browser, print to PDF).

## Input

A CSV with a header. Needed: `name`, `end_date`. Optional: `party`, `notice_days` (days before the end by which you must give notice, default 30), `value`, `note`. Other column names: `--name-col`, `--end-date-col`, `--party-col`, `--notice-days-col`, `--value-col`, `--note-col`.

Dates are read in these styles: `2027-01-31`, `31/01/2027`, `31-1-27`, `31.01.2027`, `31 Jan 2027`, Arabic digits. Slash dates are day first; use `--mdy` for month first. A row with no name or an unreadable date is skipped and listed with its line number, never guessed.

## Output status

| status | meaning |
|---|---|
| notice_passed | the contract still runs but the notice deadline already passed (it may renew) |
| notice_soon | the notice deadline is inside `--within` days |
| ends_soon | it ends inside `--within` days (its notice deadline is later than that) |
| expired | ended in the last `--expired-days` days (default 30) |

## Example and before/after

`examples/contracts_sample.csv` is invented: 200 contracts in five date styles, 25 with a notice deadline in the 60 days after 2027-01-15. `python3 examples/before_after.py`:

```
BEFORE (ISO-only, end date within 60 days): found 4/25, false alarms 0
AFTER  (contractwatch, notice deadline):     found 25/25, false alarms 0
```

"Before" is a plain spreadsheet filter that only understands ISO dates and ignores notice periods. It is a simple baseline, not a claim about any particular product. Output is in `examples/output/`.

## Limits

- It does not read PDFs or send reminders. Run `due` from cron or Task Scheduler and read the result.
- It does not know your contract terms. Notice days come from your file, so check them.
- Not legal advice. Dates are as good as the file you load.
- Two columns with the same name are refused (rename one) so no data is lost.
- Duplicate rows (same name, party, end date, details) are ignored on import. A re-import with the same name, party and end date but changed details (an amendment) is NOT imported; a row whose name and party are already stored but with a NEW end date (a renewal or a changed date) is also held back, so the old and new records do not both show up in the due report. Both cases are written to `conflicts.csv` next to the database for your review; import again with `--accept-new-end-dates` for the real renewals. Two different end dates for one name and party inside the same first file are both kept. Name and party are compared ignoring case, spacing, diacritics and hamza/ya/ta marbuta spelling, so `lease ` and `LEASE` count as the same contract. A `conflicts.csv` left from an earlier import is not deleted; the import says so when it has no conflicts of its own. Outputs that are hard links to another file are refused. `conflicts.csv` can never overwrite your database or CSV (checked before anything is written).
- A notice-days value that is not a whole number, or is outside 0-3650, makes the row skipped and reported; it is never silently replaced by the default. An empty cell uses `--default-notice`.
- `due` writes a marker file (`<db>.lastrun`) and warns when the previous check is older than `--stale-days` (default 2, 0 disables), so a missed scheduled run is noticed.
- Stored rows that cannot be read (bad end date, notice days outside 0-3650) are skipped and counted in a warning; NUL bytes in stored text are removed. If the database holds text that is not valid UTF-8, `due` stops with a database error: treat that database as damaged and re-import from your CSV.
- Output files (`due.csv`, `due.html`, `conflicts.csv`) are never written over your input file and never through a symlink.

## Tests

`python3 -W error -m unittest discover -s tests`

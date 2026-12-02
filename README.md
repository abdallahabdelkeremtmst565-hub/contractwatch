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
- Duplicate rows (same name, party, end date) are ignored on import. A changed end date is a new row; delete the database to start fresh.

## Tests

`python3 -W error -m unittest discover -s tests`

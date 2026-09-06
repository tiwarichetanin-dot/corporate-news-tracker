# Corporate News Tracker

Watches NSE corporate announcements, throws away the procedural noise, has
Claude read what is left, and writes a short daily brief to a Google Sheet.

Three tabs in one spreadsheet:

| Tab | What it is |
| --- | --- |
| **Focus** | Today's most material filings, ranked, each explained in one sentence |
| **Announcements** | Every filing, unfiltered -- the archive and audit trail |
| **Watchlist** | Tickers you care about, typed in by you. Empty means watch everything |

The pipeline is a funnel. Roughly 1,400 filings a day arrive; event-type rules
bin the newspaper advertisements and meeting notices for free; your watchlist
narrows it further; only what survives is read by Claude and scored 1-5. The
order matters for cost as much as for noise -- reading everything is about
twenty times the price of reading what is left.

**BSE is not currently connected.** Its API stopped answering the documented
endpoint; the probes in `tools/` are the work in progress. NSE alone covers
most large companies, which file the same disclosures to both exchanges.

## Setup

### 1. Install

```bash
git clone https://github.com/tiwarichetanin-dot/corporate-news-tracker.git
cd corporate-news-tracker
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
```

### 2. Create a Google service account

1. In the [Google Cloud console](https://console.cloud.google.com/), create (or pick) a project.
2. Enable **Google Sheets API** and **Google Drive API**.
3. **IAM & Admin → Service Accounts → Create service account**, then
   **Keys → Add key → JSON**. Save the file as `service-account.json` in this
   directory (it is git-ignored).
4. Open the JSON and copy the `client_email` value.
5. Create the target Google Sheet and **share it with that `client_email` as an Editor.**
   This step is what people usually miss — without it every run fails with a permission error.

### 3. Configure

```bash
cp .env.example .env
# then edit .env: set GOOGLE_SHEETS_ID to the id in your sheet's URL
```

The sheet id is the middle part of the URL:
`docs.google.com/spreadsheets/d/`**`1AbCdEf...`**`/edit`

Load it before running (`set -a; source .env; set +a`), or export the variables
yourself, or let systemd/CI supply them.

### 4. Check it works

Verify the parsing and formatting offline first, with no network calls and no
writes:

```bash
python -m tracker --dry-run --fixtures tests/fixtures
```

Then a real read of both exchanges, still without writing:

```bash
python -m tracker --dry-run
```

Then the real thing:

```bash
python -m tracker
```

The worksheet and its header row are created automatically on first write.

## Running every 30 minutes

Three options — pick one.

**A. Built-in loop** (simplest; keep the process alive with systemd):

```bash
python -m tracker --loop
```

`deploy/announcement-tracker.service` is a ready systemd unit. Copy it, set
`User` and the paths, then `systemctl enable --now announcement-tracker`.

**B. cron** — see `deploy/crontab.example`. One run per invocation, nothing to
keep alive.

**C. GitHub Actions** — `.github/workflows/track.yml` exists but its schedule is
**switched off**, and it should usually stay that way. Two reasons:

- NSE blocks most cloud/datacentre IP ranges, and GitHub's runners are commonly
  among them. BSE is usually fine, but a half-working tracker is worse than a
  local one.
- A scheduled run with no secrets configured fails on every firing and emails
  the repository owner. That is what it did, every 30 minutes, until the
  schedule was commented out.

To enable it anyway: add `GOOGLE_SHEETS_ID` and `GOOGLE_SERVICE_ACCOUNT_JSON`
under **Settings → Secrets and variables → Actions**, then uncomment the two
`schedule` lines at the top of the workflow. Without those secrets the job now
skips with a notice instead of failing.

GitHub also delays scheduled runs under load, so a 30-minute cron there is
"roughly every 30 minutes", not exact.

## How duplicates are avoided

Both feeds return a rolling window, so the same filing is seen on many
consecutive runs. Every announcement gets a stable key (`NSE:<seq_id>`,
`BSE:<newsid>`; a content hash when the exchange omits an id) which is written
to the first column, and de-duplication runs on two levels:

- `.state/seen.json` — a capped, atomically-written key file, the fast path.
- The sheet itself — the IDs already in column A are read once per process and
  merged into that state, so a lost state file (fresh CI runner, rebuilt
  container) still cannot produce duplicate rows.

If the sheet can't be read, the run falls back to the state file rather than
aborting.

## Behaviour notes

- **One exchange failing doesn't block the other.** A failed source is logged,
  the other still writes, and the process exits non-zero so cron or CI notices.
- **Requests retry** three times with backoff. NSE cookies are re-primed
  between attempts, since an expiring session is the usual cause of a mid-run
  403.
- **Rows are appended oldest-first**, so the sheet reads chronologically.
- **Times are exchange dissemination times**, converted to `Asia/Kolkata`. Both
  a human-readable and an ISO-8601 column are written; the ISO one is what you
  want for sorting or formulas.
- **Field names are looked up through aliases.** Both exchanges rename JSON
  fields without notice, so each field tries a list of known spellings instead
  of one hard-coded key.

## CLI

```
python -m tracker [options]

  --loop                    keep running on the interval (default 30 min)
  --interval-minutes N      override that interval
  --dry-run                 print new announcements, write nothing
  --source {nse,bse}        check only one exchange (repeatable)
  --lookback-days N         how far back to ask BSE (default 2)
  --fixtures DIR            read recorded payloads instead of calling the exchanges
  -v, --verbose             debug logging
```

## Tests

```bash
pip install -r requirements-dev.txt
pytest
```

The suite runs entirely offline against recorded payloads in `tests/fixtures/`
— parsing for both exchanges, de-duplication across restarts, chronological
ordering, partial-failure handling, and row formatting.

## Data sources

- NSE — `nseindia.com/api/corporate-announcements?index=equities` (needs
  browser-like headers plus the cookies the site hands out; the client
  bootstraps these automatically).
- BSE — `api.bseindia.com/BseIndiaAPI/api/AnnSubCategoryGetData/w` (needs a
  `Referer`; paged over a date window).

Both are the undocumented JSON endpoints behind the exchanges' own public
announcement pages. They can change without notice — if a column starts coming
through empty, that is the first thing to check.

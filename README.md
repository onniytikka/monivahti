# Monivahti

A general-purpose watcher. You describe a source, what to pull out of it and when it matters;
Monivahti checks it on a schedule and acts when the condition is met, once per new result.

It is the pattern behind every "vahti" app (Sähkövahti watches electricity prices,
Vuorovahti watches absences and shifts) as one reusable tool, in the family of
changedetection.io, Huginn and Zapier.

## How a watch works

```
source ──► extract ──► condition ──► new? ──► actions
(fetch)    (a small     (does it     (seen      (tell
           record)      matter?)     before?)   someone)
```

Each stage is a plugin chosen by name. A watch is a few lines of TOML:

```toml
[[watch]]
name = "flask-release"
source = { type = "http_json", url = "https://api.github.com/repos/pallets/flask/releases/latest" }
extract = { type = "fields", fields = { tag = "tag_name", published = "published_at" } }
condition = { type = "always" }
actions = [{ type = "log" }]
```

Built-in plugins so far:

| Stage | Plugin | Does |
|---|---|---|
| source | `http_json` | GET a URL, parse JSON. `{today}`/`{tomorrow}` in the URL or query are filled in time zone `tz`; statuses listed in `empty_statuses` mean "no data yet"; other HTTP errors are errors |
| source | `web_page` | GET an HTML page; keep its title and readable text (no scripts, styles or comments), up to `max_chars` |
| source | `feed` | RSS 2.0 or Atom: `{title, items: [{title, link, id, published, summary}]}`; parsed with defusedxml |
| extract | `fields` | `{name = "dotted.path.0.to.value"}` → a flat record; with `each = "items"`, one record per item |
| extract | `llm` | an LLM fills fields you define (`"number?: ticket price in euros"`); validated by Pydantic |
| source | `digitraffic`, `dgt_datex2` | Finnish and Spanish traffic incidents, in one shape |
| extract | `nearby` | incidents within `radius_km` of your location, nearest first |
| extract | `weather_signals` | Open-Meteo daily data → weather worth a message (rain after a dry week, sharp changes, storms); thresholds adjustable |
| condition | `always` | every record matters: with de-duplication, "tell me when it changes" |
| condition | `compare` | `field`, `op` (`<` `<=` `>` `>=` `==` `!=`), `value` |
| action | `log` | print the match |
| action | `telegram` | send the match to Telegram (see below); `chat_id` optional |

A watch's `countries = ["FI"]` runs it only while your shared location is in one of them
(otherwise its runs say "not here"). A watch's `key = ["field", ...]` makes only those fields decide whether a record is new (by
default, all of them). A watch with `quiet_start = true` stores what matches on its first run without acting, so a
new feed watch doesn't send a message for every old post.

## Run it

Needs Python 3.11 or newer (it uses `tomllib` and `datetime.UTC`). On Windows, if pip says
it can't find `sqlalchemy==2.1.9`, your Python is older: install a current one
(`winget install Python.Python.3.13`) and create the virtual environment with it
(`py -3.13 -m venv .venv`).

```bash
python -m venv .venv && source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt
cp watches.example.toml watches.toml
python -m monivahti run watches.toml --dry-run   # see what each watch gets, store nothing
python -m monivahti run watches.toml             # run for real (SQLite in ./monivahti.db)
pytest
```

`--db` or `DATABASE_URL` points at another database, e.g. PostgreSQL. The exit status is 1
if any watch failed, so a scheduler's logs show it.

## The dashboard

A React + TypeScript page for writing watches. **Try it** fetches the source right now and
shows what each stage produced: the raw data, the extracted records, and which records match
and whether a real run would act on them or has already. A broken watch shows the stage where
it stopped, so a wrong URL, a wrong field path and a wrong threshold look different.
Saved watches are kept in the database, and `python -m monivahti run` without a file runs them.

```bash
cd web && npm ci && npm run build && cd ..
python -m monivahti serve          # http://127.0.0.1:8000
```

For hot reload while changing the page: `python -m monivahti serve` in one terminal and
`npm run dev` in `web/` in another (http://localhost:5173; it passes `/api` on to port 8000).

- **API** (`monivahti/api.py`, FastAPI): saved watches, try, runs and events, all under
  `/api`; interactive docs at `/api/docs`. The built page is served by the same process.
- **Access**: Try makes the server fetch any URL and may call the LLM, so `serve` listens on
  this computer only, and refuses any other address unless `MONIVAHTI_TOKEN` is set; with a
  token, every `/api` call needs `Authorization: Bearer <token>`, and the page asks for it once.
- **Renaming a watch starts a new history**: events are keyed by watch name and record, so a
  renamed watch treats records it saw before as new.
- **Tests**: `pytest` covers the API with FastAPI's test client. Playwright drives the built
  page in Chromium against the real API and a fresh database, with only the internet faked
  (`web/e2e/server.py`): `cd web && npm run build && npx playwright test`
  (first time: `npx playwright install chromium`).

## Following you: watches that use your location

Share your location with the Telegram bot (📎 → Location; live location works too) and
watches can use `{lat}`, `{lon}`, `{place}` and `{country}` in their URL or query, like
`{today}`. Each run first reads the bot's new messages and keeps the latest location from your
chat (messages from any other chat are ignored), rounded to about 1 km. Only the latest is
kept, no history. When you arrive in a new town the bot answers "📍 Following you in …". The
dashboard shows where watches are looking.

`watches/weather-here.toml` uses this for weather worth a message, from Open-Meteo (free,
worldwide, no key): rain after a dry week, a sharp temperature change, heavy rain or snow,
strong gusts, for today and the next two days. Its `key = ["signal", "date", "place"]` makes the
same rain on the same day one message, however the forecast's millimetres change; moving to
another town starts afresh. The place name comes from OpenStreetMap's Nominatim, asked once
per move.

Traffic works the same way: `watches/traffic-fi.toml` (Fintraffic's announcements through
Digitraffic) and `watches/traffic-es.toml` (the DGT's DATEX II feed, all of Spain except
Catalonia and the Basque Country) message you about incidents within `radius_km` of you:
accidents, closures, stuck vehicles, fog. Roadworks are left out: there are hundreds and they
last for months. Each watch has `countries`, so in Marbella the Finnish one shows "not here"
and isn't even fetched, and `key = ["id"]`, so an incident is one message however often it's
updated. For an incident along a long stretch (fog over 200 km), the message names the end
near you.

## Telegram

1. In Telegram, message **@BotFather**, send `/newbot` and follow it; it gives you a token.
2. Open your new bot and send it any message.
3. Set the token and find your chat:

   ```bash
   export TELEGRAM_BOT_TOKEN=...          # Windows: set TELEGRAM_BOT_TOKEN=...
   python -m monivahti telegram-setup     # prints your chat ID and sends a test message
   export TELEGRAM_CHAT_ID=...            # the ID it printed
   ```
4. Add `actions = [{ type = "telegram" }]` to a watch.

Messages are plain text (no Markdown), since record values come from outside and a stray `*`
would make Telegram refuse the message. The token never goes in a watch file, and errors are
written without it: the Bot API puts the token in the URL, and HTTP errors quote the URL.
When Telegram says to slow down (429) the action waits as told and retries. A send that still
fails is an error for that record only: its event isn't stored, so the next run sends it again,
while records that were sent are never repeated.

## Example: cheap electricity tomorrow (with Sähkövahti)

[`watches/sahkovahti.toml`](watches/sahkovahti.toml) asks [Sähkövahti](https://github.com/onniytikka/sahkovahti)
for tomorrow's cheapest 3-hour stretch and fires once if it averages 5 c/kWh or less:

```toml
source = { type = "http_json", url = "http://localhost:8000/cheapest", tz = "Europe/Helsinki",
           empty_statuses = [404], query = { hours = 3, date = "{tomorrow}" } }
condition = { type = "compare", field = "average_c_kwh", op = "<=", value = 5 }
```

Start Sähkövahti (`docker compose up` in its repo), then run
`python -m monivahti run watches/sahkovahti.toml` every so often. Until tomorrow's prices are
published (around 14:00 Finnish time), Sähkövahti answers 404 and the run reports `no_data`;
after that, the first run reports `new` and later ones `seen`:

```
cheap-electricity-tomorrow: no_data (the source has no data yet)
cheap-electricity-tomorrow: new (average_c_kwh 1.5 <= 5) {"average_c_kwh": 1.5, "date": "2026-12-02", ...}
cheap-electricity-tomorrow: seen (average_c_kwh 1.5 <= 5) {...}
```

`tests/test_sahkovahti_watch.py` pins the shape of Sähkövahti's response that this watch relies
on: a consumer-side contract test, so a change on one side shows up as a failing test here.

## The LLM extractor

For pages and feeds whose facts aren't in fixed places, `llm` asks a language model to fill a
schema you write in the watch:

```toml
extract = { type = "llm", instructions = "The next upcoming event on this page.", fields = {
    title = "string: the event's name",
    date = "date: the day it happens",
    price_eur = "number?: ticket price in euros; null if free or not stated" } }
```

Types are `string`, `number`, `integer`, `boolean`, `date` and `list` (of strings); `?` makes
a field optional. A bad spec fails when the watches file loads.

- **Model**: Gemini 3.5 Flash-Lite through [Pydantic AI](https://ai.pydantic.dev), on Google's
  free tier. (2.5 Flash-Lite is closed to new API keys; `google:gemini-3.1-flash-lite` is a
  fallback with a confirmed free tier.) Set `GOOGLE_API_KEY`; set
  `MONIVAHTI_LLM_MODEL` to use another model or provider. Free-tier content may be used by
  Google to improve its products, so watch public pages only.
- **Cost**: the runner fingerprints what each source returned and skips extraction when it's
  identical to the last successful run (`unchanged`), so the model is called only when
  something changed. Text is cut to `max_chars` (8,000 by default).
- **Safety**: page text is untrusted. The model is told to treat it as data, and its only
  output is the schema: it can't choose actions or change the watch. Every answer is
  validated; an invalid one goes back to the model to fix (`retries`), then the run fails.
- **Evaluation**: `python -m monivahti.evaluate evals/events.toml` runs the extractor on six
  fictional pages with known answers (Finnish and English, free entry, a decimal comma, a
  page with past and upcoming events, and one that tells the model to lie) and reports
  accuracy per field. Run it after changing instructions, fields or the model.

## Deploy (Azure)

```
GitHub Actions ──► ghcr.io image ──► Azure Container Apps
                                     ├─ job: monivahti run, every 15 min ──┐
                                     └─ dashboard (scales to zero) ────────┴─► Azure Database
                                                                              for PostgreSQL
```

One image does both: `MONIVAHTI_COMMAND=run` (the default) for the scheduled job, `serve` for
the dashboard. CI builds it on every push, smoke-tests it (the job, the page, the token check)
and publishes it to ghcr.io from main once all tests pass, PostgreSQL tests included.

**Cost**, on Azure for Students: Container Apps' Consumption plan has a monthly free grant
(180,000 vCPU-seconds, 360,000 GiB-seconds, 2 million requests); a 0.25-vCPU job every 15
minutes uses roughly a tenth of it, and the dashboard costs nothing while nobody looks at it.
The database (flexible server, B1MS, 32 GB) is free for 12 months for new Azure customers;
after that it costs money every month, so either move to Neon's free plan (a different
`DATABASE_URL`) or budget for it. Check Cost Management in the portal now and then.

**First time** (about 30 minutes, 10 of them waiting for the database):

1. **Image**: after CI's first run on main, make the package public once: GitHub → your
   profile → Packages → monivahti → Package settings → Change visibility → Public. (The repo
   is public anyway; this lets Azure pull without a password.)
2. **Azure**: activate Azure for Students, open portal.azure.com, click the `>_` icon at the
   top (Cloud Shell; choose Bash, and "no storage account" is fine) and run:

   ```bash
   git clone https://github.com/onniytikka/monivahti && cd monivahti
   bash deploy/azure.sh setup
   ```
   It asks for the Telegram token and chat ID, optionally the Gemini key, and a database URL
   (press Enter to create the Azure database), then prints the dashboard's address and its
   access token (shown once).

   Setup can be rerun after any failure; it reuses what exists. Things the first deploy ran
   into, so you know what the messages mean:
   - **"disallowed by Azure" / "location is restricted"**: Azure for Students allows a few
     regions, and not every service in each. `bash deploy/azure.sh regions` lists yours; set
     another with `LOCATION=...`, or put only the database elsewhere with `PG_LOCATION=...`.
   - **"insufficient capacity"** or **"cannot create Container App Environments"**: that
     region is full or at your limit; try the next one.
   - **"already exists in location ..."**: a failed try reserved the name there; pick a new
     database name with `PG_SERVER=...`.
   - **"Job resources are not supported on express environments"**: Azure now makes an
     "express" environment unless told otherwise, and express can't run jobs; the script
     asks for `WorkloadProfiles` and replaces an express one it finds.

**Later**: `bash deploy/azure.sh update` after pushing (once CI is green), `run` to run the
job now, `status` for the address and recent runs, `secrets` to change a key. Watches are
created on the dashboard and saved in the database; the job runs whatever is saved there.

The database accepts connections from Azure services only (Container Apps have no fixed
address without a paid virtual network), with TLS and a random 31-character password.

## Design decisions

- **Plugins are plain functions in a registry.** A new source or notification channel is
  one decorated function; the runner and the config format don't change.
- **A record triggers once.** An event's key is the SHA-256 of the watch name and the record
  in canonical JSON (sorted keys), and the key is unique in the database. "Notify me when it
  changes" needs no extra state: the condition `always` plus this de-duplication.
- **At-least-once actions.** Actions run before the event is stored. If one fails, nothing
  is stored and the next run tries again: a notification can repeat, but is never lost.
- **One broken watch stops nothing else.** Errors are caught per watch and stored with the
  run, so the history explains every failure.
- **Config is validated at start-up.** Unknown plugin names and duplicate watch names fail
  immediately with the watch's name in the message.
- **Tests never touch the network.** Sources receive an HTTP client; tests pass a fake one.
- **"No data yet" is not an error.** A source returns nothing until data exists (tomorrow's
  prices before 14:00); the run is recorded as `no_data` and the exit status stays 0.
- **Unchanged sources are skipped.** Identical source data can't produce a new record, so the
  run stops there (`unchanged`); a run that failed never counts as the baseline.
- **Feeds are untrusted XML.** The standard library parser accepts entity-expansion tricks
  ("billion laughs"); defusedxml refuses them.
- **Dates are taken in the watch's time zone.** At 23:30 in Helsinki it is still the previous
  day in UTC; `tz = "Europe/Helsinki"` makes `{tomorrow}` mean the Finnish tomorrow.

## Roadmap

1. ✅ Core loop: JSON source, field extractor, comparison, de-duplicated events, CLI, tests
2. ✅ First real watch: cheap-electricity alerts on [Sähkövahti](https://github.com/onniytikka/sahkovahti)'s `/cheapest`
3. ✅ Web-page and feed sources; an LLM extractor that fills a validated schema, with an evaluation set
4. ✅ React + TypeScript dashboard: write, try and save watches; event history; Playwright end-to-end tests
5. ✅ Telegram notifications; deployed on Azure Container Apps + Azure Database for PostgreSQL (Poland Central)

## License

MIT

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
| extract | `fields` | `{name = "dotted.path.0.to.value"}` → a flat record |
| condition | `always` | every record matters: with de-duplication, "tell me when it changes" |
| condition | `compare` | `field`, `op` (`<` `<=` `>` `>=` `==` `!=`), `value` |
| action | `log` | print the match |

## Run it

```bash
pip install -r requirements-dev.txt
cp watches.example.toml watches.toml
python -m monivahti run watches.toml --dry-run   # see what each watch gets, store nothing
python -m monivahti run watches.toml             # run for real (SQLite in ./monivahti.db)
pytest
```

`--db` or `DATABASE_URL` points at another database, e.g. PostgreSQL. The exit status is 1
if any watch failed, so a scheduler's logs show it.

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
- **Dates are taken in the watch's time zone.** At 23:30 in Helsinki it is still the previous
  day in UTC; `tz = "Europe/Helsinki"` makes `{tomorrow}` mean the Finnish tomorrow.

## Roadmap

1. ✅ Core loop: JSON source, field extractor, comparison, de-duplicated events, CLI, tests
2. ✅ First real watch: cheap-electricity alerts on [Sähkövahti](https://github.com/onniytikka/sahkovahti)'s `/cheapest`
3. Web-page and feed sources; an LLM extractor that fills a validated schema (Gemini Flash-Lite)
4. React + TypeScript dashboard with dry runs; Playwright end-to-end tests
5. Telegram notifications; scheduled runs on Azure (Container Apps job)

## License

MIT

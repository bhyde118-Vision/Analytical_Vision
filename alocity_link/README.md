# Alocity Link

**Resident sync and credential automation for the Alocity access-control platform.**

Alocity Link keeps a property's resident list and Alocity in step automatically, so nobody
re-types a resident into a second system. It collects the resident export — from FTP, FTPS,
SFTP or a watched folder — works out who is new and who has left, and drives everything
Alocity needs through the Integration Management API: user creation, access-group
assignment, selfie invitations and mobile credentials.

It runs unattended as a Windows Service, and ships with a desktop application for the
things a log file cannot tell you: what it is doing right now, when the next invitations go
out, whether the service is healthy, and what every setting means.

Built from the Williams Island Link proof of concept (spec v5, August 2026), whose engine
was verified end to end against the live Alocity API.

---

## What you get

**One executable.** `AlocityLink.exe` is the whole product, and what it does depends on how
it is started:

| Started as | What it does |
| --- | --- |
| `AlocityLink.exe` | Opens the desktop application |
| `AlocityLink.exe --service` | Runs the background Windows Service, which is how the Service Control Manager starts it |
| `AlocityLink.exe verify` (and every other subcommand) | The command line — `run`, `verify`, `check`, `livecheck`, `preview`, `qr`, `api`, `service`, `status` |

It is built windowed, so double-clicking never flashes up a console, and reattaches to the
terminal that launched it when it is used as a command line.

Deploying is copying the folder — onto a USB stick, or into an email. Nothing is installed
system-wide on the customer's machine; there is no build step and no dependency resolution
there.

![Dashboard](docs/screenshots/01-dashboard.png)

![Live transfer](docs/screenshots/02-live-transfer.png)

## The desktop application

**Three screens.** It had eleven, in three sidebar groups, and most of them were places you
went once during setup or once when something was wrong — which made the two screens that
matter every day harder to find. Nothing was removed; the rest are tabs inside Settings.

**Live transfer** — the screen to watch during a rollout, and the one it opens on. One
colour per resident: green is in Alocity and fully enrolled, amber is created but still
waiting on an invitation or a credential, red needs attention with the reason on the row,
grey is in today's export and not transferred yet. Above the list, a progress bar and an
estimated finish time taken from the running engine — the same numbers whether the work runs
in this window or as the background service.

**Residents** — everyone this integration has provisioned, what is still pending for each,
and their history, including the member number. Load the Alocity directory on top to fill in
names and reveal anyone who exists in Alocity but was never created from here. Re-send an
invitation or issue a credential for one person, and export the lot to CSV with the columns,
order and headings you chose.

**Settings** — everything else, as tabs:

| Tab | What it holds |
| --- | --- |
| **Setup** | The guided six-step wizard, and whether setup has actually been finished |
| **Vendor feed** | FTP, FTPS, SFTP or a watched folder; a test button; the remote listing; whether today's file arrived |
| **Column mapping** | *surname* is the **Last name**, in plain English, with real values from the real file — everything else can be right and this one wrong, and the result is a service that runs perfectly and creates nobody |
| **Background** | The Windows Service: install, start, stop, heartbeat, and the timeline of every cycle and invitation |
| **All settings** | Every value in `config.json`, generated from the schema, each with its own explanation and live validation. The throttle lives here |
| **Logs** | The activity log tailed live, filtered by level, searchable |
| **Diagnostics** | The self-test, the QR tools, housekeeping, and the API console that shows the exact raw request and response |
| **About** | Version, paths, licences |

**Connection lights** — three dots in the sidebar, on every screen: the vendor feed, the
Alocity API and the Windows Service. While something is running they are read from its
heartbeat, which is free and is the state of the process actually doing the work; when
nothing is running they are probed directly. They are never probed *while* something runs,
because Alocity invalidates the previous access token whenever a new one is issued — a
status light that broke a running backfill would be worse than no status light. Clicking one
opens the tab that can do something about it. Closing the window says which of the three
cases you are in, rather than the same line every time.

**One access token, reused.** Alocity keeps exactly one token valid per account: issuing a
new one silently invalidates whoever held the last. So a token is fetched once and reused
until it is within two minutes of expiring — a 4,500-resident backfill is ~9,000 requests on
a single token — and the whole application shares one, rather than minting a fresh one per
button press. Nothing takes a token while an engine is running; press a test button then and
it says so instead of quietly killing the cycle it was reporting on. If the token count
climbs anyway, the Alocity light turns amber and says *token contested*, because that means
something else is authenticating against the same account.

**The member number** is read from the export and stored against every resident, but **not
yet sent to Alocity** — which field carries it is still open. Capturing it is on by default
precisely because a number not captured today cannot be backfilled later without
re-processing every export. Name the field in Settings once Alocity confirms it and it
starts shipping, with no code change and no re-import. Until then, the resident CSV export is
how you get those numbers out.

## Beyond the proof of concept

Everything the specification described is here, plus:

- **FTPS and SFTP** alongside FTP and the watched folder, with a connection test — and the
  FTP path is now exercised against a real server in the test suite, which the proof of
  concept never was.
- **A truncated-export guard.** The realistic deletion risk is not a resident who moved out —
  it is a short file. A cycle refuses to delete when an export suddenly makes too much of the
  directory look departed, when it falls below a plausible size, or when it exceeds a
  per-cycle ceiling.
- **Dry-run leaves the export unprocessed**, so switching to live picks up the same file for
  real instead of skipping it as already seen.
- **Settings apply without a restart.** The service watches `config.json`: change a setting
  in the application, close it, and the running service adopts it on its next poll — a new
  enrollment time, a new column map, live mode, new FTP credentials. A file that does not
  validate is refused and the service keeps running on what it had.
- **Alerting** — webhook (Teams and Slack understood natively) or SMTP, on cycle failure,
  authentication failure, and a feed that has gone quiet. Plus an optional daily digest.
- **A daily-delivery watch.** Tell it the time the vendor's daily file is due; if nothing has
  arrived by then it says so, once, that morning. The failure mode of a daily feed is
  silence — nothing errors, and residents just stop being created.
- **A status endpoint** on localhost with `/health`, `/status` and Prometheus `/metrics`.
- **Run history** in SQLite: every cycle and every per-resident action, behind the dashboard
  chart, the timeline and the CSV exports.
- **36-bit QR credentials from member numbers** — 075235A becomes card number 7523501, shown
  in decimal, hex and binary with the bits used, so it can be checked against a reader. The
  width, the layout, whether a facility code is included and what the QR encodes are all
  settings, because the exact layout Alocity expects is still to be confirmed.
- **A mock Alocity API** so the whole product can be demonstrated and rehearsed without
  touching a live account.
- **A built-in self-test** — `AlocityLink.exe verify` drives a complete dry run and live run
  through a throwaway installation against that mock, in about a second. Twenty-one checks,
  nothing real read or written. If it passes, everything except the customer's own
  credentials and connectivity is known good.
- **Immediate enrollment with quiet hours**, if waiting for the next morning is not wanted.
- **492 automated tests** — mocked where it matters, and real where it counts: full cycles
  over HTTP against a mock Alocity, and over FTP against a real in-process FTP server.

## Quick start (from source)

```bash
pip install -r requirements.txt

export PYTHONPATH=src
python -m alocity_link verify            # self-test the whole pipeline, ~1 second
python -m alocity_link init              # writes config.json and config.example.json
python -m alocity_link                   # open the desktop application
```

Try it end to end without an Alocity account:

```bash
python -m alocity_link.tools.mock_alocity --port 8901 --seed 50
# then point alocity_api.base_url at http://127.0.0.1:8901/v1/integration-management
python -m alocity_link preview           # reconcile the sample export, write nothing
python -m alocity_link run --once --live
```

## Quick start (Windows release)

```powershell
.\build\build_windows.ps1 -Zip           # produces dist\AlocityLink\
iscc build\installer.iss                 # optional: a single-file installer
```

On the target machine:

```powershell
# 1. Copy the folder, e.g. to C:\AlocityLink
.\AlocityLink.exe verify                     # 21 self-checks against a built-in mock
# 2. Double-click AlocityLink.exe — the setup wizard opens by itself
.\AlocityLink.exe check                      # proves the feed, the API and the access group
.\AlocityLink.exe livecheck --email you@example.com
#    ^ every endpoint against the REAL account: creates one marked test user,
#      groups them, invites them, credentials them, then deletes them again
.\AlocityLink.exe --once --dry-run           # a safe preview of a real cycle
.\AlocityLink.exe --once --live --limit 1    # one real resident — use your own details
# 3. Set execution_mode.mode to "live", then turn on background running in Settings
```

## Command line

One binary, so every one of these is the same file that opens the window.

```
AlocityLink.exe                            open the desktop application
AlocityLink.exe --service                  run as the Windows Service (the SCM does this)

AlocityLink.exe --once --dry-run           safe single cycle, no writes
AlocityLink.exe --once --dry-run --limit 5 same, first 5 net-new residents only
AlocityLink.exe --once --live --limit 5    LIVE: creates up to 5 real users
AlocityLink.exe --live                     LIVE: persistent loop, unbounded
AlocityLink.exe run                        whatever config.json says

AlocityLink.exe verify                     self-test the whole pipeline against a built-in mock
AlocityLink.exe check                      validate the configuration and prove connectivity
AlocityLink.exe livecheck --email you@…    every endpoint against the REAL account, then clean up
AlocityLink.exe preview                    reconcile the waiting export, print what would happen
AlocityLink.exe api                        the interactive endpoint tester
AlocityLink.exe qr 075235 075235A          generate member-number QR credentials
AlocityLink.exe service install|start|stop|restart|uninstall|status
AlocityLink.exe status                     print the live runtime status as JSON
```

## Safety

The application ships in **dry-run mode**. In dry-run it authenticates for real and reads
the real Alocity directory — so the numbers it reports are genuine — but it never sends a
single write. No user is created, no invitation is emailed or texted, no credential is
issued, and nothing is deleted. Going live is one setting and a service restart.

Deletion sits behind two independent switches, both closed in the shipped configuration,
plus a per-cycle ceiling and the truncated-export guards. There is also a confirmed
Alocity-side defect that makes deletion difficult to undo cleanly — see
[docs/API_REFERENCE.md](docs/API_REFERENCE.md#known-issues).

## Layout

```
alocity_link/
├─ src/alocity_link/
│  ├─ config.py            loads and validates config.json, failing fast and specifically
│  ├─ schema.py            every setting: type, default, help, validation — one source of truth
│  ├─ alocity_client.py    the only module that talks to api.alocity.com
│  ├─ vendor_source.py     FTP/FTPS/SFTP/folder, CSV parsing, phone normalization
│  ├─ reconciliation.py    the three-way diff (a pure function)
│  ├─ provisioning.py      the diff turned into API calls; the dry-run guard
│  ├─ scheduler.py         one cycle, and the persistent daily loop
│  ├─ state_store.py       durable state + the single-instance lock
│  ├─ runtime.py           the heartbeat file the desktop application reads
│  ├─ history.py           run history and the audit trail (SQLite)
│  ├─ notifications.py     webhook and SMTP alerting, and the daily digest
│  ├─ status_server.py     /health, /status, /metrics on localhost
│  ├─ qr.py                member-number QR credentials
│  ├─ selftest.py          the shipped self-test, against the in-process mock
│  ├─ cli.py               the command line
│  ├─ gui/                 the desktop application (PySide6)
│  ├─ service/             the Windows Service wrapper and its install scripts
│  ├─ branding/            palette and the generated application icon
│  └─ tools/               the API tester and the mock Alocity API
├─ tests/                  492 tests
├─ build/                  PyInstaller spec, build script, Inno Setup installer
├─ docs/                   installation, configuration, operations, developer, API
└─ sample_data/            a sample vendor export
```

### The two rules that keep it small

**One door to Alocity.** Nothing outside `alocity_client.py` calls api.alocity.com. That is
what keeps authentication, retries, rate limiting and the response envelope in one place.

**One door to state.** Nothing outside `state_store.py` reads or writes `state.json`. That
is what keeps crash-safety and the single-instance lock in one place.

## Branding

The application icon is generated from vector instructions in
`src/alocity_link/branding/generate_icon.py`, so the build has no binary asset it cannot
reproduce. To use Alocity's official artwork instead, drop the file in as
`<installation>/branding/alocity.ico` (or `.png`) — it is picked up at next launch, in
preference to the generated mark, with nothing to rebuild.

## Documentation

| | |
| --- | --- |
| [docs/GUI_GUIDE.md](docs/GUI_GUIDE.md) | **Every screen, every control, with a screenshot of each** |
| [docs/INSTALL.md](docs/INSTALL.md) | Building the release, installing on site, the go-live checklist |
| [docs/CONFIGURATION.md](docs/CONFIGURATION.md) | Every setting, generated from the schema |
| [docs/OPERATIONS.md](docs/OPERATIONS.md) | Day-to-day operation, monitoring, troubleshooting |
| [docs/API_REFERENCE.md](docs/API_REFERENCE.md) | The Alocity endpoints as used, the retry ladder, known issues |
| [docs/DEVELOPER.md](docs/DEVELOPER.md) | Architecture, testing, and how to extend it |

---

Questions, or something that looks wrong: **Brian Hyde**, Alocity.

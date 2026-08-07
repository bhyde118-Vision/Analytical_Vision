# The desktop application, screen by screen

Every screen in `AlocityLink.exe`, what each control does, and when you would reach for it.

The application never talks to Alocity or the vendor's server by itself. It calls the same
modules the Windows Service uses, so anything you press here behaves exactly as the service
would — including the execution mode. There is no separate "GUI code path" that could work
when the service does not.

Screenshots are generated from a real run, not mocked up:
`python docs/capture_screenshots.py` seeds a throwaway installation, starts the built-in
mock Alocity API, runs an actual cycle and both sweeps through the real engine, and
photographs the result. Re-run it whenever a screen changes.

> The shots were captured on the build machine, which is Linux. That is why the Service
> screen shows its "Windows Services are only available on Windows" state — on the target
> machine that panel is populated.

**Contents**

- [The window itself](#the-window-itself) — sidebar, connection lights, header, tray, status bar
- [Setup wizard](#setup-wizard) — the six first-run steps
- **Operate** — [Dashboard](#dashboard) · [Live transfer](#live-transfer) · [Service](#service) · [Residents](#residents)
- **Set up** — [Vendor feed](#vendor-feed) · [Column mapping](#column-mapping) · [Settings](#settings)
- **Diagnose** — [Logs](#logs) · [API console](#api-console) · [Tools](#tools) · [About](#about)
- [Which screen do I want?](#which-screen-do-i-want)

---

## The window itself

![Dashboard](screenshots/01-dashboard.png)

Everything outside the page area is the same on every screen.

### Sidebar

Eleven screens in three groups, which is what keeps them navigable: **Operate** is what it
is doing now, **Set up** is how it is configured, **Diagnose** is where you look when it is
wrong.

At the top, the Alocity mark and the customer name from `customer` in `config.json`. At the
bottom, the live engine state, what it is doing, which process is doing it (`service`,
`gui`, `cli`), and the application version.

### Connection lights

Three dependencies, three dots, on every screen rather than on a diagnostics page you have
to remember to open. Hovering gives the detail; clicking opens the screen that can do
something about it.

| Light | Green | Amber | Red | Grey |
| --- | --- | --- | --- | --- |
| **Vendor feed** | today's file received, or the source is reachable | reachable, but nothing waiting or nothing today | unreachable | not checked |
| **Alocity API** | authenticated | authenticated with errors, or the token is *contested* | not authenticated, or the call failed | no access key yet |
| **Windows Service** | running | — | installed but stopped | not installed |

**Where the answers come from.** While the service — or the engine in this application — is
running, the first two lights are read from its heartbeat. That is both free and better
evidence than any separate test, because it is the state of the process actually doing the
work.

When nothing is running there is no heartbeat to read, so the vendor source is listed and
Alocity is authenticated directly, every `ui.connection_check_seconds` (300 by default;
0 turns it off). **This never happens while something else is running**, and that is not an
optimisation: Alocity invalidates the previous access token every time a new one is issued,
so an application that authenticated on a timer would silently break a running backfill.
The service light is a local query and refreshes every few seconds regardless.

**Check now** forces all three immediately. While a service holds the token it re-reports
from the heartbeat rather than authenticating — the rule holds even when you ask for it.

A check that does run reuses the token the application already holds, so only the first one
in an hour costs anything. The detail line says which happened: *Took a new token* or
*Reused the token already held*. It reads a single row rather than the whole directory —
lighting a lamp green should not cost more than the thing it reports on.

### One access token, shared by every screen

Alocity keeps exactly one token valid per account, and issuing a new one silently
invalidates whoever held the last. Two consequences show up throughout this guide:

**Every screen shares one token.** The lights, the two test buttons, **Residents → Load the
Alocity directory**, the wizard and the API console all draw on the same one, held until it
is within two minutes of expiring. Testing the connection twice in a row costs nothing the
second time, and says so: *Connected, on the token already held*.

**Nothing authenticates while an engine is running.** Press a test button while the service
is mid-cycle and it stops with an explanation rather than taking a token the service is
using:

> The service is running and holds the Alocity access token. Alocity only keeps one token
> valid per account, so asking for another here would break the cycle that is using it.

Stop the service, or read the Alocity light — which reports what the service is seeing for
free. `AlocityLink.exe check` behaves identically from the command line. The one exception is
**API console → Authenticate**, whose entire purpose is to show the `/accesstoken` exchange;
it takes a fresh token deliberately, and is still refused while an engine is running.

**If the Alocity light says *token contested***, the running engine has had to replace its
token more than a long backfill needs. Something else is authenticating against this account
— a second copy of the application, another machine, another integration — and each time it
does, this run's token dies. The run recovers every time, so it shows up as a slow, noisy
backfill rather than a failed one.

### Header

| Control | What it does |
| --- | --- |
| **Page title and subtitle** | Names the screen and, in one line, what it answers |
| **Setup wizard** | Re-opens the guided setup at any time, not only on a first run |
| **Mode pill** | `DRY RUN` (green) or `LIVE` (red). Reads `execution_mode.mode` |
| **State pill** | The engine's own state from the heartbeat: `STOPPED`, `STARTING`, `IDLE`, `WORKING`, `ERROR` |
| **Start / Stop engine** | Runs the sync engine *inside this application*. Refuses to start if any setting is invalid, and asks for confirmation in LIVE mode |

The engine and the Windows Service share an exclusive lock on the state file, so only one
of them can run at a time. That is deliberate — two provisioners against one Alocity
account would double every call.

### System tray

Closing the window minimises to the tray rather than quitting, so a machine that is meant
to keep syncing keeps syncing. (Turn that off with `ui.minimize_to_tray`.) The tray tooltip
carries the engine state, the mode and a countdown to the next selfie sweep; right-click
for **Open**, **Dashboard** and **Quit**.

The notice shown on closing says what closing actually means, rather than the same line
every time:

- **Windows Service running** — "the Windows Service keeps syncing; it does not need this
  window open."
- **Only the in-application engine running** — a warning that it stops if you quit, and to
  install the service.
- **Nothing running at all** — a warning that nothing is syncing. That is the quiet failure
  worth catching at the moment it starts, not a day later.

### Status bar

Customer, the exact `config.json` in use, and the installation folder. When something looks
wrong, this is the first line to read — it tells you *which* installation you are looking
at.

### Themes

Dark by default, because this application usually lives on a back-office machine that is on
all day. `ui.theme` switches it, and every screen repaints without a restart.

![Dashboard in the light theme](screenshots/22-dashboard-light.png)

---

## Setup wizard

Opens by itself on a first run and is reachable from the header afterwards. Six steps in the
order the answers actually arrive. **Nothing is written until Finish**, and the wizard
cannot put an installation into LIVE mode — that is always a separate, deliberate act.

### 1 · Welcome

![Welcome](screenshots/16-setup-wizard-welcome.png)

What the product does, and the promise it makes about dry run: it authenticates for real and
reads the real Alocity directory, so the numbers it reports are genuine, but it never sends
a write. Collects the customer name and the timezone — the timezone matters, because every
schedule in the product is evaluated in it.

### 2 · Alocity

![Alocity](screenshots/17-setup-wizard-alocity.png)

Base URL and access key, with **Test the connection** beside them. The test performs a real
`POST /accesstoken` and reports what came back.

> Reissuing an access key in the Alocity portal deactivates every other key on the account.
> If a second integration is using the same account, get its own key rather than sharing.

### 3 · Access group

![Access group](screenshots/18-setup-wizard-access-group.png)

**Load the groups from Alocity** lists the real groups on the account; pick the residents'
one. Group membership is what actually opens a door — the user record on its own grants
nothing, so a run that creates everybody into no group is a run that achieved nothing.

Set the numeric **Group ID** for production: it skips the name lookup entirely and cannot be
broken by somebody renaming a group in the portal. **Group name** is the fallback, resolved
to an ID once at startup and cached.

### 4 · Vendor feed

![Vendor feed](screenshots/19-setup-wizard-vendor-feed.png)

Where the export comes from — a watched folder, FTP, FTPS or SFTP — and which filenames
count. **Test the feed and read the headers** connects, lists the matching files, reads the
newest one, and then does the thing that saves the most time in this wizard: it **proposes
the column mapping from the file's real headers** and tells you how many usable residents
that mapping finds.

Getting the mapping wrong is the most common reason a cycle runs perfectly and creates
nobody, and the headers a vendor actually sends are rarely the ones in the sample.

### 5 · Schedule

![Schedule](screenshots/20-setup-wizard-schedule.png)

The two daily enrollment windows, how long an invitation stays valid, which channels it goes
out on (at least one must be on — Alocity rejects an invitation with neither), and how often
the vendor source is polled.

Both sweeps run once a day over **everyone still pending**, not just today's residents, so a
resident who was missed yesterday is picked up today. Alocity defines no required ordering
between the two calls, which is why the times are independent and may even be identical.
The sweeps are independent of the file poll on purpose too: a late export cannot stop
yesterday's residents being invited, and a failed sweep cannot stop residents being created.

### 6 · Review and save

![Review](screenshots/21-setup-wizard-review.png)

Everything about to be written, in one screen, followed by the three steps that come next:
preview a cycle, check the numbers, then go live and install the service. **Finish** writes
`config.json` and keeps a timestamped backup of whatever was there before.

---

## Dashboard

**Is it running, when does it next act, and what did it last do.**

![Dashboard](screenshots/01-dashboard.png)

### The banner

One of three, always: a red list of configuration problems that must be fixed before the
engine can run; an amber warning that this installation is LIVE and every cycle sends real
invitations to real residents; or a blue note that it is in dry run and the numbers are
genuine but nothing is written.

### The six cards

| Card | Reads |
| --- | --- |
| **Engine** | State and activity from the heartbeat, plus which process is running it |
| **Mode** | LIVE or DRY RUN |
| **Residents tracked** | How many residents this integration has created |
| **Awaiting selfie** | Invitations not yet sent, and how many went out today |
| **Awaiting credential** | Credentials not yet issued, and how many were issued today |
| **Last cycle errors** | Zero and "clean", or the count and the first message |

### Next scheduled runs

Five countdown clocks — file poll, selfie invitations, mobile credentials, scheduled cycle,
daily digest — each with the wall-clock time beneath it. These come from the running
engine's own clock, not from re-reading the configuration, so they are what will actually
happen. A clock that reads `—` says why: *automatic mode — not used*, *digest disabled*.

### Last cycle

The full record of the most recent pass: which file, when it finished, what triggered it,
how many rows were usable, how many were set aside, how many residents were created, how
many were already provisioned, how many removal candidates were seen, how long it took, and
any errors.

### Run something now

Manual runs use the same code path as the service and honour the same mode.

| Button | Does |
| --- | --- |
| **Preview next export** | Reads the export and the Alocity directory and reconciles them, then reports what *would* happen. Never writes, in any mode |
| **Run one cycle now** | A full ingest → reconcile → provision pass |
| **Send pending selfie invitations** | The selfie sweep, over everyone still pending |
| **Issue pending mobile credentials** | The credential sweep, over everyone still pending |
| **Test the Alocity connection** | Authenticates, reads the directory and reports what came back |

The first four run inside the engine, so start it here first (the header's **Start engine**)
— and since only one engine may hold the state lock, stop the service before you do. The
connection test needs nothing running.

### Last 30 days, and Activity

A day-by-day chart of residents created, invitations sent and credentials issued, with
lifetime totals beneath it; and the live event feed, colour-coded by kind, updating as the
engine works — whether the engine is in this process or in the service.

---

## Live transfer

**Has my list reached Alocity yet, how fast is it going, and how long is left.**

![Live transfer](screenshots/02-live-transfer.png)

### One colour per resident

| | Means |
| --- | --- |
| 🟢 **green** | Created in Alocity, invitation sent and credential issued |
| 🟡 **amber** | Created, still waiting on an invitation or a credential |
| 🔴 **red** | Something failed — the reason is written on the row |
| ⚪ **grey** | In today's export, not transferred yet |

A resident also goes red when their Alocity id is on the known-bad list, even with no error
of their own: that is the resurrected-record defect (see [About](#about)), and it will fail
every time a credential is attempted.

**Include the waiting export** reads the file at the vendor source and adds everyone in it
who is not yet in Alocity, so the grey rows are real names rather than a number. Search and
the filter dropdown (Everyone / Not transferred yet / Still enrolling / Failed / Fully
enrolled) narrow the list; failures always sort to the top.

### Progress and finish time

The bar and the estimate come from the running engine through the heartbeat file, so they
are identical whether the engine runs in this application or as the Windows Service.

The arithmetic is short: creating one resident costs **two** Alocity calls — create the
user, then associate them with the access group — and a sweep costs one. At the documented
100 requests a minute:

| Residents | Alocity calls | Time |
| --- | --- | --- |
| 500 | 1,000 | 10 minutes |
| 1,000 | 2,000 | 20 minutes |
| 4,500 | 9,000 | 90 minutes |

That is the ceiling. Once a run is under way the screen also measures the rate actually
being achieved and quotes the slower of the two, so a slow afternoon at Alocity makes the
estimate longer and never shorter.

### The throttle

The slider and the box are the same setting, `alocity_api.max_requests_per_minute`. The
table beside them shows what every other rate would be worth for the residents still
waiting — doubling the rate halves the wait, and nothing else changes.

Two things to know before raising it:

- **It only helps if Alocity has agreed to a higher limit for this account.** The client
  simply obeys whatever number is configured; set above what Alocity allows and you get 429
  responses and a slower run, not a faster one. The application warns when you go above 100.
- **Changing only the throttle is safe mid-backfill.** It is applied to the running client
  in place, without fetching a new access token — which matters, because a new token
  invalidates the old one and would abandon the run.

---

## Service

**Is the Windows Service installed and running, and when did each process actually fire.**

![Service](screenshots/03-service.png)

### Windows Service

| Row | Shows |
| --- | --- |
| **Status** | Not installed, Stopped, Running, Start pending… |
| **Process id** | The running service's PID |
| **Start type** | Automatic, if it was installed from here |
| **Recovery** | What Windows does after a crash — three restarts, sixty seconds apart |
| **Binary** | The exact executable Windows will launch |
| **Heartbeat** | How long ago the engine last published its status, and which runner wrote it |
| **Settings** | Whether the configuration file is being watched for changes |

**Install service** registers it, sets it to start at boot and configures the recovery
policy. **Start**, **Stop**, **Restart** and **Uninstall** do what they say. Each prompts
for elevation if the application is not already running as administrator.

Install it, then reboot the machine once and check this screen. That single test is the
difference between "it should come back after a power cut" and "it does".

### Run it from this application

For a machine where the service is not installed yet, or to rehearse a cycle with the log in
front of you. Only one of the two may run at a time — they share the state file lock, and
this panel says so plainly when the other holds it.

### Schedule

The same countdown clocks as the dashboard, taken from the engine rather than the
configuration.

### When things actually ran

Every cycle, sweep and per-resident action this installation has recorded, newest first,
with the exact moment each invitation went out. This is the screen to open when somebody
asks *"did the invitation go to this resident, and when?"* — the answer is a row, with a
timestamp, and it survives restarts.

### Windows event log

What Windows itself recorded about the service. This is where a failed *start* shows up —
the kind of failure that never reaches the application's own log, because the application
never got as far as writing one.

---

## Residents

**Everyone this integration provisioned, and what is still outstanding for each.**

![Residents](screenshots/04-residents.png)

The table comes from the local state file: email, name, Alocity id, when they were
provisioned, when the invitation went out, when the credential was issued, member number,
and the last error if there was one. Columns start at sensible widths and can be dragged.

**Load the Alocity directory** reads the real user list and lays it over the top. That does
two things: it fills in the names (the state file deliberately never stores them), and it
reveals anyone who exists in Alocity but was **not** created by this integration — those
rows appear greyed, with no provisioning date. Useful before turning deletion on, since
those are exactly the users the "only delete users we created" gate protects.

Filters: Everyone tracked · Awaiting a selfie invitation · Awaiting a mobile credential ·
Last action failed · On a known-bad Alocity record · In Alocity, not created here.

Selecting a resident fills the panel beneath with their full record, any known-bad warning,
the last error, and their action history from the run database.

| Button | Does |
| --- | --- |
| **Re-send the selfie invitation** | One `POST /selfie-invitation` for this resident |
| **Issue the mobile credential** | One `POST /mobile-credential/{userId}` |
| **Stop tracking locally** | Forgets the resident here. Does **not** delete anything in Alocity — it only removes them from the set this integration considers "ours", which is also what the second deletion gate uses |
| **Export CSV** | The whole table, as shown |

The three per-resident buttons need the engine running *in this application* — they take the
state lock, so stop the service first if it holds it.

---

## Vendor feed

**Where the daily export comes from, and whether today's arrived.**

![Vendor feed](screenshots/05-vendor-feed.png)

### Where the file comes from

Source is one of: a folder on this machine, FTP, FTPS or SFTP. Switching between them
changes nothing downstream — only the transport differs.

In FTP mode the connection fields appear: host, port, username, password, remote folder and
passive mode. **Test the connection** connects for real and reports what it found.

![Vendor feed over FTP](screenshots/06-vendor-feed-ftp.png)

> The connection to the vendor is **read-only in every mode**. It lists and retrieves; it
> never writes, moves, renames or deletes anything on their server. The optional
> "archive processed files" setting applies to a local watched folder only.
>
> Plain FTP sends the password and the resident list unencrypted. If the vendor offers FTPS
> or SFTP on the same server, use it — everything downstream is identical.

### Did today's file arrive?

A daily feed that quietly stops is the most common real fault, and nothing else notices it.
This panel answers it directly: today's file, the time it was expected by, the last file
received and when, the rows read, how many files have been processed, and how long silence
is tolerated before an alert goes out.

### Files at the source

The real listing, newest first, with each file marked *already processed* or waiting. The
next unprocessed file matching the pattern is the one the service will pick up.

### Which files, and how often

Filename pattern (glob), poll interval, file encoding, delimiter, archiving, and the
silence threshold that triggers a feed alert. **Save the feed settings** writes them; a
running service adopts them on its next poll, with no restart.

---

## Column mapping

**Which column in your file is which resident detail.**

![Column mapping](screenshots/07-column-mapping.png)

The plainest screen in the product, because everything else can be right and this one wrong,
and the result is a service that runs perfectly and creates nobody.

Down the left, the real column headers from the newest export. In the middle, real values
from that file. On the right, a dropdown of what each one actually is, in plain English —
*surname* is the **Last name**, *email addr* is the **Email address**. Anything left as
**Not used** is discarded when the file is read and never leaves the property.

**Detect automatically** proposes a mapping from the headers. **Read the newest export**
re-fetches the file (once — the preview is cached, so clicking around does not re-download
over FTP).

Beneath it, **What Alocity would receive**: the first few residents exactly as this mapping
would send them — four fields and nothing else. If those look right, the mapping is right.
The line under the preview reports how many usable residents the file yields and names
every row that was set aside, with the reason and the row number.

Four details are required — first name, last name, email address, phone number — and the
screen says so until all four are identified. Member number is optional and feeds the QR
credentials on [Tools](#tools).

---

## Settings

**Every value in `config.json`, with what it does and what it affects.**

![Settings](screenshots/08-settings.png)

The form is generated from the schema, so no setting can be missing from it and none can
drift out of step with the file. Twelve sections down the left; each field carries its own
explanation, the right kind of editor, its `config.json` path, live validation, and a note
about when the change takes effect.

Sections: Deployment · Execution mode · Vendor feed · Alocity API · Access group ·
Enrollment windows · Departures and deletion · Member number & QR · Alerts & digest ·
Status endpoint · Logging & history · Application.

**Show advanced settings** reveals the rarely-needed ones, which are hidden by default so
the everyday screen stays short. A field that does not apply to the current configuration —
FTP credentials while in local-folder mode, say — is disabled rather than removed, with a
tooltip saying it is not used with the current settings.

At the bottom: **Save changes**, **Revert**, and **Reset this section to defaults**.

### Raw JSON

![Raw JSON](screenshots/09-settings-raw-json.png)

The whole file at once, for the times when that is quicker than nine clicks. **Apply to the
form** parses it and pushes it into the form for validation before anything is saved,
**Reformat** tidies it, and **Reload from disk** discards what is on screen.

### Backups and tests

![Backups and tests](screenshots/10-settings-backups-and-tests.png)

**Prove it works before you rely on it** — three buttons that use the same code the service
does, against the settings currently shown in the form rather than the ones on disk:

- **Test the Alocity connection** — authenticates and reports the result
- **Test the vendor feed** — connects, lists, and reads the newest file
- **Send a test alert** — pushes a real message down the configured webhook or SMTP channel,
  because an alerting channel nobody has ever tested is not an alerting channel

Beneath, every configuration backup, taken automatically on each save, with one-click
restore.

---

## Logs

**The activity log, tailed live.**

![Logs](screenshots/11-logs.png)

One line per event, in a fixed shape — date, time, level, component, message — so it stays
greppable. Every line carries a short component name (`scheduler`, `provisioning`,
`alocity_client`, `vendor_source`), and a full cycle reports each fact exactly once.

| Control | Does |
| --- | --- |
| **File picker** | The current log, or any rotation generation still on disk |
| **Level** | ALL / DEBUG / INFO / WARNING / ERROR, matched on the level field rather than anywhere in the line |
| **Filter** | Show only lines containing this text |
| **Follow** | Keep scrolling as new lines arrive |
| **Reload**, **Open folder**, **Copy visible** | Re-read, show in the file manager, copy what is on screen |

The log rotates at 5 MB and keeps five generations, so it manages its own disk usage. Turn
on `logging.redact_emails` and addresses are written as `j***@example.com` — in every
component, including the ones that log the most.

An ordinary condition — no export waiting yet on a fresh install — is reported as a
sentence. A stack trace in this log means a real defect, not a state somebody has not
configured yet.

---

## API console

**One Alocity endpoint at a time, with the exact request and response.**

![API console](screenshots/12-api-console.png)

Pick an endpoint, fill in its fields, press **Send**. The panels on the right show the
request as sent — method, URL, headers with the bearer token masked — and the response in
full: status, timing, headers and raw body.

Ten endpoints: Authenticate · Get users (one page) · Get every user (all pages) · Get
groups · Create user · Associate user with group · Create selfie invitation · Create mobile
credential · Delete user · Raw request.

Read-only calls run immediately. Anything that writes shows what it is about to send and
asks first, and the Send button relabels itself to say so.

> Writes from this screen are **real**, whatever the execution mode says. Dry run governs
> the engine; this console is a manual tool and does what you tell it.

**Copy both for a support ticket** puts the request and the response on the clipboard
together, which is exactly what Alocity support will ask for. The History list keeps every
call made this session — click one to bring it back.

---

## Tools

### QR credentials

![QR credentials](screenshots/13-tools-qr-credentials.png)

Member numbers are six digits, always left-padded with zeros — `075235` — and a dependent
shares the primary's number with a single uppercase letter appended: `075235A`.

Type a number to preview its code and every representation of it at once: the member number,
the derived 36-bit card number, its hex and binary forms, how many of the 36 bits are used,
and what the QR itself encodes. Confirm the one your readers expect *before* generating a
batch, not after handing out four hundred cards.

The batch panel takes one number per line, or **Load from the waiting export** pulls every
member number out of the file at the vendor source. **Generate** writes one PNG per
resident, named after the resident rather than the number so a folder of codes is usable.
**Generate + contact sheet** adds a single printable sheet, and a CSV manifest goes out
alongside for whoever distributes them.

The layout — how many bits, where the facility code sits, what the QR encodes — is
configurable in Settings → Member number & QR, so it can be matched to Alocity's readers
without a code change.

> Reading, validating and rendering member numbers is finished. What is still open is
> which field on Create User should carry the number to Alocity; name it in Settings and it
> ships on the next cycle.

### Maintenance

![Maintenance](screenshots/14-tools-maintenance.png)

**Self-test** builds a throwaway installation, starts a built-in mock Alocity API, and
drives a complete dry run and live run through it — ingestion, reconciliation, user
creation, both sweeps, idempotency and state. Twenty-one checks, nothing real read or
written.
If it passes, everything except your own credentials and connectivity is known good. This is
the first thing to run on a machine that is behaving strangely.

**State file** — the service's memory: which residents this integration created, which
exports have been processed, which sweeps have already run today. View it, back it up, open
its folder, or **Forget processed files** to make the service pick up an export it has
already handled.

> Losing the state file is recoverable — Alocity remains the authority on who exists — but
> it costs the record of which residents are "ours", which is what the second deletion gate
> relies on.

**Run history** — the local database behind the dashboard chart and the Service timeline.
Prune it to the retention window, or export the cycle history to CSV.

**Folders** — one click each to the installation, logs, exports and configuration backups.

---

## About

![About](screenshots/15-about.png)

Version, and every path this installation uses: configuration, state, log, run history, the
executable, and whether it is running packaged or from source. When two people are looking
at what they think is the same installation, this screen settles it.

Below that, two panels that are here on purpose rather than only in a document nobody opens:

**Known issues** — things found during the proof of concept that cannot be fixed from this
codebase. The important one: Alocity's delete behaves as a *soft* delete. Creating a user
afterwards with the same email address — or a different email but the same phone number —
returns the same internal user id as the deleted record. That resurrected record succeeds at
Create User, group association and Create Selfie Invitation every time, but permanently
fails Create Mobile Credential with `error_user_not_updated`. Only Alocity can repair it.
This application detects it and flags every resident who lands on such an id, and the
reliable avoidance is not to delete residents in the first place — which is why deletion
ships turned off behind two gates.

**Open items** — each question carried forward from the specification, and where it now
stands.

---

## Which screen do I want?

| Question | Screen |
| --- | --- |
| Is anything down right now? | The **connection lights** in the sidebar, from any screen |
| Is it running? | **Dashboard** — engine state and the next scheduled run |
| Has my list reached Alocity? | **Live transfer** — green, amber, red, grey |
| How long will the backfill take? | **Live transfer** — progress bar and finish time |
| Can I make it go faster? | **Live transfer** — the throttle, and what each rate is worth |
| Did the invitation reach this resident, and when? | **Service** → *When things actually ran* |
| Who is still pending? | **Residents**, filtered to awaiting an invitation or a credential |
| Why was this resident not created? | **Column mapping** — the set-aside rows, with the reason |
| Did today's file arrive? | **Vendor feed** — *Did today's file arrive?* |
| Is the vendor's server reachable? | **Vendor feed** → *Test the connection* |
| Is my column mapping right? | **Column mapping** → *What Alocity would receive* |
| Will it keep running when I close the window? | The **Windows Service** light — green means yes |
| Will it survive a reboot? | **Service** → *Install service*, then reboot and check |
| Change a setting | **Settings**, **Vendor feed** or **Column mapping** — a running service adopts it on the next poll |
| Alocity rejected something | **API console** → *Copy both for a support ticket* |
| Print QR credentials | **Tools** → *QR credentials* |
| Is this installation sound? | **Tools** → *Run the self-test* |
| Which config file is this? | **About**, or the status bar |

---

Related: [OPERATIONS.md](OPERATIONS.md) for running it day to day, [CONFIGURATION.md](CONFIGURATION.md)
for every setting, [INSTALL.md](INSTALL.md) for deployment, and
[API_REFERENCE.md](API_REFERENCE.md) for what is sent to Alocity.

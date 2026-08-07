# Alocity Link — operations

The service is silent when healthy. This is how to tell that it is, and what to do when it
is not.

---

## Settings change while it runs

The service watches `config.json`. Save a change from the desktop application — a new
enrollment time, a different column map, live mode, new FTP credentials — close the
application, and the service adopts it on its next poll. There is no restart and no gap in
coverage.

A reload only ever happens *between* cycles, never during one. A file that does not
validate is refused: the service keeps running on what it already had, logs why, and tries
again when the file changes next. So a half-typed FTP host cannot take a working
installation down.

Every reload is logged with exactly what changed (secrets masked), appears in the activity
feed, and is recorded in the run history:

```
2026-08-07 09:14:02 WARNING  alocity_link.scheduler: Configuration reloaded —
                             enrollment_timing.selfie_invitation_time: '08:10' -> '09:00'
```

The one thing that does *not* follow the file is a mode forced on the command line:
`--dry-run` stays a dry run for the life of that process, whatever the file later says.

## The daily file

Set **Vendor feed → Today's file should be here by** to the time the vendor's daily drop is
expected. If nothing has been processed by then, the service raises an anomaly, says so in
the activity feed and the log, and — with alerting on — sends one message. Once a day, not
once a poll.

This matters because the failure mode of a daily feed is *silence*: nothing errors, the
service looks perfectly healthy, and residents simply stop being created. Without an
expected time there is nothing to notice.

The Vendor feed screen answers the same question at a glance: **Today's file — arrived** or
**not yet**, with the expected time beside it and the word *overdue* once it has passed.

## The daily rhythm

| When | What happens |
| --- | --- |
| Every 60 seconds | The vendor source is checked for a new export. A file that lands at 02:00 is picked up at 02:00. |
| When a new file appears | Ingest → reconcile → (removal, if enabled) → create and group new residents. Immediately. |
| 08:10 daily | Selfie invitations go out to everyone still pending — not just today's residents. |
| 08:15 daily | Mobile credentials are issued to everyone still pending. |
| 09:00 daily, if enabled | The digest message summarising the last 24 hours. |

The file poll and the two sweeps run on independent schedules **on purpose**. If the export
is late, malformed or never arrives, the sweeps still run for anyone pending from a previous
day. If a sweep fails, resident creation keeps working. Neither can block the other.

The state file records the date each sweep last fired, so a sweep runs at most once per day
no matter how many times the service polls, restarts or is run by hand. No resident ever
receives a duplicate invitation.

---

## How long a transfer takes

The arithmetic is short enough to do in your head, which is why the **Live transfer** screen
shows it rather than a spinner.

Creating one resident costs **two Alocity calls** — create the user, then associate them
with the access group. A sweep costs one call per resident. The account is rate limited, at
a documented **100 requests a minute**, and the client obeys that limit rather than being
throttled by Alocity.

| Residents | Alocity calls | At 100 / min | At 200 / min | At 300 / min |
| --- | --- | --- | --- | --- |
| 500 | 1,000 | 10 minutes | 5 minutes | 3 minutes |
| 1,000 | 2,000 | 20 minutes | 10 minutes | 7 minutes |
| 4,500 | 9,000 | 90 minutes | 45 minutes | 30 minutes |

So a full Williams Island backfill is about an hour and a half at the default limit. That is
the *ceiling*: once a run is under way the screen also measures the rate actually being
achieved, and quotes the slower of the two — a slow afternoon at Alocity makes the estimate
longer, never shorter.

### Changing the throttle

`alocity_api.max_requests_per_minute`, on **Live transfer** or in **Settings**. Raising it
only helps if **Alocity has agreed to a higher limit for this account** — the client simply
obeys whatever number is configured, and a limit set above what Alocity allows produces 429
responses and a slower run, not a faster one.

Changing only the throttle is applied to a running engine in place, without acquiring a new
access token. That matters because **a new token invalidates the old one**: a re-authentication
part-way through a backfill would abandon the run. Any other API setting does rebuild the
client, so change those between runs.

A backfill interrupted for any reason — a stop, a restart, a power cut — resumes where it
left off. The export is not marked as processed until it has been worked through in full,
and every resident already created is remembered in the state file, so nobody is created
twice and nobody is skipped.

---

## The access token

`POST /accesstoken` exchanges the long-lived access key for a JWT that lasts about an hour.
**Alocity keeps exactly one token valid per account**: issuing a new one silently
invalidates whoever was holding the last. Everything below follows from that single fact.

**One token is fetched and reused.** Not one per cycle, not one per screen, and never one
per call. A 4,500-resident backfill is roughly 9,000 requests on a single token. A
replacement is taken only once the held one is within two minutes of expiring, which is why
a ninety-minute backfill costs two tokens and an ordinary day costs a handful.

**The desktop application shares one token across every screen.** The connection lights, the
Settings and Dashboard test buttons, the directory load on Residents, the setup wizard and
the API console all draw on the same one. Testing the connection twice in a row costs
nothing the second time — it reuses what is already held and simply confirms it still works.

**Nothing takes a token while an engine is running.** If the service — or a run started from
the window — holds the token, the application will not authenticate at all. Press a test
button then and it says so, and points at the Alocity connection light, which reports what
the running engine is seeing for free. `AlocityLink.exe check` behaves the same way and skips
the Alocity half rather than breaking a live cycle.

The one deliberate exception is **API console → Authenticate**, whose entire purpose is to
show the `/accesstoken` exchange. It does take a fresh token, and it is still refused while
an engine is running.

### When the count climbs

The heartbeat records how many tokens the current run has taken, and the Alocity light
shows it. One is normal. Two on a long backfill is normal. **More than that means something
else is authenticating against this account** — a second copy of the application, a
colleague's machine, another integration, or a script — and each time it does, this run's
token dies and has to be replaced. The light turns amber and says "token contested"; the log
carries the matching line:

```
2026-08-07 10:22:14 WARNING alocity_client 401 on POST /user with 41m left on the token —
                            it was invalidated early, most likely because something else
                            authenticated against this account.
```

The run recovers each time — it takes a new token and retries — so this shows up as a slow,
noisy backfill rather than a failed one. It is still worth tracking down.

---

## Checking on it

| Task | How |
| --- | --- |
| Is anything down? | The three **connection lights** in the sidebar — vendor feed, Alocity, Windows Service — visible from every screen. Hover for the detail, click to go to the screen that can fix it. |
| Will it keep syncing when the window is closed? | The **Windows Service** light. Green means the service is running and does not need the window open; grey means nothing will run once you close it. |
| Is it running? | The **Live transfer** screen and the state pill in the header. Or `sc.exe query AlocityLink`. Or `AlocityLink.exe status`. |
| Has my list reached Alocity yet? | **Live transfer** — green is in and enrolled, amber is created and still enrolling, red needs attention, grey has not been transferred yet. Press "Include the waiting export" to see the residents still to come. |
| How much longer will the backfill take? | **Live transfer** — the progress bar and finish time come from the running engine, so they are the same whether it runs in the application or as the service. |
| What has it been doing? | The **Service** tab timeline, or `logs\alocity_link.log`. Every cycle writes a summary line. |
| When did the invitations go out? | The **Service** tab timeline names every resident and the exact moment. |
| Who is still pending? | **Residents**, filtered to "Awaiting a selfie invitation" or "Awaiting a mobile credential". |
| Change a setting | **Settings**, **Vendor feed** or **Column mapping**, then Save. A running service picks the change up on its next poll — no restart, no reinstall, no code change. |
| Stop it | **Service** tab → Stop, or `Stop-Service AlocityLink`. |
| Is the installation itself sound? | `AlocityLink.exe verify` — 21 checks against a built-in mock, touching nothing real. Also under Settings → Diagnostics. |
| Does the real Alocity account work? | `AlocityLink.exe livecheck --email you@example.com` — see below. |
| Get the member numbers out | **Residents → Export CSV**. Columns, order and headings are set in Settings → Resident export. |
| Investigate an API problem | The **API console**, or `AlocityLink.exe api`. Both show the exact raw request and response. |

### Proving the real account

`verify` proves the pipeline against a built-in mock. What it cannot prove is that *this*
account, with *these* credentials, behaves the same way. That is what `livecheck` is for:

```powershell
AlocityLink.exe livecheck --email you@example.com --phone +19545550100
```

It walks the whole API surface in the order the product uses it — authenticate, read the
directory, read and resolve the access groups, create a user, associate them with the group,
send a selfie invitation, issue a mobile credential, confirm one token covered all of it —
and then **deletes the user it created**, so the account is left exactly as it was found.

Three things worth knowing before running it:

- **It writes to the live account.** The invitation genuinely arrives at the address you
  give it. It says so and asks for a typed confirmation first; `--yes` skips that for
  scripted runs, and `--read-only` stops after the three read steps and writes nothing.
- **Cleanup runs even when a step fails.** A check that left a stray resident behind every
  time something went wrong would be worse than no check. If the deletion itself fails, the
  output names the user id that needs removing.
- **The test user is unmistakeable.** It is created as
  `you+alocity-link-livecheck-<timestamp>@…`, so an abandoned one is obvious and repeated
  runs never collide on Alocity's uniqueness rules.

It refuses to run while the service holds the token, for the same reason everything else
does.

### Monitoring from something else

Turn on the status endpoint (Settings → Status endpoint) and point whatever already watches
the site at:

```
http://127.0.0.1:8787/health     200 while healthy, 503 otherwise
http://127.0.0.1:8787/status     the full runtime status as JSON
http://127.0.0.1:8787/metrics    Prometheus text format
```

It exposes no resident data — only counts, timings and health. It binds to localhost by
default; change the bind address only if a monitoring system needs to reach it from another
machine.

### Being told rather than looking

Settings → Alerts and digest. A webhook (Microsoft Teams and Slack incoming webhooks are
both understood natively) or SMTP, on:

- a cycle that failed
- authentication that failed
- **a feed that has gone quiet** — the most common real fault is a daily export that simply
  stopped arriving, and nothing else notices that

Plus an optional daily digest, which is the cheapest way to know it is still alive.

---

## The log

`logs\alocity_link.log`, rotating at 5 MB and keeping five generations, so it manages its
own disk usage. Tail it live on the **Logs** tab, filtered by level and searchable.

In dry-run, intended actions are written with a `[DRY RUN]` prefix, which makes a dry-run
log a precise preview of what a live run would do.

A normal cycle looks like this — one line per fact, one line per resident:

```
2026-08-07 02:00:04 INFO    scheduler      Alocity Link 1.0.0 starting for Williams Island
                                           — service, ftp, timezone America/New_York.
2026-08-07 02:00:04 WARNING scheduler      DRY RUN — reads are real, every write is
                                           withheld. Nothing reaches a resident.
2026-08-07 02:00:05 INFO    alocity_client Authenticated with Alocity (JWT acquired).
2026-08-07 02:00:06 INFO    scheduler      Processing vendor file: WI_EXPORT_20260806.csv
2026-08-07 02:00:06 WARNING scheduler      Parsed WI_EXPORT_20260806.csv: 4491 usable,
                                           1 set aside — row 812 (no email address)
2026-08-07 02:00:09 INFO    alocity_client Read 4488 Alocity user(s).
2026-08-07 02:00:09 INFO    scheduler      Reconciliation: 3 new, 4488 already provisioned,
                                           0 removal candidates, 1 skipped rows
2026-08-07 02:00:10 INFO    provisioning   Created Jane Doe <jane.doe@example.com>
                                           — id 8f14e45f-ceea-467a-9f1b-2c3d4e5f6a7b, group 765
2026-08-07 02:00:11 INFO    scheduler      Cycle complete for WI_EXPORT_20260806.csv
                                           — created 3, 4488 already provisioned,
                                           1 row(s) set aside (7.2s)
2026-08-07 08:10:00 INFO    provisioning   Selfie sweep: 3 resident(s) pending,
                                           invitations valid 7 day(s).
2026-08-07 08:10:01 INFO    provisioning   Invitation sent to jane.doe@example.com
```

(Wrapped here for the page; each entry is one line in the file.)

Three things about it are deliberate:

- **One line per resident, not two.** Creating a user and putting them in the access group
  is one act. A 4,500-resident backfill logs 4,500 lines, not 9,000.
- **A dry run says "would create".** Nothing was created, and the log should not imply
  otherwise.
- **An idle service is silent.** A poll that finds no new file writes nothing at all, so
  anything in the log is something that happened.

During a long backfill a progress line appears every hundred residents, so an hour-long
run is neither silent nor a wall of names with no sense of how far through it is.

`skipped_rows: 1` is worth noting: one row had no email address or no name and was set
aside, with its line number recorded earlier in the log. The other rows processed normally.

---

## Troubleshooting

| Symptom | Cause and fix |
| --- | --- |
| `Config error: … access_key is not set` | `config.json` still has a placeholder. Settings → Alocity API. |
| `Config error: … base_url ends in '/accesstoken'` | The token endpoint's full URL was pasted into the base-URL field. Use the base only. |
| `FAILED to start: Another … process already has … open` | Two instances. Only one may hold the state file — stop the service before running the engine from the application, and vice versa. |
| `error_accesskey_is_inactive` | The key was deactivated on Alocity's side, most often because someone used "Reissue Access Key" in the portal — which deactivates every other key on the account. Nothing to fix here. |
| "The service is running and holds the Alocity access token" | Not a fault — the guard working. Only one token is valid per account, so the application will not take one while the service is using it. Read the Alocity connection light instead, or stop the service first. |
| The Alocity light says "token contested" | Something else is authenticating against this account and invalidating this run's token. Look for a second copy of the application, another machine, or another integration using the same access key. |
| Repeated `401` in the log with time left on the token | The same cause as above. The run recovers each time, so the symptom is a slow, noisy backfill rather than a failed one. |
| HTTP 401 with a plain-text `Unauthorized access` body | An account-level permissions state on Alocity's side. Observed once during the POC and it cleared on its own. See [API_REFERENCE.md](API_REFERENCE.md#known-issues). |
| `error_user_not_updated` on a mobile credential | The resurrected-record defect. Check Residents → "On a known-bad Alocity record". Only Alocity can repair it; face enrollment is unaffected. |
| `error_phonenumber_invalid_format` | Should not occur — every number is normalized to E.164 on the way in. If it does, the raw value did not look like a usable number; check the export. |
| `error_phone_number_used_on_same_account` | Another Alocity user — possibly a soft-deleted one still holding the number — already has that phone number. |
| `Could not find an Alocity group named '…'` | The group name does not match any group on the account. The error lists the ones it found; or set the numeric ID directly, which is the more predictable option. |
| `The export … is missing a mapped column for …` | The export's headers changed. Settings → Vendor feed → Column mapping. The error lists every header it actually found. |
| Skipped rows in the cycle summary | Those rows had no email, no name, or an unusable phone number. The log names the row numbers and the reason for each. |
| "New" is always zero | Almost always the column map not matching the real export. Run `AlocityLink.exe preview` to see the headers it found. |
| Residents are not receiving invitations | Check the enrollment times, and the machine's clock and timezone. Sweeps fire once per configured time per day. |
| The service starts then stops immediately | Usually a configuration error. Run `AlocityLink.exe --once --dry-run` in a console to see the message directly instead of hunting through Event Viewer. |
| The dashboard says "stopped" but the service is running | The heartbeat is older than three minutes. Check the log for a stuck cycle; a very large backfill can hold the engine busy for a long time, but it publishes progress as it goes. |

---

## Backups

Include in whatever backup covers the machine:

- **`config.json`** — holds the Alocity access key and the vendor credentials. Protect it
  with normal Windows file permissions.
- **`state\state.json`** — losing it is recoverable, but it costs the record of which
  residents this integration created, which is what the second deletion gate depends on.

Every save from the application already keeps a timestamped copy of the previous
configuration under `config_backups\`, restorable in one click from Settings → Backups and
tests.

---

## Who watches it

Somebody should know where the log lives and roughly what a normal cycle looks like. The
cheapest arrangement is the daily digest to a shared mailbox: one message a day, and its
absence is itself a signal.

---

Every screen in the desktop application, control by control, with a screenshot of each:
**[GUI_GUIDE.md](GUI_GUIDE.md)**.

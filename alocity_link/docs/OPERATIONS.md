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

## Checking on it

| Task | How |
| --- | --- |
| Is it running? | The **Dashboard** — engine state, and a live countdown to every scheduled moment. Or `sc.exe query AlocityLink`. Or `alocity-link status`. |
| What has it been doing? | The **Service** tab timeline, or `logs\alocity_link.log`. Every cycle writes a summary line. |
| When did the invitations go out? | The **Service** tab timeline names every resident and the exact moment. |
| Who is still pending? | **Residents**, filtered to "Awaiting a selfie invitation" or "Awaiting a mobile credential". |
| Change a setting | **Settings**, **Vendor feed** or **Column mapping**, then Save. A running service picks the change up on its next poll — no restart, no reinstall, no code change. |
| Stop it | **Service** tab → Stop, or `Stop-Service AlocityLink`. |
| Is the installation itself sound? | `alocity-link verify` — 19 checks against a built-in mock, touching nothing real. Also on the Tools tab. |
| Investigate an API problem | The **API console**, or `api_tester.bat`. Both show the exact raw request and response. |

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

A normal cycle looks like this:

```
2026-08-06 08:09:58 WARNING  alocity_link.scheduler: Running in DRY-RUN mode (config.json
                             execution_mode.mode) — no real Alocity writes will occur.
2026-08-06 08:09:59 INFO     alocity_link.alocity_client: Authenticated with Alocity (JWT acquired).
2026-08-06 08:10:01 INFO     alocity_link.scheduler: Processing vendor file: WI_EXPORT_20260806.csv
2026-08-06 08:10:04 INFO     alocity_link.reconciliation: Reconciliation: 3 new, 4488 already
                             provisioned, 0 removal candidates
2026-08-06 08:10:04 INFO     alocity_link.provisioning: [DRY RUN] Would CREATE user Jane Doe
                             <jane.doe@example.com> phone=+19545550143, then associate with group 765
2026-08-06 08:15:00 INFO     alocity_link.scheduler: Cycle complete: {'filename':
                             'WI_EXPORT_20260806.csv', 'new_users_created': 3,
                             'already_provisioned': 4488, 'removal_candidates': 0,
                             'skipped_rows': 1}
```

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
| HTTP 401 with a plain-text `Unauthorized access` body | An account-level permissions state on Alocity's side. Observed once during the POC and it cleared on its own. See [API_REFERENCE.md](API_REFERENCE.md#known-issues). |
| `error_user_not_updated` on a mobile credential | The resurrected-record defect. Check Residents → "On a known-bad Alocity record". Only Alocity can repair it; face enrollment is unaffected. |
| `error_phonenumber_invalid_format` | Should not occur — every number is normalized to E.164 on the way in. If it does, the raw value did not look like a usable number; check the export. |
| `error_phone_number_used_on_same_account` | Another Alocity user — possibly a soft-deleted one still holding the number — already has that phone number. |
| `Could not find an Alocity group named '…'` | The group name does not match any group on the account. The error lists the ones it found; or set the numeric ID directly, which is the more predictable option. |
| `The export … is missing a mapped column for …` | The export's headers changed. Settings → Vendor feed → Column mapping. The error lists every header it actually found. |
| Skipped rows in the cycle summary | Those rows had no email, no name, or an unusable phone number. The log names the row numbers and the reason for each. |
| "New" is always zero | Almost always the column map not matching the real export. Run `alocity-link preview` to see the headers it found. |
| Residents are not receiving invitations | Check the enrollment times, and the machine's clock and timezone. Sweeps fire once per configured time per day. |
| The service starts then stops immediately | Usually a configuration error. Run `alocity-link --once --dry-run` in a console to see the message directly instead of hunting through Event Viewer. |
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

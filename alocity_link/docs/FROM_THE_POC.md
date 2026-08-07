# From the proof of concept to the product

The Williams Island Link proof of concept (spec v5, 6 August 2026) proved the hard part:
every one of the seven Alocity endpoints working end to end against the live API, and a
pipeline that could run unattended on a Windows machine.

This is that engine, rebuilt as a product — same behaviour where the POC had established
what works, with everything a product needs around it.

---

## What is unchanged, deliberately

These were proven live and are reproduced exactly:

- **The six operating phases** — startup and authentication, ingestion, reconciliation,
  removal, provisioning, and the idle/daily loop.
- **Email as the only reconciliation key**, lower-cased on both sides.
- **Phone numbers normalized to E.164 on the way in**, because Alocity's validator rejects
  the dashed form even though its own documentation shows it.
- **The full Alocity directory re-read every cycle**, so the service recovers if the state
  file is lost or the installation moves.
- **One token per run**, since generating a new one invalidates the previous one.
- **The retry ladder** — 401 re-authenticate once and retry, 429 honour `Retry-After`,
  business rejections never retried.
- **Proactive client-side rate limiting** to the account's documented limit.
- **Dry-run as the shipped default**, with `[DRY RUN]` in the log making it a precise
  preview of a live run.
- **Two independent deletion gates**, both closed, and the second one guaranteeing the
  integration never touches a user it did not create.
- **Per-resident error isolation** inside the daily sweeps.
- **Atomic state writes and the single-instance lock.**
- **Known-bad-id detection** for the resurrected-record defect.
- **The two rules** — one door to Alocity, one door to state.

## What is new

### The product surface

| | |
| --- | --- |
| **Desktop application** | Eleven screens in three groups — Operate (dashboard with live countdown clocks, live transfer, service, residents), Set up (vendor feed, column mapping, settings) and Diagnose (logs, API console, tools, about). |
| **Column mapping screen** | The real columns from the real file, in plain English — *surname* is the Last name — with sample values beside each and a preview of exactly what Alocity would receive. A wrong column map is the one mistake that produces a service which runs perfectly and creates nobody. |
| **Vendor feed screen** | The FTP/FTPS/SFTP connection, a test button, the remote listing with the next file marked, and "did today's file arrive?". |
| **Setup wizard** | Opens itself on a first run; tests each connection from the step that configures it, and proposes the column mapping from the export's real headers. Always finishes in dry-run mode. |
| **Every setting editable** | Generated from the schema, so the form can never be missing a key. Live validation, inline explanations, a raw JSON tab, and a backup on every save. |
| **Settings → Background** | Install, start, stop, restart, uninstall, with elevation handling; status, PID, start type, recovery policy, heartbeat age, and the Windows event log. |
| **Clocks** | Live countdowns to the next poll, the next selfie sweep, the next credential sweep, the next scheduled cycle and the next digest — computed from configuration even when nothing is running. |
| **Timeline** | When each process actually ran, down to the individual invitation and the resident it went to. |
| **Application icon and theme** | A generated Alocity mark, dark and light themes, tray icon, and a drop-in slot for official artwork. |
| **Packaged executables** | Three EXEs from one build, an Inno Setup installer, and CI that produces both. |

### Engine improvements

| | |
| --- | --- |
| **FTPS and SFTP** | Alongside FTP and the watched folder, with a one-click connection test. |
| **Truncated-export guard** | A cycle refuses to delete when an export makes too much of the directory look departed, when it is implausibly small, or beyond a per-cycle ceiling. The POC's stated risk, now enforced rather than documented. |
| **Dry run leaves the file unprocessed** | So switching to live picks up the same export for real, instead of skipping it as already seen. |
| **Duplicate emails within one file** | Set aside with a reason, rather than causing a rejected create. |
| **Unusable phone numbers** | Set aside and reported at parse time, rather than failing per resident at the API. Optional. |
| **Delimiter detection** | Comma, semicolon, tab or pipe. |
| **Immediate enrollment with quiet hours** | For spec v5 open item #1, if waiting for the next morning is not what Williams Island wants. |
| **36-bit QR credentials** | The member number folded into Alocity's 36-bit card number — 075235A becomes 7523501 — shown in decimal, hex and binary with the bits used. The width, the layout, the facility code and what the QR encodes are all settings, because the exact layout is still to be confirmed. |
| **Settings without a restart** | The service watches config.json and adopts a valid change on its next poll — a new enrollment time, a new column map, live mode, new FTP credentials. An invalid file is refused and the service keeps running on what it had. |
| **Daily-delivery watch** | Tell it when the vendor's daily file is due; if nothing has arrived by then it says so, once, that morning. |
| **Self-test** | `AlocityLink.exe verify` drives a complete dry run and live run through a throwaway installation against the built-in mock, in about a second. |
| **Alerting** | Webhook (Teams and Slack) or SMTP on cycle failure, authentication failure, and a feed that has gone quiet — plus a daily digest. |
| **Status endpoint** | `/health`, `/status` and Prometheus `/metrics` on localhost. |
| **Run history** | Every cycle and every per-resident action in SQLite, behind the chart, the timeline and the CSV exports. |
| **Heartbeat file** | How the desktop application sees a service running in another process, with no IPC and nothing listening on a socket. |
| **Mock Alocity API** | The whole product demonstrable and testable without a live account — including the resurrected-record defect, reproduced on purpose. |
| **Tests** | 28 in the POC; 295 here, including full cycles over real HTTP against the mock and over real FTP against an in-process server. |

## Where the open items stand

| # | Item | Status |
| --- | --- | --- |
| 1 | Enrollment ordering and timing | **Implemented** as two independent daily windows, with an immediate-enrollment option and quiet hours. Needs confirmation that waiting is the wanted behaviour. |
| 2 | Vendor FTP connection details | **Ready and now tested.** FTP, FTPS and SFTP are implemented, testable from the application, and exercised end to end against a real FTP server in the test suite — listing, MLSD fallback, retrieval, byte-order marks and full cycles. Only the host, port and credentials from Jonas are outstanding. |
| 3 | Authentication and token expiry | **Resolved.** |
| 4 | The default access group | **Resolved for the POC** (765, "WI MEMBERS"). Confirm before a real rollout. |
| 5 | Hosting and restart after power loss | **Resolved** — Windows Service, automatic start, automatic restart, installable and verifiable from Settings → Background. |
| 6 | Residents who leave | **Resolved** — two gates, a per-cycle ceiling, and the truncated-export guards. |
| 7 | Member number and QR ownership | **Half built.** Generation ships, including the 36-bit card number in decimal, hex and binary. Which field on Create User carries the number, and which representation the readers expect, are both settings away. |

## What still needs an answer from Alocity

1. **Which field on Create User carries the member number** (open item #7). Name it in
   Settings and it ships on the next cycle.
2. **The resurrected-record defect** — deleted users cannot be re-credentialed. Only Alocity
   can repair an affected record. See [API_REFERENCE.md](API_REFERENCE.md#known-issues).
3. **A confirmed access group** for the live rollout, and whether the rate limit can be
   raised temporarily for the initial backfill.

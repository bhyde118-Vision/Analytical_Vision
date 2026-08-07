# Alocity Link — developer guide

For whoever maintains this next.

---

## The shape of it

```
vendor export ──▶ vendor_source ──▶ reconciliation ──▶ provisioning ──▶ alocity_client ──▶ Alocity
                       │                   ▲                 │
                       │                   │                 ▼
                       └──────────── state_store ◀───────────┘
                                           ▲
                    scheduler ─────────────┘   runtime.py ──▶ heartbeat ──▶ gui / status_server
```

| Module | Owns |
| --- | --- |
| `cli.py` | The command line. Pins the working directory, loads and validates configuration, then runs one cycle or the persistent loop. |
| `service/windows_service.py` | The Windows Service wrapper. The same code path, driven by the SCM. Always loops; reads dry-run/live on every start. |
| `config.py` | Loading and validating `config.json`, failing fast with a message that names the key at fault. |
| `schema.py` | Every setting: type, default, help, validation rules. The single source of truth. |
| `vendor_source.py` | File discovery for folder/FTP/FTPS/SFTP, CSV parsing, column mapping, phone normalization, and the rules for setting rows aside. |
| `reconciliation.py` | A pure function: vendor records plus Alocity users in, three lists out. No network, no disk. |
| `provisioning.py` | Those lists turned into API calls. Owns the dry-run guard, per-resident error isolation and known-bad-id detection. |
| `alocity_client.py` | The only module permitted to talk to api.alocity.com. One method per endpoint. Owns the token, the envelope, the rate limiter, the 401 retry and the 429 back-off. |
| `state_store.py` | The memory that survives a restart, plus the exclusive lock that stops two instances. |
| `scheduler.py` | The conductor: one cycle, and the persistent loop with its independent schedules. |
| `runtime.py` | The heartbeat file — how anything outside the process sees what the engine is doing. |
| `connectivity.py` | The three connection lights: derived free from the heartbeat when something is running, probed directly when nothing is. Owns the rule that this process must not take an Alocity token while another engine holds one. |
| `transfer.py` | Pure arithmetic: how many Alocity calls are left, how fast they are going, and when the run will finish. |
| `history.py` | Run history and the per-resident audit trail (SQLite). |
| `notifications.py` | Webhook and SMTP alerting, and the daily digest. |
| `status_server.py` | `/health`, `/status`, `/metrics` on localhost. |
| `qr.py` | Member-number QR credentials. |
| `credentials.py` | Member number to 36-bit card number, in whichever layout is configured. |
| `selftest.py` | The shipped self-test: a full pipeline run against the in-process mock, in a temporary root. |
| `gui/` | The desktop application. Never calls Alocity directly — it goes through the same modules the service uses. Every screen is documented in [GUI_GUIDE.md](GUI_GUIDE.md). |
| `tools/` | The standalone API tester, and the mock Alocity API. |

## The two rules

**Rule 1 — one door to Alocity.** Nothing outside `alocity_client.py` calls
api.alocity.com. Every new endpoint goes through that module, which is what keeps
authentication, retries, rate limiting and the response envelope in exactly one place.

**Rule 2 — one door to state.** Nothing outside `state_store.py` reads or writes
`state.json`. Every new piece of remembered state goes through that module, which is what
keeps crash-safety and the single-instance lock in exactly one place.

These two rules are why the rest of the codebase is small. Reconciliation is a pure
function that can be tested exhaustively without a network. Provisioning is a thin
translation layer. The scheduler is mostly control flow. All the genuinely difficult
behaviour — retries, throttling, atomic writes, locking — is concentrated where it can be
reasoned about once.

---

## Adding a setting

Add one `Field` to the right `Section` in `schema.py`. That is the whole change:

- it appears in `default_config()` and therefore in `config.example.json`
- it appears in the desktop Settings screen, with the right editor, its help text, and its
  advanced/safety flags
- it is type- and range-validated
- it appears in `docs/CONFIGURATION.md` after running the generator

If it needs a rule that is more than a type or a range, add it to the matching
`_validate_*` function in `config.py` and return an `Issue` naming the key.

```bash
PYTHONPATH=src python docs/generate_config_reference.py
```

## Adding an endpoint

1. One method on `AlocityClient`, going through `self._request`.
2. Call it from `provisioning.py`, behind `if self.dry_run:`.
3. Add it to `ENDPOINTS` in `gui/pages/api_console.py` and the menu in `tools/api_tester.py`.
4. Teach `tools/mock_alocity.py` to answer it, so the tests can exercise it.
5. Add tests: the happy path, one `hasErrors` rejection, and whatever specific event code
   the endpoint can return.

## Adding a screen

A page is a `QWidget` with `title` and `subtitle` attributes, taking an `AppContext`. Add it
to `PAGES` in `gui/main.py`. Use `Task.submit(...)` for anything that touches the network or
the disk — the interface thread must never block. Take colours from
`theme.colours(context.theme)` rather than hard-coding them, so both themes keep working.

---

## Testing

```bash
pip install -r requirements.txt pytest pytest-cov pyftpdlib
PYTHONPATH=src pytest -q                       # 295 tests
PYTHONPATH=src pytest --cov=alocity_link       # with coverage
QT_QPA_PLATFORM=offscreen PYTHONPATH=src pytest tests/test_gui.py
```

Every test is fully mocked and safe to run anywhere — none of them touch a real Alocity
account, and each runs against a throwaway installation root, so nothing can reach a real
`config.json`, state file or log.

| File | Covers |
| --- | --- |
| `test_config.py` | Defaults, merging, every validation rule, save/load, redaction |
| `test_vendor_source.py` | Phone and member-number normalization, parsing, column mapping, the skip rules, the transports |
| `test_reconciliation.py` | The three-way diff, both deletion gates, the truncated-export guards |
| `test_alocity_client.py` | The envelope, the 401 retry, 429 back-off, rate limiting, pagination, group resolution, request shapes |
| `test_state_store.py` | Atomic persistence, the single-instance lock, v1 migration, corruption recovery |
| `test_provisioning.py` | The dry-run guard, per-resident isolation, the resurrected-record trap, the deletion ceilings |
| `test_scheduler.py` | Every time rule, plus full cycles end to end against the mock API |
| `test_misc.py` | History, events, the heartbeat, QR, notifications, the CLI |
| `test_selftest.py` | The shipped self-test passes, covers what it claims, and leaves no trace |
| `test_ftp_ingestion.py` | FTP against a real in-process server: listing, MLSD fallback, retrieval, full cycles |
| `test_hot_reload.py` | Settings changed while running are adopted, and a bad file is refused |
| `test_credentials.py` | Every credential layout, and what the QR encodes |
| `test_daily_delivery.py` | The daily-file watch, including the clock-moved-backwards case |
| `test_gui_pages.py` | The column-mapping and vendor-feed screens |
| `test_transfer.py` | The ETA arithmetic: the rate-limit ceiling, the observed rate, the throughput tracker |
| `test_connectivity.py` | The connection lights, and that a status check never takes a token from a running engine |
| `test_live_page.py` | The live transfer screen: the four colours, the throttle, the ETA |
| `test_setup_wizard.py` | Column-map suggestion, and every wizard step |
| `test_gui.py` | Every screen builds; the settings form round-trips every schema field |

The end-to-end tests run against `tools/mock_alocity.py` over real HTTP — same envelope,
same error codes, and the resurrected-record defect reproduced deliberately. The FTP tests
run against a real `pyftpdlib` server in-process, so the transport itself is exercised
rather than mocked.

---

## Building

```powershell
.\build\build_windows.ps1 -Zip     # dist\AlocityLink\ and a zip
iscc build\installer.iss           # dist\AlocityLink-Setup-1.0.0.exe
```

`build/alocity_link.spec` builds all three executables from one `COLLECT`, so Qt and the
Python runtime are packaged once rather than three times. Unused Qt modules are excluded,
which saves roughly 80 MB.

CI does the same on every push: `.github/workflows/alocity-link.yml` runs the tests on
Linux and Windows across Python 3.11 and 3.12, then builds and publishes the folder and the
installer as artifacts.

## Conventions

- Every module opens with what it owns and why, not what it is called.
- Comments explain the non-obvious: why phone numbers are E.164, why the directory is
  re-read every cycle, why a dry run deliberately does not mark a file processed.
- Errors name the key, the row number, or the resident. "Invalid configuration" helps
  nobody at 2am.
- Nothing in the interface blocks. Nothing in a cycle raises past one resident.
- Line length 100. Type hints everywhere. No dependency added without a reason that
  survives being asked twice.

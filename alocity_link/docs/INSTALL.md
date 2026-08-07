# Alocity Link — installation

Two parts: building the release once, and installing it on the machine at the property.

---

## 1. Build the release

On any Windows machine with Python 3.11 or 3.12 on `PATH`:

```powershell
git clone <this repository>
cd alocity_link
.\build\build_windows.ps1 -Zip
```

That creates a build virtual environment, installs the dependencies, runs the tests,
generates the icon, runs PyInstaller and assembles:

```
dist\AlocityLink\
  AlocityLink.exe            the desktop application
  alocity-link.exe           the command line
  AlocityLinkService.exe     the Windows Service body
  config.example.json        annotated template
  sample_data\               a sample export
  docs\                      these guides
  service\                   install_service.ps1 / uninstall_service.ps1
  branding\                  drop alocity.ico here to use official artwork
  run.bat  gui.bat  api_tester.bat
```

Optionally wrap it in a single-file installer (needs [Inno Setup 6](https://jrsoftware.org/isinfo.php)):

```powershell
iscc build\installer.iss        # produces dist\AlocityLink-Setup-1.0.0.exe
```

The same build runs in CI on every push — see `.github/workflows/alocity-link.yml`. The
folder and the installer are published as downloadable artifacts, so a release never
depends on whichever laptop happened to have PyInstaller installed.

### Building without a Windows machine

The tests run anywhere. The Windows executables must be built on Windows — PyInstaller does
not cross-compile. Push the branch and let the CI job produce the artifacts.

---

## 2. What the site needs

- A Windows machine — Windows Server or Windows 10/11 — that stays powered on and
  network-connected.
- Administrator access, once, to install the service.
- Outbound HTTPS to `api.alocity.com`, and outbound FTP/FTPS/SFTP to the vendor's host.
  **No inbound access is needed**; every connection this makes is outbound.
- Nothing else. Python and every dependency travel inside the folder.

---

## 3. Install on site

### With the installer

Run `AlocityLink-Setup-1.0.0.exe` as administrator. It installs to
`C:\Program Files\Alocity Link`, creates shortcuts, writes a starter `config.json`, and
optionally registers the Windows Service.

### By hand

1. **Copy the folder** to the machine — for example `C:\AlocityLink\`.
2. **Open `AlocityLink.exe`.** On a first run the **setup wizard** opens by itself and walks
   through everything below, testing each connection as it goes and proposing the column
   mapping from the real export's headers. It always finishes in dry-run mode.

   To do it by hand instead, work through **Settings**, or edit `config.json` directly.
   The settings that always need attention:
   - `alocity_api.access_key` — from the Alocity portal, Settings → Integration
   - `group_assignment.default_group_id` — the access group new residents join
   - `vendor_source` — the feed and its column mapping
   - `enrollment_timing` — when residents are contacted
   - `timezone` — must match where this machine actually is
3. **Prove the installation itself works**, before any credential is involved:
   ```powershell
   .\alocity-link.exe verify
   ```
   Twenty-one checks in about a second: a throwaway installation, a built-in mock Alocity
   API, and a full dry run and live run through the pipeline. Nothing real is touched. Also
   on the Tools tab, under Maintenance.

4. **Prove the connections** — Settings → Backups and tests, or from a console:
   ```powershell
   .\alocity-link.exe check
   ```
5. **Dry-run one cycle**:
   ```powershell
   .\alocity-link.exe --once --dry-run
   ```
   Confirm it authenticates and that the reconciliation numbers look plausible.
6. **Do one small live run**, pointed at a test file containing your own contact details so
   any real invitation lands on you:
   ```powershell
   .\alocity-link.exe --once --live --limit 1
   ```
7. **Set `execution_mode.mode` to `"live"`** once step 5 looks right.
8. **Install the service** — the Service tab, or from an elevated PowerShell:
   ```powershell
   .\service\install_service.ps1
   ```
   This registers `AlocityLink`, sets it to start at boot, configures it to restart itself
   up to three times sixty seconds apart after a failure, pins the installation folder into
   the service entry, and starts it.
9. **Verify**:
   ```powershell
   sc.exe query AlocityLink        # should report STATE : 4  RUNNING
   ```
10. **Reboot the machine** and confirm it comes back on its own. The power-loss requirement
   is only genuinely met once this has been seen, not merely configured.

---

## 4. Go-live checklist

| | Step | Confirms |
| --- | --- | --- |
| 1 | `alocity-link verify` passes all 21 checks | The installation itself is sound |
| 2 | `alocity-link check` succeeds | The access key is valid, the feed is reachable, the group resolves |
| 3 | `--once --dry-run` reconciliation counts look plausible | The column map matches the real export |
| 4 | Skipped-row count is zero, or understood | The export is clean, or the exceptions are known |
| 5 | `--once --live --limit 1` with your own details | A real user, a real invitation, a real credential |
| 6 | The Alocity portal shows that user in the right group | Group assignment points where it should |
| 7 | `user_lifecycle.enable_delete_user` is deliberately set | The deletion policy is a decision, not a default nobody looked at |
| 8 | `execution_mode.mode` is `"live"` | The service will do real work when it starts |
| 9 | The service reports RUNNING | It survives a reboot with nobody logged in |
| 10 | The machine has been rebooted and came back | The power-loss requirement is genuinely met |

---

## 5. Rolling out to the whole resident list

Alocity applies a default account-wide limit of 100 requests per minute. Provisioning one
resident costs two calls — create, then group association — so a first backfill of roughly
4,500 residents is about 9,000 calls, or around 90 minutes at the default rate.

If that needs to be faster, ask Alocity to raise the limit temporarily for the account and
put the agreed number in `alocity_api.max_requests_per_minute`. The client throttles itself
to whatever is configured, so there is no code change.

Stage it: one resident, then a small batch with
`execution_mode.max_new_users_per_cycle`, then the full file.

---

## 6. Moving it to another machine

Copy the whole folder, including `state\state.json`, and install the service there. Copying
the state file preserves the record of which residents this integration created — which is
what the second deletion gate depends on.

Losing the state file is recoverable rather than catastrophic: Alocity remains the
authority on who already exists, so the next cycle re-derives everything except that
record.

---

## 7. Uninstalling

```powershell
.\service\uninstall_service.ps1
```

Configuration, state and logs are left in place, so reinstalling later resumes rather than
starting over. `config.json` holds the Alocity access key — delete it by hand if the site
is being decommissioned.

---

Whoever runs the site day to day should have **[GUI_GUIDE.md](GUI_GUIDE.md)** — every screen
in the desktop application, what each control does, and a screenshot of each.

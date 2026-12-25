# Packaging (Windows)

This document is the design and build contract for shipping the PocketDesk
**server** as a Windows executable. It is written before implementation; the
`ROADMAP.md` Milestone 7 boxes stay unticked until each artifact is built and
verified. End-user steps are in `USER_GUIDE.md`; measured performance is in
`PERF.md`.

## Goals

- A normal Windows 10/11 x64 user can install and run the server **without
  Python, a virtualenv, or the source tree**.
- The packaged server keeps the v1 security model: TLS on one port, pairing,
  token auth, LAN-only peer check, fingerprint in the QR.
- The web client is bundled so `https://<pc>:8765/` works from a phone browser.
- The tray, QR image, panic hotkey, screen capture, media/system controls and
  file transfer behave the same as in development.
- Uninstalling removes program files and the firewall rule. **User data and
  received files are never deleted by the uninstaller.**

## Non-goals (v1)

- macOS/Linux packaging, MSIX, auto-update, telemetry, relay/cloud access.
- Windows code signing. The executable and installer trigger a SmartScreen
  "unknown publisher" warning until a certificate is purchased; the README
  documents this. Android release signing is separate (see `docs/TESTING.md`
  and `.github/workflows/release.yml`).
- A second-instance guard. A duplicate launch fails to bind port 8765 and shows
  the startup error dialog; the running instance is unaffected.
- Bundling a Python interpreter for development use.

## Automated builds and release artifacts

CI builds the portable EXE and installer on `windows-latest` (`windows-package`
job in `.github/workflows/ci.yml`) and uploads them with `SHA256SUMS.txt`.
The tag-triggered `.github/workflows/release.yml` validates the tag against
`server/pyproject.toml` and `mobile/pubspec.yaml`, rebuilds the EXE and
installer, builds and signature-verifies the signed Android APK, generates
SHA-256 checksums, and publishes a GitHub Release only after all mandatory jobs
succeed. It never publishes a debug-signed or unsigned APK. Release signing
uses GitHub secrets, never repository files.

Android release signing reads `POCKETDESK_KEYSTORE_PATH`,
`POCKETDESK_KEYSTORE_PASSWORD`, `POCKETDESK_KEY_ALIAS` and
`POCKETDESK_KEY_PASSWORD`. The release build fails when they are missing; it
does not fall back to the debug key. The signing certificate SHA-256 fingerprint
is printed by the release job and recorded in its step summary. No production
keystore is committed.

### Android release signing secrets

The tag release workflow (`.github/workflows/release.yml`) needs these four
GitHub Actions repository secrets:

| Secret name | Value |
|---|---|
| `POCKETDESK_KEYSTORE_BASE64` | Base64 text of the production `.jks` keystore file |
| `POCKETDESK_KEYSTORE_PASSWORD` | Keystore password |
| `POCKETDESK_KEY_ALIAS` | Key alias inside the keystore |
| `POCKETDESK_KEY_PASSWORD` | Password of that key alias. For a PKCS12 keystore (the `keytool` default) it must equal `POCKETDESK_KEYSTORE_PASSWORD`; `keytool` ignores a different key password. |

Setup steps (do these once, on a trusted PC, before the first release tag):

1. Create a production keystore and keep it outside the repository:

   ```bash
   keytool -genkeypair -v -keystore pocketdesk-release.jks \
     -alias pocketdesk -keyalg RSA -keysize 2048 -validity 10000
   ```

   Use a strong password and store the keystore and passwords in a password
   manager with a backup. Losing the keystore blocks updates to the same app.
2. Encode the keystore as one line of Base64. On Windows PowerShell:

   ```powershell
   [Convert]::ToBase64String([IO.File]::ReadAllBytes("C:\secure\pocketdesk-release.jks"))
   ```

   On Linux or macOS:

   ```bash
   base64 -w 0 pocketdesk-release.jks
   ```
3. In the GitHub repository, open **Settings → Secrets and variables →
   Actions**, then add the four secrets from the table above under
   **Repository secrets**. Do not paste any of them into a file, issue or pull
   request. Use the exact secret names in the table.

   The release workflow checks the keystore, alias, store password and key
   password with `keytool -certreq` before it builds the APK. This check takes
   seconds. If it fails, one secret value is wrong. Check each value again
   (for example with `keytool -list -v` on the keystore).
4. Push a tag that matches both `server/pyproject.toml` and
   `mobile/pubspec.yaml` (for example `v0.1.0`). The workflow checks the tag,
   builds the signed APK with the secrets, compares the APK certificate
   SHA-256 with the keystore, and publishes the GitHub Release only when all
   jobs pass.
5. Open the release workflow log and confirm the signing job passed and the
   certificate SHA-256 fingerprint step summary matches the production key.
   Delete the temporary keystore and Base64 text from any local shell history
   or temporary file after upload.

For local release builds, set `POCKETDESK_KEYSTORE_PATH` to the `.jks` file path
and set the other three environment variables. Never commit the keystore,
passwords or `key.properties`.

## Release checklist (0.1.0 beta)

Run these steps before a release tag. Do not tick a step unless it was run on
the named commit or build.

1. Confirm the version matches in `server/pyproject.toml`,
   `mobile/pubspec.yaml`, `server/src/pocketdesk/__init__.py` and
   `packaging/version_info.txt` (currently `0.1.0`).
2. Run the automated checks on the release commit:
   - server: `ruff check .`, `ruff format --check .`, `mypy src`, full `pytest`
     (including `relay_500mb`), and
     `pip-audit --ignore-vuln CVE-2026-137940`.
   - web: `node --check web/*.js`.
   - mobile: `flutter analyze` and `flutter test`.
   - Confirm the latest CI run is green, including `server-windows`,
     `windows-package` and `android-release-verify`.
3. Confirm the four Android signing secrets are set in GitHub (see above).
4. Push the tag (for example `v0.1.0-beta`) after the manual gates below pass
   or have a recorded waiver. The release workflow validates the tag, builds
   `PocketDesk.exe`, the installer and the signed APK, writes checksums, and
   publishes a GitHub prerelease.
5. Check the published files and the APK signing certificate SHA-256 in the
   workflow summary.

Manual gates still open before a public beta (tracked in
`docs/ROADMAP-REMOTE.md` R11 and `docs/THREAT-MODEL.md` §9):

- Physical Android QA and the signed release APK on a real phone
  (`docs/QA-BUG-TRACKER.md`).
- Clean Windows 10 and Windows 11 install/uninstall with the installer.
- Real Windows checks for service install, automatic LocalSystem agent launch,
  pipe ACL, secure-desktop/lock/sign-in/UAC capture and input, agent kill and
  tray indicators.
- Physical 500 MB typing-then-click retest of QA-001 on the rebuilt EXE.
- Hosted relay on two real networks with a physical phone, or a recorded
  waiver.
- 8-hour unattended soak with idle expiry and reconnect cycles.
- Threat-model review and sign-off in `docs/THREAT-MODEL.md` §9.4.

Status on 2026-12-24 (Linux dev VM, commit on `release/0.1.0-beta`): the
server checks, web syntax check, `flutter analyze` and `flutter test` passed
locally; `pip-audit` passed after upgrading the local `pip`.

CI on commit `9527778` passed on both `main` and `release/0.1.0-beta` (runs
`51536731481` and `51536743729`): `server`, `server-windows`, `mobile`,
`windows-package` and `android-release-verify` all succeeded. `server-windows`
includes the protocol, auth, WS, files and Windows-specific tests.

The tag `v0.1.0-beta` is pushed at `9527778`. Release run `51539959383`
(`validate` and `windows-build` passed) failed at `android-release` in
`:app:packageRelease`: Gradle could not decrypt the private key from the
decoded keystore (`Failed to read key ... from store ... Given final block not
properly padded`). The keystore file decoded, so at least one signing secret is
wrong. The keystore is PKCS12, which uses the store password for the key too,
so the cause is a `POCKETDESK_KEY_PASSWORD` that differs from
`POCKETDESK_KEYSTORE_PASSWORD` (or a wrong alias). `publish` was
skipped and no GitHub Release exists. The workflow now runs a `keytool`
preflight check before the APK build. After the secret is fixed, re-run the
failed job on the tag run. Every manual gate above stays open.

## Artifacts

| Artifact | Produced by | Purpose |
|---|---|---|
| `dist/PocketDesk.exe` | PyInstaller 6.x, one-file, windowed | Portable server; also the payload installed by the installer |
| `dist/PocketDesk-<version>-Setup.exe` | Inno Setup 6 (optional build stage) | Per-machine installer with firewall rule and optional startup |
| `dist/SHA256SUMS.txt` | `packaging/build_windows.ps1` | Checksums of the two artifacts |

The single-EXE choice follows `ARCHITECTURE.md` ("PyInstaller (single exe)").
PyInstaller extracts to a per-run temporary directory, so first start is a few
seconds slower than later starts. UPX is disabled: it saves space but increases
antivirus false positives.

## Runtime layout

| Path | Contents | Survives uninstall |
|---|---|---|
| `%APPDATA%\PocketDesk\config.toml` | User settings (created manually if needed) | yes |
| `%APPDATA%\PocketDesk\cert.pem`, `key.pem` | Self-signed TLS identity (owner-only ACL) | yes |
| `%APPDATA%\PocketDesk\tokens.json` | Hashed device tokens (owner-only ACL) | yes |
| `%APPDATA%\PocketDesk\logs\pocketdesk.log` | Rotating diagnostic log (1 MB x 3) | yes |
| `%USERPROFILE%\PocketDesk\Received\` | Phone-to-PC uploads | yes |
| `C:\Program Files\PocketDesk\` | Installed `PocketDesk.exe`, uninstaller | no |

No pairing QR image is kept in `%APPDATA%\PocketDesk`: the tray writes a
temporary `qr-<pid>.png` under the OS temp directory, opens it, and deletes it
when the pairing code expires or the server stops (SECURITY.md §1).

The log file must never contain tokens, pairing codes, typed text, or file
contents. Existing log statements already follow `SECURITY.md` §7 and §11; the file
handler only changes the destination.

## Implementation notes

1. **Bundled web root.** `PocketDeskServer` resolves `sys._MEIPASS / "web"` when
   frozen and falls back to the repository path otherwise. `server/web` is
   bundled as `web`.
2. **File logging in frozen builds.** `setup_logging` accepts an optional
   rotating file handler. `__main__` passes
   `%APPDATA%\PocketDesk\logs\pocketdesk.log` only when `sys.frozen` is set.
   Development keeps console logging only.
3. **Visible startup failure.** In a windowed EXE there is no console. The
   entry point catches startup errors, logs them, and shows a native
   `MessageBoxW` with a short message and the log path. Tokens and typed text
   are never included.
4. **mDNS off the event loop.** `zeroconf`'s synchronous `register_service`
   blocks waiting for the asyncio loop, so discovery starts/stops in a worker
   thread. mDNS failures are logged and do not stop the TLS server.
5. **Version metadata.** The EXE carries `ProductName=PocketDesk`,
   `FileDescription=PocketDesk Server`, `FileVersion=<pyproject version>`, and
   the project-owned icon.
6. **Build tooling.**
   - `packaging/pocketdesk.spec` — one-file/windowed, web data, icon, version
     resource, hidden imports for the Windows `pynput`/`pystray` backends,
     `qrcode.image.pil` and `mss.windows`.
   - `packaging/make_icon.py`, `packaging/pocketdesk.ico` — original
     PocketDesk icon, no third-party product assets.
   - `packaging/version_info.txt` — Windows version resource, checked against
     `pocketdesk.__version__` by a test.
   - `packaging/pocketdesk.iss` — Inno Setup 6 script.
   - `packaging/build_windows.ps1` — tests, PyInstaller, optional ISCC,
     checksums.

## PyInstaller build

```powershell
cd server
.venv\Scripts\python.exe -m pip install -e ".[dev,packaging]"

cd ..
powershell -ExecutionPolicy Bypass -File packaging\build_windows.ps1
```

The script runs, in order: `ruff format --check`, `ruff check`, `mypy`, `pytest`,
`pyinstaller --clean --noconfirm packaging\pocketdesk.spec`, then optionally
`ISCC.exe packaging\pocketdesk.iss` when Inno Setup 6 is present. It writes
`dist\SHA256SUMS.txt`. Release QA helpers: `packaging\smoke_exe.py` (packaged
EXE + native window smoke), `server\tools\web_smoke.py` (headless-Chrome web
client smoke) and `server\tools\perf_pass.py` (Windows M8 performance pass).

## Installer

Inno Setup 6, per-machine install (`Program Files`, admin). Details:

- `AppName=PocketDesk`, `AppId` fixed for upgrades, uninstaller included.
- Start-menu shortcut always; desktop shortcut and **Start with Windows** are
  optional tasks. The startup shortcut goes in the common Startup folder, so it
  works for every user without a registry Run key.
- The installer refreshes one inbound rule, private profile only, and is
  idempotent across upgrades:

  ```text
  netsh advfirewall firewall delete rule name="PocketDesk Server (installed)"
  netsh advfirewall firewall add rule name="PocketDesk Server (installed)"
      dir=in action=allow program="<install>\PocketDesk.exe" protocol=TCP
      localport=8765 profile=private enable=yes
  ```

  It is removed on uninstall by rule name. If the user changes the port in
  `config.toml`, they must adjust the rule (documented in troubleshooting).
- Uninstall removes the program, shortcuts, startup entry and firewall rule.
  It leaves `%APPDATA%\PocketDesk` and `%USERPROFILE%\PocketDesk\Received`
  untouched.
- Because the installer needs admin for `Program Files` and the firewall rule,
  `PrivilegesRequired=admin`. An unsigned installer shows the SmartScreen
  warning; that is expected until code signing is added.

Portable EXE users get the standard Windows Firewall prompt on first bind; the
README explains allowing it on **Private** networks only and what to do if the
prompt was dismissed.

## Service install (optional)

`packaging/install_service.ps1` (elevated PowerShell) installs the background
service, sets the account to `LocalSystem` and startup to automatic, and enables
service recovery restarts. It creates `%ProgramData%\PocketDesk` with an ACL
that allows only `LocalSystem` and `Administrators`, then installs and starts the
service. The service wrapper launches `PocketDesk.exe --agent` (or the Python
module in a source install) as `LocalSystem` in the active console session and
restarts it when it exits or the session changes. Stopping the service stops the
agent. Agent IPC uses the pipe `\\.\pipe\PocketDeskAgent` with a DACL for
`LocalSystem` and `Administrators`, first-instance creation, and remote clients
rejected; loopback TCP with the shared token file is the fallback if the pipe
cannot start. `packaging/uninstall_service.ps1` stops and deletes the service
and removes the IPC token file. These scripts still need a real Windows
verification run.

## Verification (clean-machine acceptance)

Build machine:

- `ruff format --check`, `ruff check`, `mypy`, `pytest` pass.
- `PocketDesk.exe` starts with a tray icon and writes `logs\pocketdesk.log`.
- `https://127.0.0.1:8765/` from the same PC serves the bundled web client.
- A temporary config tests pairing, hello/caps, RTT, screen frame/ack, media,
  file upload and panic without using the source tree.
- `SHA256SUMS.txt` matches both artifacts.

Recorded build-machine result (2026-12-18, Windows 11 x64):

- `ruff`, `mypy` and the full `pytest` suite pass (128 tests at that build;
  186 after the 2026-12-19 fixes — rebuild the EXE to include them).
- `PocketDesk.exe` (33 MB) and `PocketDesk-0.1.0-Setup.exe` (34 MB) were built
  with PyInstaller 6.22.3 and Inno Setup 6.7.3.
- A clean-config smoke ran against the packaged EXE: bundled HTTPS web client,
  QR image decoded to the LAN URL/code/fingerprint, `/pair` issued a token,
  hello/caps, ping/pong, a real 480x270 screen frame with ack,
  checksum-verified file upload into the temporary Received folder, tray icon
  start, and the rotating log file. No input injection was sent.
- The installer was run on the dev PC: `Program Files\PocketDesk` was created,
  the Start-menu/desktop/Startup shortcuts appeared, and exactly one
  `PocketDesk Server (installed)` rule was present (Private, inbound, TCP 8765,
  installed EXE path). The installed EXE passed the same smoke, and a reinstall
  still left exactly one rule. The first build allowed duplicate firewall rules
  on repeat installs; deleting the named rule before adding it fixed that.
- The uninstaller was verified on the dev PC: program files, Start-menu/desktop/
  Startup shortcuts and the firewall rule were removed, while
  `%APPDATA%\PocketDesk` (certificate, tokens, logs) and
  `%USERPROFILE%\PocketDesk\Received` data were preserved.
- Still manual: a truly clean machine without Python, camera QR scanning, and
  packaged touchpad/media/panic actions on physical hardware.

Recorded build-machine result (2026-12-25, `main` `59d689f`):

- `packaging/build_windows.ps1 -SkipTests` built `dist/PocketDesk.exe` and
  `dist/PocketDesk-0.1.0-Setup.exe` with PyInstaller 6.22.3 and Inno Setup 6.7.3
  and refreshed `dist/SHA256SUMS.txt`.
- `packaging/smoke_exe.py` passed: bundled web client and 12 assets served over
  TLS, bad-token `hello` rejected with 4401, config/cert/log hygiene (no
  secrets), and the native **PocketDesk** status window appeared and its
  **Quit** button stopped the server cleanly. This smoke caught QA-010 (the
  windowed EXE aborted when printing Unicode QR block characters to a cp1252 or
  redirected stdout); `show_qr()` now falls back to ASCII and skips when stdout
  is absent.
- `flutter build apk --debug` and `flutter build apk --release` with a temporary
  CI-only keystore succeeded; `apksigner verify --print-certs` matched the
  keytool certificate SHA-256. The production keystore/GitHub secrets are still
  required for a real release APK.
- Server tests, Flutter tests, web smoke and performance numbers from this build
  run are recorded in `TESTING.md` and `PERF.md`.
- Still manual: clean Windows 10/11 install/uninstall, physical Android QA
  (camera QR, background/orientation/wake lock), real Windows service/LocalSystem
  secure-desktop checks, hosted two-network relay and the 8-hour unattended soak.

## Windows manual verification checklist (GUI window)

Run these steps on a Windows 10 or Windows 11 PC with no Python installed.
Tick each box only after the step passes.

1. Launch `PocketDesk.exe` from `Program Files` (or the portable EXE).
2. Confirm a window titled "PocketDesk" appears with the status label
   "PocketDesk running (no device)", a "Show pairing QR" button and a "Quit"
   button, alongside the tray icon.
3. Confirm the window status label changes after pairing a phone (for example
   "Waiting for device", then "Controlled by <device>", "Presenting: <device>",
   "Screen shared with <device>").
4. Click "Quit" in the window. Confirm the server stops, the tray icon
   disappears and no `PocketDesk.exe` process remains.
5. Relaunch. If the GUI cannot start, confirm a MessageBox shows the error
   and the tray icon still works (tray-only fallback).
6. Confirm `%APPDATA%\PocketDesk\logs\pocketdesk.log` has no token, pairing
   code or typed text.
7. With the service installed, repeat steps 1-4 as a normal user and as an
   administrator.

Clean Windows 10/11 VM or spare PC (no Python installed):

1. Run the installer; accept UAC; choose desktop/startup options.
2. Allow the firewall rule on the private network (installed rule or prompt).
3. Tray → **Show pairing QR**, scan from a phone, complete pairing.
4. Verify web and Flutter clients: touchpad, keyboard, screen view, media,
   files, pause/resume, panic hotkey, revoke.
5. Reboot with **Start with Windows** enabled; confirm the tray returns.
6. Uninstall; confirm the EXE, shortcuts, startup entry and firewall rule are
   gone and `%APPDATA%\PocketDesk` remains.

Record idle/streaming/file-transfer latency and CPU in `docs/PERF.md` before
ticking the Milestone 7 checkbox.

## Known limitations

- Windows binaries are unsigned and trigger SmartScreen; one-file extraction
  can trigger heuristic antivirus flags. Signing and an onedir variant are
  future work. An automated CI build is not a clean-machine install check.
- Secure/UAC desktop, lock screen, sign-in and elevated-window support is
  implemented in the service/agent code, with automatic LocalSystem agent launch
  in the service wrapper and ACL-restricted named-pipe IPC with a loopback
  fallback. Real Windows 10/11 verification is still open. Windows integrity
  levels still apply.
- The firewall rule covers the default port 8765 only.
- Upgrades preserve user data; a certificate or token reset still requires
  re-pairing, as documented in `SECURITY.md`.

# PocketDesk v0.1.6 — Updater, in-place Windows upgrade & device permission toggle fixes

PocketDesk v0.1.6 fixes GitHub Releases asset downloads, resolves `DeleteFile
failed; code 5` when upgrading over a running Windows installation, fixes
permission toggles for QR/token-paired devices, and refreshes permission and
Settings switches into pill toggles.

## Highlights

- **Updater fixes (Windows & Android):**
  - Added `release-assets.githubusercontent.com` to the HTTPS host allowlist
    on both Windows and Android (GitHub redirects release asset downloads there,
    which previously blocked `SHA256SUMS.txt` and `Setup.exe`).
  - Android update checks now follow up to 5 allowlisted HTTPS redirects
    instead of rejecting redirect responses, and `AndroidManifest.xml` declares
    an `ACTION_VIEW` `https` query intent for opening GitHub Releases.
  - Note: Android currently checks GitHub Releases and opens the release page
    in your browser; in-app APK download/install is not implemented yet.
- **In-place Windows upgrade fix:**
  - After launching a verified Setup installer, the Windows desktop app closes
    cleanly so it releases its lock on `PocketDesk.exe`.
  - The Inno Setup installer now stops any running `PocketDesk.exe` (graceful
    close attempt, then `/T /F` fallback and settle) in `PrepareToInstall` before
    copying files, preventing `DeleteFile failed; code 5. Access is denied.` when
    upgrading over older builds (such as `0.1.4`) that hide to tray on `WM_CLOSE`.
- **Device permission toggles:**
  - Fixed `set_device_permission()` to look up devices by either `device_id` or
    `token_hash`, so permission toggles now save properly for QR/token-paired
    phones instead of silently reverting.
  - Removed the unimplemented `files.download` placeholder from the UI list.
  - Converted device permissions and Settings switches into pill toggle
    switches (`role="switch"`) with active card highlighting, keyboard/reduced-motion
    support, and a visible error banner if an action fails.

## Upgrading from `0.1.4` or `0.1.5`

- If upgrading from `0.1.4`, quit PocketDesk from the system tray once before
  running the `0.1.6` installer manually (the new `PrepareToInstall` logic is
  baked into `PocketDesk-0.1.6-Setup.exe` and handles all future upgrades
  automatically).
- On Windows, the executable and installer are not yet Authenticode-signed
  (SmartScreen warning is expected).

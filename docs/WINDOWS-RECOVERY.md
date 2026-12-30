# Windows Installation, Helper Management & Recovery

This guide covers installing, upgrading, troubleshooting, recovering, and
uninstalling PocketDesk and the optional `PocketDeskHelper` service on
Windows 10 and Windows 11 (x64).

## Normal tray app (default)

1. Run `PocketDesk-<version>-Setup.exe` from a GitHub Release.
2. Allow the Private-network Windows Firewall rule (TCP port `8765`).
3. Ensure **Microsoft Edge WebView2 Runtime** is installed (preinstalled on most
   Windows 10/11 PCs). If missing, PocketDesk notifies you and keeps running in
   the system tray.
4. Data paths:
   - Config, TLS cert/key, server identity, `devices.json`, `audit.log`:
     `%APPDATA%\PocketDesk\`
   - Received files: `%USERPROFILE%\PocketDesk\Received\`
   - Logs (packaged build): `%APPDATA%\PocketDesk\logs\pocketdesk.log`

## Optional `PocketDeskHelper` (secure desktop: lock/UAC)

> **Security notice:** `PocketDeskHelper` runs as `LocalSystem` with zero
> network access. Only install it from an Administrator-protected location (not
> a user-writable folder). The helper is currently **not bundled** inside
> `PocketDesk-Setup.exe`; it is installed via PowerShell from a repo checkout:

```powershell
# Install (elevated PowerShell)
powershell -ExecutionPolicy Bypass -File packaging\helper_install.ps1

# Check status
sc.exe query PocketDeskHelper

# View rotating logs
Get-Content "$env:ProgramData\PocketDesk-Helper\helper_service.log" -Tail 50
Get-Content "$env:ProgramData\PocketDesk-Helper\helper_worker.log" -Tail 50

# Remove cleanly
powershell -ExecutionPolicy Bypass -File packaging\helper_remove.ps1
```

### Current limitations (honest status)
- Works only while a Windows user is already signed in (`PocketDesk.exe` starts
  after logon). **Pre-sign-in control after a cold reboot** is not implemented
  yet.
- Helper service EXE bundling inside `PocketDesk-Setup.exe` and Authenticode
  code signing are not implemented yet.

## Recovery & troubleshooting

- **Stuck mouse button or modifier key:** press `Ctrl+Alt+Shift+P` (panic
  hotkey) on the PC to release held input, disconnect all clients, and pause
  the server. Resume from the tray icon when ready.
- **Lost phone or suspected compromise:** open **Devices** in the desktop
  window (or tray menu) and click **Revoke phone** or **Revoke all**.
- **Reset pairing completely:** quit PocketDesk from the tray, delete
  `%APPDATA%\PocketDesk\`, and restart PocketDesk. Phones must scan the new QR
  code.
- **Desktop window will not open:** verify WebView2 Runtime is installed and
  check `%APPDATA%\PocketDesk\logs\pocketdesk.log`.
- **Helper stuck or crashing:** run `packaging\helper_remove.ps1` from an
  elevated PowerShell, confirm `sc.exe query PocketDeskHelper` reports service
  not found (`1060`), and verify `%ProgramData%\PocketDesk-Helper` is deleted.

## Upgrade & uninstall

- **Upgrade:** open **Settings → Updates → Check for updates** in the
  PocketDesk window (or download the newer `PocketDesk-<version>-Setup.exe` from
  GitHub Releases). The updater only checks when you click the button, verifies
  the download against `SHA256SUMS.txt` over HTTPS, and launches the installer
  interactively (Windows EXEs are not yet Authenticode-signed). Upgrading
  preserves `%APPDATA%\PocketDesk\` and `%USERPROFILE%\PocketDesk\Received\`. If
  you installed `PocketDeskHelper` from source, stop/reinstall it with the
  matching release version.
- **Uninstall:** remove PocketDesk from Windows Settings → Apps. The
  uninstaller removes program files, shortcuts, the firewall rule, and attempts
  to stop and delete `PocketDeskHelper` and `%ProgramData%\PocketDesk-Helper`.
  User data in `%APPDATA%\PocketDesk\` and `%USERPROFILE%\PocketDesk\Received\`
  is preserved.

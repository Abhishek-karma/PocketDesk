"""Static checks for the Windows packaging scripts."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging"


def test_installer_has_private_firewall_rule_and_startup() -> None:
    script = (PACKAGING / "pocketdesk.iss").read_text(encoding="utf-8")
    assert 'FirewallRuleName "PocketDesk Server (installed)"' in script
    assert 'advfirewall firewall add rule name=""{#FirewallRuleName}""' in script
    # Delete before add for upgrades, plus delete on uninstall.
    assert (
        script.count('advfirewall firewall delete rule name=""{#FirewallRuleName}""')
        >= 2
    )
    assert "profile=private" in script
    assert "localport=8765" in script
    assert "[UninstallRun]" in script
    assert "{commonstartup}" in script
    assert "runasoriginaluser" in script
    # Upgrades must stop the running tray/one-file EXE before replacing it.
    assert "PrepareToInstall" in script
    assert "CheckForMutexes('Local\\PocketDeskServer')" in script
    assert "taskkill.exe" in script
    # Installer registers and manages the in-EXE PocketDeskHelper service.
    assert "securehelper" in script
    assert "--helper-service" in script
    assert "InstallAndStartHelper" in script


def test_pyinstaller_spec_is_windowed_without_web_client() -> None:
    spec = (PACKAGING / "pocketdesk.spec").read_text(encoding="utf-8")
    assert '"pocketdesk/ui/web"' in spec
    assert 'collect_all("webview")' in spec
    assert 'datas=[(str(web), "web")]' not in spec
    assert "console=False" in spec
    assert "icon=" in spec
    assert '"pystray._win32"' in spec
    assert '"pynput.keyboard._win32"' in spec
    assert '"webview.platforms.edgechromium"' in spec
    assert "opus.dll" in spec
    assert '"pocketdesk.helper_service"' in spec
    assert '"pocketdesk.helper_worker"' in spec
    assert '"servicemanager"' in spec
    assert '"win32serviceutil"' in spec


def test_build_opus_script_pins_sha256() -> None:
    script = (PACKAGING / "build_opus.ps1").read_text(encoding="utf-8")
    assert "xiph/opus/releases/download" in script
    assert "65c1d2f78b9f2fb20082c38cbe47c951ad5839345876e46941612ee87f9a7ce1" in script
    assert "MultiThreaded" in script

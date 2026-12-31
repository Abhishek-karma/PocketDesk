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

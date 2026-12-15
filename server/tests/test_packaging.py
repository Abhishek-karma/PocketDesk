"""Static checks for the Windows packaging scripts."""

from __future__ import annotations

from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
PACKAGING = ROOT / "packaging"


def test_installer_has_private_firewall_rule_and_startup() -> None:
    script = (PACKAGING / "pocketdesk.iss").read_text(encoding="utf-8")
    assert 'advfirewall firewall add rule name=""{#FirewallRuleName}""' in script
    assert "profile=private" in script
    assert "localport=8765" in script
    assert "[UninstallRun]" in script
    assert "advfirewall firewall delete rule" in script
    assert "{commonstartup}" in script
    assert "runasoriginaluser" in script


def test_pyinstaller_spec_bundles_web_and_windowed_binary() -> None:
    spec = (PACKAGING / "pocketdesk.spec").read_text(encoding="utf-8")
    assert 'datas=[(str(web), "web")]' in spec
    assert "console=False" in spec
    assert "icon=" in spec
    assert '"pystray._win32"' in spec
    assert '"pynput.keyboard._win32"' in spec

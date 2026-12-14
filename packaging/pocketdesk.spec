# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-file build for the PocketDesk Windows server."""

from pathlib import Path

project = Path(SPECPATH).parent
web = project / "server" / "web"

hiddenimports = [
    # Platform backends selected at runtime by pynput/pystray/mss.
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pynput._util.win32",
    "pystray._win32",
    "mss.windows",
    # qrcode resolves the Pillow image factory dynamically.
    "qrcode.image.pil",
]

a = Analysis(
    [str(project / "server" / "src" / "pocketdesk" / "__main__.py")],
    pathex=[str(project / "server" / "src")],
    binaries=[],
    datas=[(str(web), "web")],
    hiddenimports=hiddenimports,
    hookspath=[],
    hooksconfig={},
    runtime_hooks=[],
    excludes=["tkinter", "pytest"],
    noarchive=False,
    optimize=0,
)

pyz = PYZ(a.pure)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.datas,
    [],
    name="PocketDesk",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=False,
    console=False,
    disable_windowed_traceback=False,
    icon=str(project / "packaging" / "pocketdesk.ico"),
    version=str(project / "packaging" / "version_info.txt"),
)

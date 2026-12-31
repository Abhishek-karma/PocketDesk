# -*- mode: python ; coding: utf-8 -*-
"""PyInstaller one-file build for the PocketDesk Windows server."""

from pathlib import Path

from PyInstaller.utils.hooks import collect_all

project = Path(SPECPATH).parent
ui_web = project / "server" / "src" / "pocketdesk" / "ui" / "web"

webview_datas, webview_binaries, webview_hiddenimports = collect_all("webview")

datas = [
    (str(ui_web), "pocketdesk/ui/web"),
    *webview_datas,
]

opus_dll = project / "packaging" / "native" / "opus.dll"
binaries = list(webview_binaries)
if opus_dll.is_file():
    binaries.append((str(opus_dll), "."))

hiddenimports = [
    # Platform backends selected at runtime by pynput/pystray/mss/pywebview.
    "pynput.keyboard._win32",
    "pynput.mouse._win32",
    "pynput._util.win32",
    "pystray._win32",
    "mss.windows",
    "webview.platforms.edgechromium",
    "clr",
    # qrcode resolves the Pillow image factory dynamically.
    "qrcode.image.pil",
    # Optional Windows system-audio backend (WASAPI loopback + Opus).
    "soundcard",
    "soundcard.mediafoundation",
    "opuslib",
    "opuslib.api",
    # Local named-pipe client and in-EXE PocketDeskHelper service/worker modes.
    "pocketdesk.helper_service",
    "pocketdesk.helper_worker",
    "pocketdesk.helper_capture",
    "pocketdesk.helper_input",
    "pocketdesk.helper_pipe",
    "pocketdesk.helper_protocol",
    "pocketdesk.agent_launch",
    "pocketdesk.secure_dir",
    "pywintypes",
    "servicemanager",
    "win32event",
    "win32file",
    "win32pipe",
    "win32security",
    "win32service",
    "win32serviceutil",
    "win32timezone",
    *webview_hiddenimports,
]

a = Analysis(
    [str(project / "server" / "src" / "pocketdesk" / "__main__.py")],
    pathex=[str(project / "server" / "src")],
    binaries=binaries,
    datas=datas,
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

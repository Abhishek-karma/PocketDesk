"""Launch and supervise the interactive agent from the Windows service.

The service runs as LocalSystem. The agent must run as LocalSystem inside the
active console session so it can open the Winlogon desktop for lock, sign-in
and UAC screens. A plain child process would stay in session 0, so the service
duplicates its own token, sets ``TokenSessionId`` and calls
``CreateProcessAsUserW``.
"""

from __future__ import annotations

import asyncio
import contextlib
import ctypes
import logging
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

LOGGER = logging.getLogger("pocketdesk.agent_launch")

TOKEN_ALL_ACCESS = 0xF01FF
TOKEN_SESSION_ID = 12
SECURITY_IMPERSONATION = 2
TOKEN_PRIMARY = 1
CREATE_UNICODE_ENVIRONMENT = 0x00000400
CREATE_NEW_PROCESS_GROUP = 0x00000200
STARTF_USESHOWWINDOW = 0x00000001
SW_HIDE = 0
STILL_ACTIVE = 259
WAIT_TIMEOUT = 0x00000102
NO_SESSION = 0


class AgentProcess(Protocol):
    def alive(self) -> bool: ...

    def terminate(self) -> None: ...

    def wait(self, timeout_s: float) -> None: ...

    def close(self) -> None: ...


_PYTHON_EXECUTABLES = {"python.exe", "pythonw.exe"}


def _python_executable() -> str:
    """Return a Python interpreter path.

    A pywin32 service runs inside ``pythonservice.exe`` (placed in
    ``sys.exec_prefix``), so ``sys.executable`` is not ``python.exe``. In that
    case look for the interpreter of this installation: the prefix root for a
    standard install, or ``Scripts`` for a virtual environment.
    """
    executable = sys.executable
    if Path(executable).name.lower() in _PYTHON_EXECUTABLES:
        return executable
    prefixes: list[str] = []
    for prefix in (sys.exec_prefix, sys.prefix):
        if prefix and prefix not in prefixes:
            prefixes.append(prefix)
    for prefix in prefixes:
        root = Path(prefix)
        for candidate in (
            root / "python.exe",
            root / "Scripts" / "python.exe",
            root / "pythonw.exe",
            root / "Scripts" / "pythonw.exe",
        ):
            if candidate.is_file():
                return str(candidate)
    return executable


def build_agent_command() -> list[str]:
    """Return the command that starts the interactive agent process."""
    executable = sys.executable
    if getattr(sys, "frozen", False):
        return [executable, "--agent"]
    return [_python_executable(), "-m", "pocketdesk", "--agent"]


def active_console_session_id() -> int:
    """Return the active console session id, or 0 when there is none."""
    if sys.platform != "win32":
        return NO_SESSION
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.WTSGetActiveConsoleSessionId.restype = ctypes.c_uint32
    session = int(kernel32.WTSGetActiveConsoleSessionId())
    if session == 0 or session >= 0xFFFFFFFF:
        return NO_SESSION
    return session


class _StartupInfo(ctypes.Structure):
    _fields_ = [
        ("cb", ctypes.c_uint32),
        ("lpReserved", ctypes.c_wchar_p),
        ("lpDesktop", ctypes.c_wchar_p),
        ("lpTitle", ctypes.c_wchar_p),
        ("dwX", ctypes.c_uint32),
        ("dwY", ctypes.c_uint32),
        ("dwXSize", ctypes.c_uint32),
        ("dwYSize", ctypes.c_uint32),
        ("dwXCountChars", ctypes.c_uint32),
        ("dwYCountChars", ctypes.c_uint32),
        ("dwFillAttribute", ctypes.c_uint32),
        ("dwFlags", ctypes.c_uint32),
        ("wShowWindow", ctypes.c_uint16),
        ("cbReserved2", ctypes.c_uint16),
        ("lpReserved2", ctypes.c_void_p),
        ("hStdInput", ctypes.c_void_p),
        ("hStdOutput", ctypes.c_void_p),
        ("hStdError", ctypes.c_void_p),
    ]


class _ProcessInformation(ctypes.Structure):
    _fields_ = [
        ("hProcess", ctypes.c_void_p),
        ("hThread", ctypes.c_void_p),
        ("dwProcessId", ctypes.c_uint32),
        ("dwThreadId", ctypes.c_uint32),
    ]


class LaunchedAgent:
    """Handle to an agent process created in the active console session."""

    def __init__(self, handle: int, pid: int) -> None:
        self.handle = handle
        self.pid = pid

    def alive(self) -> bool:
        if not self.handle:
            return False
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.GetExitCodeProcess.argtypes = [
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        kernel32.GetExitCodeProcess.restype = ctypes.c_int
        code = ctypes.c_uint32(0)
        if not kernel32.GetExitCodeProcess(self.handle, ctypes.byref(code)):
            return False
        return int(code.value) == STILL_ACTIVE

    def terminate(self) -> None:
        if not self.handle:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.TerminateProcess.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.TerminateProcess.restype = ctypes.c_int
        kernel32.TerminateProcess(self.handle, 1)

    def wait(self, timeout_s: float) -> None:
        if not self.handle:
            return
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.WaitForSingleObject.argtypes = [ctypes.c_void_p, ctypes.c_uint32]
        kernel32.WaitForSingleObject.restype = ctypes.c_uint32
        kernel32.WaitForSingleObject(self.handle, int(timeout_s * 1000))

    def close(self) -> None:
        handle, self.handle = self.handle, 0
        if handle:
            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
            kernel32.CloseHandle.restype = ctypes.c_int
            kernel32.CloseHandle(handle)


def launch_agent(command: list[str], session_id: int) -> AgentProcess:
    """Start the agent as LocalSystem inside ``session_id``."""
    if sys.platform != "win32":
        raise RuntimeError("agent launch requires Windows")
    if session_id <= NO_SESSION:
        raise ValueError("no active console session")
    advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel32.GetCurrentProcess.restype = ctypes.c_void_p

    advapi32.OpenProcessToken.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.OpenProcessToken.restype = ctypes.c_int
    advapi32.DuplicateTokenEx.argtypes = [
        ctypes.c_void_p,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_int,
        ctypes.POINTER(ctypes.c_void_p),
    ]
    advapi32.DuplicateTokenEx.restype = ctypes.c_int
    advapi32.SetTokenInformation.argtypes = [
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_void_p,
        ctypes.c_uint32,
    ]
    advapi32.SetTokenInformation.restype = ctypes.c_int
    advapi32.CreateProcessAsUserW.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_void_p,
        ctypes.c_void_p,
        ctypes.c_int,
        ctypes.c_uint32,
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.POINTER(_StartupInfo),
        ctypes.POINTER(_ProcessInformation),
    ]
    advapi32.CreateProcessAsUserW.restype = ctypes.c_int

    token = ctypes.c_void_p()
    primary = ctypes.c_void_p()
    try:
        if not advapi32.OpenProcessToken(
            kernel32.GetCurrentProcess(), TOKEN_ALL_ACCESS, ctypes.byref(token)
        ):
            raise OSError(ctypes.get_last_error(), "OpenProcessToken failed")
        if not advapi32.DuplicateTokenEx(
            token,
            TOKEN_ALL_ACCESS,
            None,
            SECURITY_IMPERSONATION,
            TOKEN_PRIMARY,
            ctypes.byref(primary),
        ):
            raise OSError(ctypes.get_last_error(), "DuplicateTokenEx failed")
        session = ctypes.c_uint32(session_id)
        if not advapi32.SetTokenInformation(
            primary,
            TOKEN_SESSION_ID,
            ctypes.byref(session),
            ctypes.sizeof(session),
        ):
            raise OSError(ctypes.get_last_error(), "SetTokenInformation failed")
        startup = _StartupInfo()
        startup.cb = ctypes.sizeof(_StartupInfo)
        startup.lpDesktop = "winsta0\\default"
        startup.dwFlags = STARTF_USESHOWWINDOW
        startup.wShowWindow = SW_HIDE
        info = _ProcessInformation()
        command_line = ctypes.create_unicode_buffer(subprocess.list2cmdline(command))
        if not advapi32.CreateProcessAsUserW(
            primary,
            None,
            command_line,
            None,
            None,
            False,
            CREATE_UNICODE_ENVIRONMENT | CREATE_NEW_PROCESS_GROUP,
            None,
            None,
            ctypes.byref(startup),
            ctypes.byref(info),
        ):
            raise OSError(ctypes.get_last_error(), "CreateProcessAsUserW failed")
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        kernel32.CloseHandle(info.hThread)
        return LaunchedAgent(int(info.hProcess or 0), int(info.dwProcessId))
    finally:
        for handle in (primary, token):
            if handle.value:
                kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
                kernel32.CloseHandle.restype = ctypes.c_int
                kernel32.CloseHandle(handle)


class AgentSupervisor:
    """Keep one agent process alive in the active console session."""

    def __init__(
        self,
        *,
        command: list[str],
        launch: Callable[[list[str], int], AgentProcess],
        active_session: Callable[[], int],
        stop: asyncio.Event,
        retry_delay: float = 2.0,
        poll_interval: float = 1.0,
    ) -> None:
        self.command = command
        self.launch = launch
        self.active_session = active_session
        self.stop = stop
        self.retry_delay = retry_delay
        self.poll_interval = poll_interval
        self.process: AgentProcess | None = None
        self.session = NO_SESSION

    async def _wait(self, delay: float) -> None:
        with contextlib.suppress(TimeoutError):
            await asyncio.wait_for(self.stop.wait(), timeout=delay)

    def _stop_process(self) -> None:
        process, self.process = self.process, None
        self.session = NO_SESSION
        if process is None:
            return
        try:
            process.terminate()
            process.wait(5.0)
        except Exception:
            LOGGER.debug("agent stop failed", exc_info=True)
        finally:
            with contextlib.suppress(Exception):
                process.close()

    async def run(self) -> None:
        try:
            while not self.stop.is_set():
                active = self.active_session()
                if active <= NO_SESSION:
                    self._stop_process()
                    await self._wait(self.retry_delay)
                    continue
                if self.process is not None and (
                    self.session != active or not self.process.alive()
                ):
                    self._stop_process()
                if self.process is None:
                    try:
                        self.process = self.launch(self.command, active)
                        self.session = active
                        LOGGER.info("interactive agent started in session %d", active)
                    except Exception:
                        LOGGER.warning(
                            "could not launch interactive agent", exc_info=True
                        )
                        await self._wait(self.retry_delay)
                        continue
                await self._wait(self.poll_interval)
        finally:
            self._stop_process()

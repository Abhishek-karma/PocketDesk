"""Windows service ``PocketDeskHelper`` (zero network, ``LocalSystem``).

Supervises ``pocketdesk.helper_worker`` inside the active console session with
``TokenUIAccess = 1`` so the normal-user tray server can view and control
``Winlogon`` (lock, sign-in) and UAC screens over the local named pipe.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from pocketdesk.agent_launch import (
    AgentSupervisor,
    _python_executable,
    active_console_session_id,
    launch_agent,
)
from pocketdesk.secure_dir import ensure_secure_dir

LOGGER = logging.getLogger("pocketdesk.helper_service")

SERVICE_NAME = "PocketDeskHelper"
LOG_NAME = "helper_service.log"


def default_log_dir() -> Path:
    root = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    return root / "PocketDesk-Helper"


def build_helper_worker_command() -> list[str]:
    """Return the command that launches the console-session helper worker."""
    if getattr(sys, "frozen", False):
        return [sys.executable, "--helper-worker"]
    return [_python_executable(), "-m", "pocketdesk.helper_worker"]


try:  # pragma: no cover - Windows-only dependency
    import win32event  # type: ignore[import-untyped]
    import win32service  # type: ignore[import-untyped]
    import win32serviceutil  # type: ignore[import-untyped]

    _HAS_PYWIN32 = True
except ImportError:  # pragma: no cover - non-Windows hosts
    _HAS_PYWIN32 = False


if _HAS_PYWIN32:  # pragma: no cover - Windows-only

    class PocketDeskHelperService(win32serviceutil.ServiceFramework):  # type: ignore[misc]
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = "PocketDesk Secure Desktop Helper"
        _svc_description_ = (
            "Optional zero-network helper that enables viewing and controlling "
            "the Windows lock screen and UAC prompts from a paired phone."
        )

        def __init__(self, args: list[str]) -> None:
            super().__init__(args)
            self._stop_event = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self) -> None:
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self._stop_event)

        def SvcDoRun(self) -> None:
            log_dir = ensure_secure_dir(default_log_dir())
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                handlers=[
                    RotatingFileHandler(
                        log_dir / LOG_NAME,
                        maxBytes=1_048_576,
                        backupCount=2,
                        encoding="utf-8",
                    )
                ],
                force=True,
            )
            LOGGER.info("helper service started (log_dir=%s)", log_dir)
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def _run() -> None:
                stop = asyncio.Event()

                async def _wait_stop() -> None:
                    await loop.run_in_executor(
                        None,
                        win32event.WaitForSingleObject,
                        self._stop_event,
                        win32event.INFINITE,
                    )
                    stop.set()

                supervisor = AgentSupervisor(
                    command=build_helper_worker_command(),
                    launch=launch_agent,
                    active_session=active_console_session_id,
                    stop=stop,
                )
                wait_task = asyncio.create_task(_wait_stop())
                sup_task = asyncio.create_task(supervisor.run())
                await asyncio.wait(
                    {wait_task, sup_task}, return_when=asyncio.FIRST_COMPLETED
                )
                stop.set()
                win32event.SetEvent(self._stop_event)
                await asyncio.gather(wait_task, sup_task, return_exceptions=True)

            try:
                loop.run_until_complete(_run())
            except Exception:
                LOGGER.exception("helper service failed")
            finally:
                try:
                    win32file = __import__("win32file")
                    win32file.CloseHandle(self._stop_event)
                except Exception:
                    LOGGER.debug("could not close stop event", exc_info=True)
                LOGGER.info("helper service stopped")
                loop.close()


def run_service_dispatcher() -> None:
    """Host ``PocketDeskHelperService`` when launched by Windows SCM."""
    if not _HAS_PYWIN32:
        print("pywin32 is required for Windows service mode", file=sys.stderr)
        raise SystemExit(1)
    import servicemanager  # type: ignore[import-untyped]

    servicemanager.Initialize()
    servicemanager.PrepareToHostSingle(PocketDeskHelperService)
    servicemanager.StartServiceCtrlDispatcher()


def main() -> None:
    if not _HAS_PYWIN32:
        print("pywin32 is required for Windows service mode", file=sys.stderr)
        raise SystemExit(1)
    win32serviceutil.HandleCommandLine(PocketDeskHelperService)


if __name__ == "__main__":
    main()

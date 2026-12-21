"""Optional Windows service wrapper for the PocketDesk background service."""

from __future__ import annotations

import asyncio
import logging
import sys

LOGGER = logging.getLogger("pocketdesk.windows_service")

try:  # pragma: no cover - Windows-only dependency
    import win32event  # type: ignore[import-untyped]
    import win32service  # type: ignore[import-untyped]
    import win32serviceutil  # type: ignore[import-untyped]

    _HAS_PYWIN32 = True
except ImportError:  # pragma: no cover - non-Windows hosts
    _HAS_PYWIN32 = False


def run_service_mode() -> None:
    from pocketdesk.__main__ import run
    from pocketdesk.config import load_settings, setup_logging

    settings = load_settings()
    setup_logging(settings.log_level, None)
    asyncio.run(run(settings, service_mode=True))


if _HAS_PYWIN32:  # pragma: no cover - Windows-only

    class PocketDeskService(win32serviceutil.ServiceFramework):  # type: ignore[misc]
        _svc_name_ = "PocketDesk"
        _svc_display_name_ = "PocketDesk background service"
        _svc_description_ = "PocketDesk unattended access service."

        def __init__(self, args: list[str]) -> None:
            super().__init__(args)
            self._stop_event = win32event.CreateEvent(None, 0, 0, None)
            self._task: asyncio.Task[None] | None = None

        def SvcStop(self) -> None:
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self._stop_event)

        def SvcDoRun(self) -> None:
            try:
                run_service_mode()
            except Exception:
                LOGGER.exception("PocketDesk service failed")


def main() -> None:
    if not _HAS_PYWIN32:
        print("pywin32 is required for Windows service mode", file=sys.stderr)
        raise SystemExit(1)
    win32serviceutil.HandleCommandLine(PocketDeskService)


if __name__ == "__main__":
    main()

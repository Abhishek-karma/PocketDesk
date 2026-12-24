"""Optional Windows service wrapper for the PocketDesk background service."""

from __future__ import annotations

import asyncio
import contextlib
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


async def run_service_mode() -> None:
    from pocketdesk.__main__ import run
    from pocketdesk.config import load_settings, setup_logging

    settings = load_settings()
    setup_logging(settings.log_level, None)
    await run(settings, service_mode=True)


async def supervise_agent(stop: asyncio.Event) -> None:
    """Launch the LocalSystem agent in the active session and keep it alive."""
    if sys.platform != "win32":
        return
    from pocketdesk.agent_launch import (
        AgentSupervisor,
        active_console_session_id,
        build_agent_command,
        launch_agent,
    )

    supervisor = AgentSupervisor(
        command=build_agent_command(),
        launch=launch_agent,
        active_session=active_console_session_id,
        stop=stop,
    )
    await supervisor.run()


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
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

            async def _runner() -> None:
                stop = asyncio.Event()

                async def _wait_stop() -> None:
                    await loop.run_in_executor(
                        None,
                        win32event.WaitForSingleObject,
                        self._stop_event,
                        win32event.INFINITE,
                    )
                    stop.set()

                service_task = asyncio.create_task(run_service_mode())
                agent_task = asyncio.create_task(supervise_agent(stop))
                wait_task = asyncio.create_task(_wait_stop())
                try:
                    _done, pending = await asyncio.wait(
                        {service_task, wait_task},
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    stop.set()
                    for task in pending:
                        task.cancel()
                    results = await asyncio.gather(
                        service_task, agent_task, wait_task, return_exceptions=True
                    )
                    for result in results:
                        if isinstance(result, Exception) and not isinstance(
                            result, asyncio.CancelledError
                        ):
                            LOGGER.error("service task failed: %s", result)
                except Exception:
                    stop.set()
                    for task in (service_task, agent_task, wait_task):
                        task.cancel()
                    with contextlib.suppress(Exception):
                        await asyncio.gather(
                            service_task,
                            agent_task,
                            wait_task,
                            return_exceptions=True,
                        )
                    raise

            try:
                loop.run_until_complete(_runner())
            except Exception:
                LOGGER.exception("PocketDesk service failed")
            finally:
                loop.close()


def main() -> None:
    if not _HAS_PYWIN32:
        print("pywin32 is required for Windows service mode", file=sys.stderr)
        raise SystemExit(1)
    win32serviceutil.HandleCommandLine(PocketDeskService)


if __name__ == "__main__":
    main()

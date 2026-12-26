"""Step 2 manual-start Windows service proof (zero network, no auto-start).

Launches ``pocketdesk.proof_worker`` inside the active console session as
``LocalSystem`` so an administrator can verify lock-screen capture and one
mouse click on real Windows 10/11 before any network wiring is added.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
from pathlib import Path

from pocketdesk.agent_launch import (
    AgentSupervisor,
    active_console_session_id,
    build_proof_worker_command,
    launch_agent,
)
from pocketdesk.secure_dir import ensure_secure_dir

LOGGER = logging.getLogger("pocketdesk.proof_service")

SERVICE_NAME = "PocketDeskHelperProof"
PROOF_LOG_NAME = "proof_service.log"


def default_proof_dir() -> Path:
    root = Path(os.environ.get("PROGRAMDATA", r"C:\ProgramData"))
    return root / "PocketDesk-Proof"


try:  # pragma: no cover - Windows-only dependency
    import win32event  # type: ignore[import-untyped]
    import win32service  # type: ignore[import-untyped]
    import win32serviceutil  # type: ignore[import-untyped]

    _HAS_PYWIN32 = True
except ImportError:  # pragma: no cover - non-Windows hosts
    _HAS_PYWIN32 = False


if _HAS_PYWIN32:  # pragma: no cover - Windows-only

    class PocketDeskHelperProofService(win32serviceutil.ServiceFramework):  # type: ignore[misc]
        _svc_name_ = SERVICE_NAME
        _svc_display_name_ = "PocketDesk Secure Desktop Proof"
        _svc_description_ = (
            "Temporary manual-start proof service for lock-screen capture and "
            "one click. No network listener."
        )

        def __init__(self, args: list[str]) -> None:
            super().__init__(args)
            self._stop_event = win32event.CreateEvent(None, 0, 0, None)

        def SvcStop(self) -> None:
            self.ReportServiceStatus(win32service.SERVICE_STOP_PENDING)
            win32event.SetEvent(self._stop_event)

        def SvcDoRun(self) -> None:
            proof_dir = ensure_secure_dir(default_proof_dir())
            logging.basicConfig(
                level=logging.INFO,
                format="%(asctime)s %(levelname)s %(name)s: %(message)s",
                handlers=[
                    logging.FileHandler(proof_dir / PROOF_LOG_NAME, encoding="utf-8")
                ],
                force=True,
            )
            LOGGER.info("proof service started (dir=%s)", proof_dir)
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
                    command=build_proof_worker_command(proof_dir),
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
                await asyncio.gather(wait_task, sup_task, return_exceptions=True)

            try:
                loop.run_until_complete(_run())
            except Exception:
                LOGGER.exception("proof service failed")
            finally:
                LOGGER.info("proof service stopped")
                loop.close()


def main() -> None:
    if not _HAS_PYWIN32:
        print("pywin32 is required for Windows service mode", file=sys.stderr)
        raise SystemExit(1)
    win32serviceutil.HandleCommandLine(PocketDeskHelperProofService)


if __name__ == "__main__":
    main()

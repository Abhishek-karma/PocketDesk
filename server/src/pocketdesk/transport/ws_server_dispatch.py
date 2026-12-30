"""Split part of WebSocketServer (behaviour-preserving)."""

from __future__ import annotations

from pocketdesk.protocol.messages import AudioStart, AudioStop

from .ws_server_common import *
from .ws_server_common import (
    _IDLE_ACTIVITY,
)
from .ws_server_core import WebSocketServerProtocol


class WebSocketServerDispatch(WebSocketServerProtocol):
    async def _dispatch(self, session: Session, message: BaseModel) -> None:
        if isinstance(message, PairRequest):
            await session.ws.send_str(
                encode_message(error("bad_message", "already authenticated"))
            )
            return
        if isinstance(message, ControlRequest):
            await self._control_request(session)
            return
        # Enforce per-device permissions before any feature handling.
        required = self._required_permission(message, bool(session.session_id))
        if required is not None:
            current = self._session_permissions(session)
            if required not in current:
                await session.ws.send_str(
                    encode_message(error("forbidden", "permission denied"))
                )
                return
        # Single-controller gate for input messages (flag on only).
        if (
            self.single_controller
            and not session.is_controller
            and self._is_input_message(message)
        ):
            await session.ws.send_str(
                encode_message(error("controller_busy", "another session owns input"))
            )
            return
        if not session.session_id or getattr(message, "t", "") in _IDLE_ACTIVITY:
            self._registry.touch(session)
        if not isinstance(message, Move):
            session.moves.flush()
        if isinstance(message, ScreenStart):
            await self._screen.start(session, message)
        elif isinstance(message, ScreenUpdate):
            await self._screen.update(session, message)
        elif isinstance(message, ScreenStop):
            await self._screen.stop(session)
        elif isinstance(message, ScreenAck):
            self._screen.ack(session, message.seq)
        elif isinstance(message, AudioStart):
            if "audio" not in self.capabilities:
                await session.ws.send_str(
                    encode_message(
                        error("not_available", "audio streaming is unavailable")
                    )
                )
            else:
                await self._audio.start(session, message)
        elif isinstance(message, AudioStop):
            await self._audio.stop(session)
        elif isinstance(message, FileBegin):
            await self._files.begin(session, message)
        elif isinstance(message, FileCreditRequest):
            if "files.upload" not in self._session_permissions(session):
                await session.ws.send_str(
                    encode_message(error("forbidden", "permission denied"))
                )
            else:
                await self._files.request_credit(session, message)
        elif isinstance(message, FileEnd):
            await self._files.end(session, message)
        elif isinstance(message, FileCancel):
            await self._files.cancel(session, message)
        else:
            await self._input.dispatch(session, message)

    async def _control_request(self, session: Session) -> None:
        ws = session.ws
        granted, holder = self._arbiter.request_control(session)
        if granted:
            session.is_controller = True
            await ws.send_str(
                encode_message(ControlGranted(session=session.digest or session.device))
            )
        else:
            await ws.send_str(
                encode_message(
                    ControlDenied(code="controller_busy", holder=holder or "")
                )
            )

    def _session_permissions(self, session: Session) -> frozenset[str]:
        record = None
        if session.device_id:
            record = self.tokens.devices.get(session.device_id)
        if record is None and session.digest:
            record = self.tokens.devices.get_by_token_hash(session.digest)
        if record is not None:
            return frozenset(record.permissions)
        # Fail closed when a device record has been revoked or removed.
        return frozenset()

    @staticmethod
    def _is_input_message(message: BaseModel) -> bool:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            Hotkey,
            Key,
            KeyBatch,
            Media,
            Move,
            PointerAbs,
            Present,
            Scroll,
            System,
            TapAbs,
            Text,
            Up,
            Zoom,
        )

        return isinstance(
            message,
            (
                Move,
                Click,
                Down,
                Up,
                Scroll,
                Zoom,
                TapAbs,
                PointerAbs,
                Text,
                Key,
                KeyBatch,
                Hotkey,
                Media,
                Present,
                System,
            ),
        )

    @staticmethod
    def _required_permission(message: BaseModel, v2: bool = False) -> str | None:
        from pocketdesk.protocol.messages import (
            AudioStart,
            Click,
            ClipboardGet,
            ClipboardSet,
            ClipboardWatch,
            Down,
            FileBegin,
            FileCancel,
            FileCreditRequest,
            FileEnd,
            Hotkey,
            Key,
            KeyBatch,
            Media,
            Move,
            PointerAbs,
            Present,
            ScreenAck,
            ScreenStart,
            ScreenStop,
            ScreenUpdate,
            Scroll,
            System,
            TapAbs,
            Text,
            Up,
            Zoom,
        )

        if isinstance(
            message, (Move, Click, Down, Up, Scroll, Zoom, TapAbs, PointerAbs)
        ):
            return "input.pointer"
        if isinstance(message, (Text, Key, KeyBatch, Hotkey)):
            return "input.keyboard"
        if isinstance(message, (Media, Present)):
            return "input.media"
        if isinstance(message, (ClipboardSet, ClipboardGet)):
            return "clipboard.text"
        if isinstance(message, ClipboardWatch):
            return "clipboard.text" if message.enabled else None
        if isinstance(message, System):
            # v1 keeps the server-capability rule; v2 adds the per-device
            # ``input.system`` permission.
            return "input.system" if v2 else None
        if isinstance(message, AudioStart):
            return "audio.listen"
        if isinstance(message, (ScreenStart, ScreenUpdate, ScreenStop, ScreenAck)):
            return "screen.view"
        if isinstance(message, (FileBegin, FileCreditRequest, FileEnd, FileCancel)):
            return "files.upload"
        # Binary file chunks are handled separately; permission checked at begin.
        return None

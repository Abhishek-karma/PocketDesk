"""Split part of WebSocketServer (behaviour-preserving)."""

from __future__ import annotations

from pocketdesk.desktop import DesktopKind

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
        if isinstance(message, ApproveRequest):
            if not session.pending_approval:
                await session.ws.send_str(
                    encode_message(error("bad_message", "not pending"))
                )
                return
            if self.pairing is None or not session.approval_flow:
                await session.ws.send_str(
                    encode_message(error("not_available", "pairing unavailable"))
                )
                return
            internet = self._transport_profile() == "internet"
            route_id = ""
            if internet and self.relay_route_id is not None:
                route_id = self.relay_route_id() or ""
            try:
                self.pairing.consume_approval(
                    message.code,
                    session.approval_flow,
                    "" if internet else session.peer,
                    route_id=route_id,
                    device_id=session.device_id,
                    relay=internet,
                )
            except PairingError as exc:
                await session.ws.send_str(encode_message(error(exc.code, exc.msg)))
                if exc.close:
                    await self._close(session.ws, 4413)
                return
            session.approval_flow = ""
            if session.approval_handle is not None:
                cancel = getattr(session.approval_handle, "cancel", None)
                if callable(cancel):
                    cancel()
                session.approval_handle = None
            session.pending_approval = False
            self._audit(
                "approval_granted",
                device_id=session.device_id,
                device=session.device,
            )
            # Idle time starts when the session becomes active.
            self._registry.touch(session)
            await session.ws.send_str(
                encode_message(
                    SessionApproved(session=session.digest or session.device)
                )
            )
            return
        if session.pending_approval and not isinstance(message, Ping):
            await session.ws.send_str(
                encode_message(error("not_approved", "session is pending approval"))
            )
            return
        if isinstance(message, ControlRequest):
            await self._control_request(session)
            return
        if self._is_desktop_message(message):
            if not self._desktop_available:
                await session.ws.send_str(
                    encode_message(error("not_available", "no active desktop"))
                )
                return
            if (
                session.unattended
                and self._desktop_state.kind is not DesktopKind.ACTIVE
            ):
                await session.ws.send_str(
                    encode_message(
                        error(
                            "not_available",
                            "unattended session requires an unlocked desktop",
                        )
                    )
                )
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
        if getattr(message, "t", "") in _IDLE_ACTIVITY:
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
        elif isinstance(message, FileBegin):
            if (
                self._transport_profile() == "internet"
                and message.size > self.settings.relay_session_max_bytes
            ):
                # Keep the relay session cap as an early rejection boundary.
                await session.ws.send_str(
                    encode_message(
                        error(
                            "too_large",
                            "file exceeds the relay session limit",
                            message.id,
                        )
                    )
                )
            else:
                await self._files.begin(session, message)
        elif isinstance(message, FileCreditRequest):
            if session.pending_approval:
                await session.ws.send_str(
                    encode_message(error("not_approved", "session is pending approval"))
                )
            elif "files.upload" not in self._session_permissions(session):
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
        if session.permissions is not None:
            return session.permissions
        return frozenset()

    @staticmethod
    def _is_input_message(message: BaseModel) -> bool:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            Hotkey,
            Key,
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
                Hotkey,
                Media,
                Present,
                System,
            ),
        )

    @staticmethod
    def _is_desktop_message(message: BaseModel) -> bool:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            Hotkey,
            Key,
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
                Hotkey,
                Media,
                Present,
                System,
                ScreenStart,
                ScreenUpdate,
                ScreenStop,
                ScreenAck,
            ),
        )

    @staticmethod
    def _required_permission(message: BaseModel, v2: bool = False) -> str | None:
        from pocketdesk.protocol.messages import (
            Click,
            Down,
            FileBegin,
            FileCancel,
            FileCreditRequest,
            FileEnd,
            Hotkey,
            Key,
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
        if isinstance(message, (Text, Key, Hotkey)):
            return "input.keyboard"
        if isinstance(message, (Media, Present)):
            return "input.media"
        if isinstance(message, System):
            # v1 keeps the server-capability rule; v2 adds the per-device
            # ``input.system`` permission.
            return "input.system" if v2 else None
        if isinstance(message, (ScreenStart, ScreenUpdate, ScreenStop, ScreenAck)):
            return "screen.view"
        if isinstance(message, (FileBegin, FileCreditRequest, FileEnd, FileCancel)):
            return "files.upload"
        # Binary file chunks are handled separately; permission checked at begin.
        return None

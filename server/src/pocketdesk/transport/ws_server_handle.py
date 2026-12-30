"""Split part of WebSocketServer (behaviour-preserving)."""

from __future__ import annotations

from .ws_server_common import *
from .ws_server_core import WebSocketServerProtocol


class WebSocketServerHandle(WebSocketServerProtocol):
    async def handle(self, request: web.Request) -> web.StreamResponse:
        peer = request.remote or ""
        if not is_private_ip(peer):
            LOGGER.warning("refused_foreign_ip ip=%s", peer)
            return web.json_response(
                encode_message(error("forbidden", "connection refused")), status=403
            )
        if self.paused:
            return web.json_response(
                encode_message(error("not_available", "server is paused")), status=503
            )

        ws = web.WebSocketResponse(max_msg_size=WS_MAX_MESSAGE_BYTES, compress=False)
        await ws.prepare(request)
        loop = asyncio.get_running_loop()
        self._loop: asyncio.AbstractEventLoop | None = loop
        session = Session(
            ws=ws,
            peer=peer,
            clock=self.clock,
            moves=MoveAccumulator(self.injectors.mouse.move),
            limiter=RateLimiter(self.clock),
            files=FileState(self._transfer_service),
        )

        hello_handle = loop.call_later(
            self.hello_timeout,
            lambda: asyncio.create_task(self._close(ws, 4401)),
        )
        import secrets

        challenge_nonce = secrets.token_urlsafe(32)
        session.challenge_nonce = challenge_nonce
        await ws.send_str(
            encode_message(
                Challenge(
                    nonce=challenge_nonce,
                    server=self.settings.server_name,
                    identity=(
                        self.server_identity.fingerprint
                        if self.server_identity is not None
                        else None
                    ),
                )
            )
        )
        idle_handle = loop.call_later(
            self.idle_timeout,
            lambda: asyncio.create_task(self._close(ws, 4000)),
        )
        # idle_handle is the pre-auth traffic guard; session timers live on
        # the Session object after authentication.

        try:
            async for msg in ws:
                if msg.type is WSMsgType.TEXT:
                    try:
                        text_bytes = len(msg.data.encode("utf-8"))
                    except UnicodeEncodeError:
                        await ws.send_str(
                            encode_message(error("bad_message", "invalid UTF-8"))
                        )
                        continue
                    if text_bytes > 65_536:
                        await self._close(ws, 4409)
                        break
                    try:
                        parsed = parse_client_message(msg.data)
                    except ProtocolError as exc:
                        if session.authenticated:
                            await ws.send_str(encode_message(error(exc.code, exc.msg)))
                        continue

                    if not session.authenticated:
                        session.pre_auth_attempts += 1
                        if session.pre_auth_attempts > 5:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many auth attempts")
                                )
                            )
                            await self._close(ws, 4413)
                            break
                        digest = None
                        if isinstance(parsed, Hello):
                            digest = await self._hello(session, parsed)
                        elif isinstance(parsed, HelloV2):
                            digest = await self._hello_v2(session, parsed)
                        elif isinstance(parsed, PairRequest):
                            await self._pair_request(session, parsed)
                        if digest is not None:
                            # Guard against revoke/pause racing with auth.
                            still_valid = self.tokens.devices.get(
                                session.device_id
                            ) or self.tokens.devices.get_by_token_hash(digest)
                            if still_valid is None:
                                await self._close(ws, 4401)
                                break
                            session.authenticated = True
                            hello_handle.cancel()
                            idle_handle.cancel()
                            self._registry.connect(digest, ws)
                            self._arm_idle(session)
                            if self.paused:
                                await self._close(ws, 1001)
                                break
                        continue

                    message_type = str(getattr(parsed, "t", ""))
                    action = getattr(parsed, "a", None)
                    is_release = message_type in {"up", "audio_stop"} or (
                        message_type in {"key", "pointer_abs"} and action == "up"
                    )
                    decision = (
                        None if is_release else session.limiter.check(message_type)
                    )
                    if decision is not None and decision.close:
                        if decision.emit_error:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many messages")
                                )
                            )
                        await self._close(ws, 4413)
                        break
                    if decision is not None and not decision.allowed:
                        if decision.emit_error:
                            await ws.send_str(
                                encode_message(
                                    error("rate_limited", "too many messages")
                                )
                            )
                        continue
                    before_activity = session.last_activity
                    try:
                        await self._dispatch(session, parsed)
                        if session.last_activity > before_activity:
                            self._arm_idle(session)
                    except Exception:
                        LOGGER.exception("input injection failed")
                        if not ws.closed:
                            await ws.send_str(
                                encode_message(
                                    error("internal", "input injection failed")
                                )
                            )

                elif msg.type is WSMsgType.BINARY:
                    if not session.authenticated:
                        continue
                    frame_type = msg.data[0] if msg.data else None
                    max_frame = (
                        MAX_CREDIT_BINARY_FRAME
                        if frame_type == FILE_CHUNK
                        and self._files.is_credit_chunk(session, msg.data)
                        else MAX_BINARY_FRAME
                    )
                    if len(msg.data) > max_frame:
                        await self._close(ws, 4409)
                        break
                    if frame_type == SCREEN_FRAME:
                        await ws.send_str(
                            encode_message(
                                error(
                                    "bad_message",
                                    "screen frames are server-to-client",
                                )
                            )
                        )
                    elif frame_type == AUDIO_FRAME:
                        await ws.send_str(
                            encode_message(
                                error(
                                    "bad_message",
                                    "audio frames are server-to-client",
                                )
                            )
                        )
                    elif frame_type == FILE_CHUNK:
                        if "files.upload" not in self._session_permissions(session):
                            await ws.send_str(
                                encode_message(error("forbidden", "permission denied"))
                            )
                            continue
                        accepted = await self._files.handle_chunk(session, msg.data)
                        if accepted:
                            self._registry.touch(session)
                            self._arm_idle(session)
                    else:
                        await ws.send_str(
                            encode_message(error("bad_message", "unknown binary type"))
                        )

                elif msg.type in (WSMsgType.ERROR, WSMsgType.CLOSE, WSMsgType.CLOSED):
                    break
        finally:
            hello_handle.cancel()
            idle_handle.cancel()
            self._cancel_handle(session.idle_handle)
            self._arbiter.unregister(session)
            if session.session_id and session.device_id:
                now = self.clock.now()
                for sid, entry in list(self._recent_drops.items()):
                    dropped_at = entry[1] if isinstance(entry, tuple) else entry
                    if now - dropped_at > 120:
                        self._recent_drops.pop(sid, None)
                self._recent_drops[session.session_id] = (session.device_id, now)
            self._registry.remove(session)
            await self._screen.cleanup(session)
            await self._audio.cleanup(session)
            await self._files.cleanup(session)
            await self._input.cleanup(session)
            if session.authenticated:
                self._audit(
                    "session_end",
                    device_id=session.device_id,
                    device=session.device,
                )
            self._arbiter.release(session)

        return ws

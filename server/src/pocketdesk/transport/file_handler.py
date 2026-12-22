"""File upload handlers for one session."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING

from pocketdesk.files.transfer import TransferError
from pocketdesk.protocol.codec import (
    FILE_HEADER_SIZE,
    CodecError,
    decode_file_chunk,
)
from pocketdesk.protocol.messages import (
    FileBegin,
    FileCancel,
    FileCredit,
    FileCreditRequest,
    FileEnd,
    FileOk,
    FileProgress,
    encode_message,
    error,
)

if TYPE_CHECKING:
    from collections.abc import Callable

    from pocketdesk.transport.session import Session

LOGGER = logging.getLogger("pocketdesk.transport.ws")


class FileHandler:
    """Handles file_begin/end/cancel and binary chunks for one session."""

    def __init__(
        self,
        notify_received: Callable[[str, int], None],
        on_saved: Callable[[Session, str, int], None] | None = None,
    ) -> None:
        self._notify_received = notify_received
        self._on_saved = on_saved

    async def begin(self, session: Session, message: FileBegin) -> None:
        try:
            await asyncio.to_thread(
                session.files.service.begin,
                message.id,
                message.name,
                message.size,
                session_key=session.ws,
                owner=session.device_id,
                credit=message.credit is True,
            )
        except TransferError as exc:
            await session.ws.send_str(
                encode_message(error(exc.code, exc.msg, message.id))
            )
            return
        if message.credit is True:
            session.files.credit_ids.add(message.id)
        credit = (
            min(message.size, session.files.service.credit_window)
            if message.credit is True
            else 0
        )
        if credit:
            await session.ws.send_str(
                encode_message(FileCredit(id=message.id, bytes=credit))
            )

    def is_credit_chunk(self, session: Session, data: bytes) -> bool:
        """Return whether a binary frame belongs to a credit-mode upload."""
        if len(data) < FILE_HEADER_SIZE:
            return False
        try:
            transfer_id = decode_file_chunk(data).id
        except CodecError:
            return False
        return transfer_id in session.files.credit_ids

    async def request_credit(
        self, session: Session, message: FileCreditRequest
    ) -> None:
        granted = await asyncio.to_thread(
            session.files.service.request_credit,
            message.id,
            session_key=session.ws,
        )
        if granted:
            await session.ws.send_str(
                encode_message(FileCredit(id=message.id, bytes=granted))
            )
        else:
            await session.ws.send_str(
                encode_message(
                    error("bad_message", "credit is not available", message.id)
                )
            )

    async def end(self, session: Session, message: FileEnd) -> None:
        state = session.files
        try:
            name, size = await asyncio.to_thread(
                state.service.end,
                message.id,
                message.sha256,
                session_key=session.ws,
            )
        except TransferError as exc:
            state.last_progress.pop(message.id, None)
            state.credit_ids.discard(message.id)
            await session.ws.send_str(
                encode_message(error(exc.code, exc.msg, message.id))
            )
            return
        state.last_progress.pop(message.id, None)
        state.credit_ids.discard(message.id)
        await session.ws.send_str(encode_message(FileOk(id=message.id, size=size)))
        if self._on_saved is not None:
            self._on_saved(session, name, size)
        self._notify_received(name, size)

    async def cancel(self, session: Session, message: FileCancel) -> None:
        session.files.last_progress.pop(message.id, None)
        session.files.credit_ids.discard(message.id)
        try:
            await asyncio.to_thread(
                session.files.service.cancel, message.id, session_key=session.ws
            )
        except TransferError as exc:
            await session.ws.send_str(
                encode_message(error(exc.code, exc.msg, message.id))
            )

    async def handle_chunk(self, session: Session, data: bytes) -> bool:
        """Accept one file chunk; return False when it was rejected."""
        ws = session.ws
        try:
            chunk = decode_file_chunk(data)
        except CodecError:
            await ws.send_str(
                encode_message(error("bad_message", "invalid file chunk"))
            )
            return False
        try:
            received = await asyncio.to_thread(
                session.files.service.chunk,
                chunk.id,
                chunk.data,
                session_key=session.ws,
            )
        except TransferError as exc:
            await ws.send_str(encode_message(error(exc.code, exc.msg, chunk.id)))
            return False

        now = session.clock.now()
        last = session.files.last_progress.get(chunk.id)
        if last is None or now - last >= 0.5:
            session.files.last_progress[chunk.id] = now
            await ws.send_str(encode_message(FileProgress(id=chunk.id, bytes=received)))
        return True

    async def cancel_all(self, session: Session) -> None:
        """Stop every active upload and delete its partial file."""
        session.files.last_progress.clear()
        session.files.credit_ids.clear()
        await asyncio.to_thread(session.files.service.cleanup_session, session.ws)

    async def cleanup(self, session: Session) -> None:
        session.files.last_progress.clear()
        session.files.credit_ids.clear()
        await asyncio.to_thread(session.files.service.cleanup_session, session.ws)

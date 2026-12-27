import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi import FastAPI

from app import main
from app.services import whatsapp_outbox_worker


@pytest.mark.anyio
async def test_worker_continues_after_dispatch_exception(
    monkeypatch,
    caplog,
):
    created_sessions = [MagicMock(), MagicMock()]
    sessions = created_sessions.copy()
    monkeypatch.setattr(
        whatsapp_outbox_worker,
        "SessionLocal",
        lambda: sessions.pop(0),
    )
    monkeypatch.setattr(
        whatsapp_outbox_worker,
        "get_settings",
        lambda: SimpleNamespace(whatsapp_outbox_poll_interval_seconds=1),
    )
    dispatch = AsyncMock(
        side_effect=[
            RuntimeError("temporary test failure"),
            asyncio.CancelledError(),
        ]
    )
    monkeypatch.setattr(
        whatsapp_outbox_worker,
        "dispatch_due_outbound_messages",
        dispatch,
    )

    async def stop_after_one_poll(_):
        return None

    monkeypatch.setattr(
        whatsapp_outbox_worker,
        "asyncio",
        SimpleNamespace(sleep=stop_after_one_poll),
    )

    with caplog.at_level(logging.ERROR), pytest.raises(asyncio.CancelledError):
        await whatsapp_outbox_worker.run_outbox_retry_worker()

    assert dispatch.await_count == 2
    assert sessions == []
    assert all(db_session.close.called for db_session in created_sessions)
    assert "RuntimeError" in caplog.text


@pytest.mark.anyio
async def test_lifespan_cancels_outbox_worker_on_shutdown(monkeypatch):
    started = asyncio.Event()
    stopped = asyncio.Event()
    inbox_started = asyncio.Event()
    inbox_stopped = asyncio.Event()
    email_started = asyncio.Event()
    email_stopped = asyncio.Event()
    cleanup_started = asyncio.Event()
    cleanup_stopped = asyncio.Event()

    async def worker():
        started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            stopped.set()
            raise

    async def inbox_worker():
        inbox_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            inbox_stopped.set()
            raise

    async def cleanup_worker():
        cleanup_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            cleanup_stopped.set()
            raise

    async def email_worker():
        email_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            email_stopped.set()
            raise

    monkeypatch.setattr(main, "run_outbox_retry_worker", worker)
    monkeypatch.setattr(main, "run_inbound_inbox_worker", inbox_worker)
    monkeypatch.setattr(main, "run_email_outbox_worker", email_worker)
    monkeypatch.setattr(
        main,
        "run_pending_whatsapp_status_cleanup_worker",
        cleanup_worker,
    )

    async with main.lifespan(FastAPI()):
        await started.wait()
        await inbox_started.wait()
        await email_started.wait()
        await cleanup_started.wait()

    assert stopped.is_set()
    assert inbox_stopped.is_set()
    assert email_stopped.is_set()
    assert cleanup_stopped.is_set()


@pytest.mark.anyio
async def test_lifespan_email_shutdown_failure_does_not_block_other_cleanup(
    monkeypatch,
    caplog,
):
    email_started = asyncio.Event()
    email_stopped = asyncio.Event()
    outbox_stopped = asyncio.Event()
    inbox_stopped = asyncio.Event()

    async def email_worker():
        email_started.set()
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            email_stopped.set()
            raise RuntimeError("email shutdown failed") from None

    async def outbox_worker():
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            outbox_stopped.set()
            raise

    async def inbox_worker():
        try:
            await asyncio.Event().wait()
        except asyncio.CancelledError:
            inbox_stopped.set()
            raise

    async def cleanup_worker():
        await asyncio.Event().wait()

    monkeypatch.setattr(main, "run_email_outbox_worker", email_worker)
    monkeypatch.setattr(main, "run_outbox_retry_worker", outbox_worker)
    monkeypatch.setattr(main, "run_inbound_inbox_worker", inbox_worker)
    monkeypatch.setattr(
        main,
        "run_pending_whatsapp_status_cleanup_worker",
        cleanup_worker,
    )

    with caplog.at_level(logging.ERROR):
        async with main.lifespan(FastAPI()):
            await email_started.wait()

    assert email_stopped.is_set()
    assert outbox_stopped.is_set()
    assert inbox_stopped.is_set()
    assert "RuntimeError" in caplog.text

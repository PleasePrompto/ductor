"""Regression coverage for stale HTTP connections during long polling (#197)."""

from __future__ import annotations

from unittest.mock import Mock

import pytest
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.exceptions import TelegramConflictError, TelegramNetworkError
from aiogram.methods import GetUpdates
from aiohttp import ClientSession, TCPConnector

from ductor_bot.config import AgentConfig
from ductor_bot.messenger.telegram.app import TelegramBot


async def test_poll_network_errors_recycle_only_the_poll_connection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bot = TelegramBot(AgentConfig(telegram_token="123456:local-test")).bot_instance
    poll = GetUpdates(timeout=30)
    clients: list[ClientSession] = []
    error = TelegramNetworkError(method=poll, message="Request timeout error")
    # Successful or refused polls break the network-failure streak.
    results = iter([error] * 4 + [[], error, TelegramConflictError(method=poll, message="busy")])

    async def request(session, _bot, method, **kwargs):
        assert method is poll
        assert kwargs["timeout"] == 90
        client = await session.create_session()
        clients.append(client)
        result = next(results, error if client is clients[0] else [])
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(AiohttpSession, "make_request", request)
    async with bot.session:
        assert isinstance(bot.session, AiohttpSession)
        sending = await bot.session.create_session()
        assert isinstance(sending.connector, TCPConnector)
        clear_dns = Mock(wraps=sending.connector.clear_dns_cache)
        monkeypatch.setattr(sending.connector, "clear_dns_cache", clear_dns)
        for _ in range(4):
            with pytest.raises(TelegramNetworkError):
                await bot(poll, request_timeout=90)
        assert await bot(poll, request_timeout=90) == []
        with pytest.raises(TelegramNetworkError):
            await bot(poll, request_timeout=90)
        with pytest.raises(TelegramConflictError):
            await bot(poll, request_timeout=90)
        for _ in range(5):
            with pytest.raises(TelegramNetworkError):
                await bot(poll, request_timeout=90)
        assert clients[0].closed
        assert all(client is clients[0] for client in clients)
        clear_dns.assert_called_once_with()
        assert not sending.closed
        assert await bot(poll, request_timeout=90) == []
        assert clients[-1] is not clients[0]
    assert sending.closed
    assert clients[-1].closed

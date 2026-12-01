import asyncio

import pytest

from app.graph.budget import BudgetedProvider, Ledger, ledger_context
from app.llm.base import ChatMessage, LLMError, TokenUsage
from tests.fakes import ScriptedProvider

pytestmark = pytest.mark.anyio
USER = [ChatMessage(role="user", content="hello " * 400)]


def ledger(limit: int) -> Ledger:
    value = Ledger(limit=limit, charged=0, usage=TokenUsage())
    ledger_context.set(value)
    return value


async def test_budget_charges_what_was_spent_not_the_retry_reservation():
    scripted = ScriptedProvider(*["ok"] * 30)
    provider = BudgetedProvider(scripted, 4096)
    spent = ledger(60_000)
    for _ in range(30):
        await provider.chat(USER)
    assert spent.charged == 30 * 15
    assert spent.usage.total_tokens == 30 * 15


async def test_budget_still_refuses_a_request_that_cannot_fit():
    provider = BudgetedProvider(ScriptedProvider("ok"), 4096)
    ledger(2_000)
    with pytest.raises(LLMError, match="workflow_token_budget_exhausted"):
        await provider.chat(USER)


async def test_a_failed_call_keeps_one_reservation_not_all_retries():
    provider = BudgetedProvider(ScriptedProvider(LLMError("llm_unavailable")), 4096)
    spent = ledger(60_000)
    with pytest.raises(LLMError, match="llm_unavailable"):
        await provider.chat(USER)
    assert 0 < spent.charged < 12_000


async def test_overlapping_calls_are_all_charged():
    scripted = ScriptedProvider("ok", "ok")
    reply = scripted.chat

    async def slow_chat(*args, **kwargs):
        await asyncio.sleep(0.01)
        return await reply(*args, **kwargs)

    scripted.chat = slow_chat
    spent = ledger(60_000)
    provider = BudgetedProvider(scripted, 4096)
    await asyncio.gather(provider.chat(USER), provider.chat(USER))
    assert spent.charged == spent.usage.total_tokens == 2 * 15


async def test_the_whole_remaining_budget_is_usable_for_a_late_call():
    provider = BudgetedProvider(ScriptedProvider("ok"), 4096)
    spent = ledger(60_000)
    spent.charged = 60_000 - 8_000
    await provider.chat(USER)
    assert spent.charged == 60_000 - 8_000 + 15

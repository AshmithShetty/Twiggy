"""Opt-in smoke test against the configured AWS Bedrock account."""

import asyncio
import os

import pytest

from app import bedrock_chat
from app.agent import TOOL_SCHEMAS
from app.config import settings


@pytest.mark.skipif(os.getenv("RUN_BEDROCK_LIVE") != "1", reason="Set RUN_BEDROCK_LIVE=1 to call AWS")
def test_nova_2_lite_live_tool_call():
    assert settings.aws_bearer_token_bedrock and not settings.aws_bearer_token_bedrock.startswith("replace-")
    menu_tool = next(tool for tool in TOOL_SCHEMAS if tool["function"]["name"] == "get_menu")
    tools = bedrock_chat.bedrock_tools([menu_tool])
    tools["toolChoice"] = {"tool": {"name": "get_menu"}}

    response = asyncio.run(bedrock_chat.converse(
        [{"role": "user", "content": [{"text": "Call get_menu for restaurant R001."}]}],
        [{"text": "You are testing a food ordering tool. Call the requested tool."}],
        tools,
    ))

    assert response.tool_uses[0]["name"] == "get_menu"
    assert response.tool_uses[0]["input"]["restaurant_id"] == "R001"
    assert response.usage["input_tokens"] > 0


@pytest.mark.skipif(os.getenv("RUN_BEDROCK_LIVE") != "1", reason="Set RUN_BEDROCK_LIVE=1 to call AWS")
def test_nova_2_lite_live_final_text_stream():
    emitted: list[str] = []

    async def on_delta(text: str) -> None:
        emitted.append(text)

    messages = [{"role": "user", "content": [{"text": (
        'Conversation: User asked for a vegetarian dish. '
        'Validated tool result: Vegetable Dosa costs 250 rupees. '
        'Reply with one short sentence about this dish.'
    )}]}]
    response = asyncio.run(bedrock_chat.converse_text_stream(
        messages, [{"text": "Reply using only the validated tool result."}], on_delta,
    ))

    assert response.text.strip()
    assert "".join(emitted) == response.text
    assert response.usage["input_tokens"] > 0

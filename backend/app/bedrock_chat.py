from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from typing import Any, Callable, Awaitable

import boto3
from botocore.config import Config

from app.config import settings


@dataclass
class NovaResponse:
    message: dict[str, Any]
    usage: dict[str, int]

    @property
    def text(self) -> str:
        return "".join(block.get("text", "") for block in self.message["content"])

    @property
    def tool_uses(self) -> list[dict[str, Any]]:
        return [block["toolUse"] for block in self.message["content"] if "toolUse" in block]


def _bedrock_schema(schema: dict[str, Any]) -> dict[str, Any]:
    """Optional OpenAI-style nullable fields are omitted instead of sent as null."""
    converted = {key: value for key, value in schema.items() if key not in {"properties", "items", "type"}}
    kind = schema.get("type")
    if isinstance(kind, list):
        kind = next((item for item in kind if item != "null"), "string")
    if kind is not None:
        converted["type"] = kind
    if "properties" in schema:
        converted["properties"] = {name: _bedrock_schema(value) for name, value in schema["properties"].items()}
    if "items" in schema:
        converted["items"] = _bedrock_schema(schema["items"])
    return converted


def bedrock_tools(tool_schemas: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "tools": [
            {
                "toolSpec": {
                    "name": item["function"]["name"],
                    "description": item["function"]["description"],
                    "inputSchema": {"json": _bedrock_schema(item["function"]["parameters"])},
                }
            }
            for item in tool_schemas
        ],
        "toolChoice": {"auto": {}},
    }


def parse_converse_stream(events: Any, on_text: Callable[[str], None] | None = None) -> NovaResponse:
    blocks: dict[int, dict[str, Any]] = {}
    usage = {"input_tokens": 0, "output_tokens": 0}
    for event in events:
        if "contentBlockStart" in event:
            payload = event["contentBlockStart"]
            tool = payload.get("start", {}).get("toolUse")
            if tool is not None:
                blocks[payload["contentBlockIndex"]] = {"toolUse": {**tool, "input": ""}}
        elif "contentBlockDelta" in event:
            payload = event["contentBlockDelta"]
            index = payload["contentBlockIndex"]
            delta = payload["delta"]
            if "text" in delta:
                block = blocks.setdefault(index, {"text": ""})
                block["text"] += delta["text"]
                if on_text is not None:
                    on_text(delta["text"])
            if "toolUse" in delta:
                block = blocks[index]["toolUse"]
                block["input"] += delta["toolUse"].get("input", "")
        elif "contentBlockStop" in event:
            index = event["contentBlockStop"]["contentBlockIndex"]
            tool = blocks.get(index, {}).get("toolUse")
            if tool is not None:
                tool["input"] = json.loads(tool["input"] or "{}")
                if not isinstance(tool["input"], dict):
                    raise ValueError("Bedrock tool input must be an object.")
        elif "metadata" in event:
            reported = event["metadata"].get("usage", {})
            usage["input_tokens"] = int(reported.get("inputTokens", 0))
            usage["output_tokens"] = int(reported.get("outputTokens", 0))
    return NovaResponse(
        message={"role": "assistant", "content": [blocks[index] for index in sorted(blocks)]},
        usage=usage,
    )


def _converse_stream(
    messages: list[dict[str, Any]],
    system: list[dict[str, str]],
    tools: dict[str, Any] | None,
    on_text: Callable[[str], None] | None = None,
) -> NovaResponse:
    client = boto3.client(
        "bedrock-runtime",
        region_name=settings.aws_region,
        config=Config(connect_timeout=10, read_timeout=120, retries={"max_attempts": 2}),
    )
    request: dict[str, Any] = {
        "modelId": settings.bedrock_model_id,
        "messages": messages,
        "system": system,
        "inferenceConfig": {"maxTokens": 1024, "temperature": 0.2},
    }
    if tools is not None:
        request["toolConfig"] = tools
    response = client.converse_stream(**request)
    return parse_converse_stream(response["stream"], on_text)


async def converse(
    messages: list[dict[str, Any]],
    system: list[dict[str, str]],
    tools: dict[str, Any],
) -> NovaResponse:
    return await asyncio.to_thread(_converse_stream, messages, system, tools)


async def converse_text_stream(
    messages: list[dict[str, Any]],
    system: list[dict[str, str]],
    on_delta: Callable[[str], Awaitable[None]],
) -> NovaResponse:
    """Stream a final answer after tool use is complete, with no tool permissions."""
    loop = asyncio.get_running_loop()

    def forward(text: str) -> None:
        asyncio.run_coroutine_threadsafe(on_delta(text), loop).result()

    return await asyncio.to_thread(_converse_stream, messages, system, None, forward)

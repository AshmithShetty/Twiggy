from app import bedrock_chat
from app.agent import TOOL_SCHEMAS


def test_converse_stream_collects_text_tools_and_usage():
    deltas = []
    response = bedrock_chat.parse_converse_stream([
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "I found "}}},
        {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "a dish."}}},
        {"contentBlockStart": {"contentBlockIndex": 1, "start": {"toolUse": {"toolUseId": "tool-1", "name": "get_menu"}}}},
        {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": '{"restaurant_'}}}},
        {"contentBlockDelta": {"contentBlockIndex": 1, "delta": {"toolUse": {"input": 'id":"R001"}'}}}},
        {"contentBlockStop": {"contentBlockIndex": 1}},
        {"metadata": {"usage": {"inputTokens": 35, "outputTokens": 12}}},
    ], deltas.append)

    assert response.text == "I found a dish."
    assert deltas == ["I found ", "a dish."]
    assert response.tool_uses == [{"toolUseId": "tool-1", "name": "get_menu", "input": {"restaurant_id": "R001"}}]
    assert response.usage == {"input_tokens": 35, "output_tokens": 12}


def test_bedrock_tool_schemas_drop_optional_null_types():
    tools = bedrock_chat.bedrock_tools(TOOL_SCHEMAS)
    search = tools["tools"][0]["toolSpec"]

    assert tools["toolChoice"] == {"auto": {}}
    assert search["inputSchema"]["json"]["properties"]["max_price"] == {"type": "integer"}
    assert search["inputSchema"]["json"]["required"] == ["query", "veg_only", "jain_only", "limit"]


def test_nova_request_uses_configured_region_profile_and_converse_stream(monkeypatch):
    seen = {}

    class FakeClient:
        def converse_stream(self, **kwargs):
            seen.update(kwargs)
            return {"stream": [
                {"contentBlockDelta": {"contentBlockIndex": 0, "delta": {"text": "Hello"}}},
                {"metadata": {"usage": {"inputTokens": 7, "outputTokens": 2}}},
            ]}

    def fake_client(service_name, **kwargs):
        assert service_name == "bedrock-runtime"
        assert kwargs["region_name"] == "us-east-2"
        return FakeClient()

    monkeypatch.setattr(bedrock_chat.boto3, "client", fake_client)
    monkeypatch.setattr(bedrock_chat.settings, "aws_region", "us-east-2")
    monkeypatch.setattr(bedrock_chat.settings, "bedrock_model_id", "global.amazon.nova-2-lite-v1:0")
    result = bedrock_chat._converse_stream(
        [{"role": "user", "content": [{"text": "Hello"}]}],
        [{"text": "You are Genie."}],
        bedrock_chat.bedrock_tools(TOOL_SCHEMAS),
    )

    assert seen["modelId"] == "global.amazon.nova-2-lite-v1:0"
    assert seen["messages"][0]["content"] == [{"text": "Hello"}]
    assert seen["toolConfig"]["toolChoice"] == {"auto": {}}
    assert result.text == "Hello"
    assert result.usage == {"input_tokens": 7, "output_tokens": 2}

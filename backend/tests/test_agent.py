import asyncio
from types import SimpleNamespace

from app import agent
from app.models import User


def test_ambiguous_sample_requests_get_one_clarifying_question(db):
    customer = db.get(User, "user-1")

    async def run():
        vague = await agent.respond_to_chat(db, customer, message="something nice", session_id=None)
        follow_up = await agent.respond_to_chat(db, customer, message="make it two", session_id=None)
        return vague, follow_up

    vague, follow_up = asyncio.run(run())
    assert vague["reply"].count("?") == 1
    assert follow_up["reply"] == "Which dish should I make two of?"
    assert vague["tool_calls"] == []


def test_genie_streams_final_model_text(monkeypatch, db):
    customer = db.get(User, "user-1")
    emitted: list[str] = []

    class FakeStream:
        async def __aiter__(self):
            for text in ("A safe ", "option."):
                yield SimpleNamespace(
                    choices=[SimpleNamespace(delta=SimpleNamespace(content=text, tool_calls=None))],
                    usage=None,
                )
            yield SimpleNamespace(
                choices=[],
                usage=SimpleNamespace(prompt_tokens=20, completion_tokens=5),
            )

    class FakeCompletions:
        async def create(self, **kwargs):
            assert kwargs["model"] == "openai/gpt-oss-20b"
            assert kwargs["stream"] is True
            assert kwargs["stream_options"] == {"include_usage": True}
            return FakeStream()

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs == {
                "api_key": "test-key",
                "base_url": "https://api.groq.com/openai/v1",
            }
            self.chat = SimpleNamespace(completions=FakeCompletions())

        async def close(self):
            return None

    monkeypatch.setattr(agent.settings, "groq_api_key", "test-key")
    monkeypatch.setattr(agent.settings, "groq_base_url", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(agent.settings, "groq_model", "openai/gpt-oss-20b")
    monkeypatch.setattr(agent, "AsyncOpenAI", FakeClient)

    async def receive_delta(text: str) -> None:
        emitted.append(text)

    async def run():
        return await agent.respond_to_chat(
            db,
            customer,
            message="Find a mild dinner",
            session_id=None,
            on_delta=receive_delta,
        )

    result = asyncio.run(run())
    assert result["reply"] == "A safe option."
    assert "".join(emitted) == result["reply"]
    assert result["usage"] == {"input_tokens": 20, "output_tokens": 5}
    assert result["streamed_text"] is True


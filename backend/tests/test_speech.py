import asyncio
from io import BytesIO
from types import SimpleNamespace

import pytest
from fastapi import HTTPException, UploadFile
from starlette.datastructures import Headers

from app import main
from app.models import User


def audio_file(filename: str = "voice.webm", content: bytes = b"audio") -> UploadFile:
    return UploadFile(
        filename=filename,
        file=BytesIO(content),
        headers=Headers({"content-type": "audio/webm"}),
    )


def test_speech_transcription_uses_configured_groq_model(monkeypatch, db):
    customer = db.get(User, "user-1")
    calls = []

    class FakeTranscriptions:
        async def create(self, **kwargs):
            calls.append(kwargs)
            return SimpleNamespace(text="Find a mild dosa")

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs == {
                "api_key": "test-key",
                "base_url": "https://api.groq.com/openai/v1",
            }
            self.audio = SimpleNamespace(transcriptions=FakeTranscriptions())

        async def close(self):
            return None

    monkeypatch.setattr(main.settings, "groq_api_key", "test-key")
    monkeypatch.setattr(main.settings, "groq_base_url", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(main.settings, "groq_transcription_model", "whisper-large-v3-turbo")
    monkeypatch.setattr(main, "AsyncOpenAI", FakeClient)

    result = asyncio.run(main.transcribe_speech(file=audio_file(), user=customer))

    assert result == {"text": "Find a mild dosa"}
    assert calls == [
        {
            "model": "whisper-large-v3-turbo",
            "file": ("recording.webm", b"audio", "audio/webm"),
            "response_format": "json",
        }
    ]


def test_speech_transcription_rejects_unsupported_file_types(db):
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.transcribe_speech(file=audio_file("voice.txt"), user=db.get(User, "user-1")))

    assert error.value.status_code == 415


def test_speech_transcription_requires_groq_key(monkeypatch, db):
    monkeypatch.setattr(main.settings, "groq_api_key", "")

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.transcribe_speech(file=audio_file(), user=db.get(User, "user-1")))

    assert error.value.status_code == 503

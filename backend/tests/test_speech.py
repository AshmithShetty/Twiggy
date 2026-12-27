import asyncio
from io import BytesIO

import httpx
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


def test_speech_transcription_uses_configured_groq_transcription_model(monkeypatch, db):
    customer = db.get(User, "user-1")
    calls = []

    class FakeClient:
        def __init__(self, **kwargs):
            assert kwargs == {"timeout": 60}

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return None

        async def post(self, url, **kwargs):
            calls.append((url, kwargs))
            return httpx.Response(200, json={"text": "Find a mild dosa"}, request=httpx.Request("POST", url))

    monkeypatch.setattr(main.settings, "groq_api_key", "test-key")
    monkeypatch.setattr(main.settings, "groq_base_url", "https://api.groq.com/openai/v1")
    monkeypatch.setattr(main.settings, "groq_transcription_model", "whisper-large-v3-turbo")
    monkeypatch.setattr(main.httpx, "AsyncClient", FakeClient)

    result = asyncio.run(main.transcribe_speech(file=audio_file(), user=customer))

    assert result == {"text": "Find a mild dosa"}
    assert calls == [(
        "https://api.groq.com/openai/v1/audio/transcriptions",
        {
            "headers": {"Authorization": "Bearer test-key"},
            "data": {"model": "whisper-large-v3-turbo", "response_format": "json"},
            "files": {"file": ("recording.webm", b"audio", "audio/webm")},
        },
    )]


def test_speech_transcription_rejects_unsupported_file_types(db):
    with pytest.raises(HTTPException) as error:
        asyncio.run(main.transcribe_speech(file=audio_file("voice.txt"), user=db.get(User, "user-1")))

    assert error.value.status_code == 415


def test_speech_transcription_requires_groq_key(monkeypatch, db):
    monkeypatch.setattr(main.settings, "groq_api_key", "")

    with pytest.raises(HTTPException) as error:
        asyncio.run(main.transcribe_speech(file=audio_file(), user=db.get(User, "user-1")))

    assert error.value.status_code == 503

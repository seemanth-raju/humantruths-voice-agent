import pytest
from app.providers import build_stt, build_tts


@pytest.fixture(autouse=True)
def no_english_override(monkeypatch):
    monkeypatch.delenv("ENGLISH_STT_PROVIDER", raising=False)



@pytest.mark.parametrize("choice,key,expected", [
    ("deepgram", "DEEPGRAM_API_KEY", "DeepgramSTTService"),
    ("gladia", "GLADIA_API_KEY", "ProxyAwareGladiaSTTService"),
    ("elevenlabs", "ELEVENLABS_API_KEY", "ContextualScribeSTTService"),
])
def test_stt_factory(monkeypatch, choice, key, expected):
    monkeypatch.setenv("STT_PROVIDER", choice)
    monkeypatch.setenv(key, "fake")
    if choice == "deepgram":
        monkeypatch.setattr("pipecat.services.deepgram.stt.AsyncDeepgramClient", lambda **kw: object())
    assert type(build_stt()).__name__ == expected


@pytest.mark.parametrize("choice,key,voice,expected", [
    ("cartesia", "CARTESIA_API_KEY", "CARTESIA_VOICE_ID", "CartesiaTTSService"),
    ("elevenlabs", "ELEVENLABS_API_KEY", "ELEVENLABS_VOICE_ID", "ElevenLabsTTSService"),
])
def test_tts_factory(monkeypatch, choice, key, voice, expected):
    monkeypatch.setenv("TTS_PROVIDER", choice)
    monkeypatch.setenv(key, "fake")
    monkeypatch.setenv(voice, "fake")
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_flash_v2_5")
    monkeypatch.delenv("ELEVENLABS_ENGLISH_MODEL", raising=False)
    assert type(build_tts()).__name__ == expected


def test_missing_key(monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "deepgram")
    monkeypatch.delenv("DEEPGRAM_API_KEY", raising=False)
    with pytest.raises(RuntimeError, match="DEEPGRAM_API_KEY"):
        build_stt()


@pytest.mark.parametrize("profile,strict,expected", [
    ("ln", "0", ["ln", "fr"]),
    ("fr", "0", ["fr", "ln"]),
    ("en", "0", ["en"]),
    ("ln", "1", ["ln"]),
])
def test_gladia_language_scope(monkeypatch, profile, strict, expected):
    monkeypatch.setenv("STT_PROVIDER", "gladia")
    monkeypatch.setenv("GLADIA_API_KEY", "fake")
    monkeypatch.setenv("GLADIA_LINGALA_ONLY", strict)
    stt = build_stt(profile)
    payload = stt._prepare_settings()
    assert payload["language_config"] == {
        "languages": expected, "code_switching": len(expected) > 1,
    }
    assert payload["realtime_processing"]["translation"] is False

@pytest.mark.asyncio
async def test_eleven_v4_http_factory(monkeypatch):
    import aiohttp
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "fake")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "fake")
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v4")
    monkeypatch.delenv("ELEVENLABS_ENGLISH_MODEL", raising=False)
    async with aiohttp.ClientSession() as session:
        assert type(build_tts(session)).__name__ == "ElevenLabsHttpTTSService"


@pytest.mark.asyncio
async def test_multilingual_profile_uses_v3_with_language_code(monkeypatch):
    from pipecat.services.elevenlabs.tts import ELEVENLABS_MULTILINGUAL_MODELS
    from pipecat.services.settings import TTSSettings
    from pipecat.transcriptions.language import Language
    from unittest.mock import AsyncMock, MagicMock
    monkeypatch.setenv("TTS_PROVIDER", "elevenlabs")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "fake")
    monkeypatch.setenv("ELEVENLABS_VOICE_ID", "fake")
    monkeypatch.setenv("ELEVENLABS_MODEL", "eleven_v4")  # stale local configuration
    http = MagicMock()
    tts = build_tts(http, language="ln")
    assert tts._settings.model == "eleven_v3"
    assert tts._settings.language == "ln"
    assert "eleven_v3" in ELEVENLABS_MULTILINGUAL_MODELS
    response = MagicMock(status=400)
    response.text = AsyncMock(return_value="test error")
    http.post.return_value.__aenter__ = AsyncMock(return_value=response)
    http.post.return_value.__aexit__ = AsyncMock(return_value=False)
    # A fake response avoids all network traffic; inspect the actual outgoing
    # payload built by the pinned Pipecat implementation.
    async for _ in tts.run_tts("Mbote", "test"):
        pass
    assert http.post.call_args.kwargs["json"]["language_code"] == "ln"
    assert http.post.call_args.kwargs["json"]["model_id"] == "eleven_v3"
    await tts._update_settings(TTSSettings(language=Language.FR))
    assert tts._settings.language == "fr"
    async for _ in tts.run_tts("Bonjour", "test"):
        pass
    assert http.post.call_args.kwargs["json"]["language_code"] == "fr"


def test_english_can_use_its_own_recogniser(monkeypatch):
    monkeypatch.setenv("STT_PROVIDER", "gladia")
    monkeypatch.setenv("ENGLISH_STT_PROVIDER", "elevenlabs")
    monkeypatch.setenv("GLADIA_API_KEY", "x")
    monkeypatch.setenv("ELEVENLABS_API_KEY", "x")
    assert type(build_stt("en")).__name__ == "ContextualScribeSTTService"
    assert type(build_stt("ln")).__name__ == "ProxyAwareGladiaSTTService"


@pytest.mark.asyncio
async def test_only_the_agents_words_prime_the_recogniser_and_only_once():
    import json
    from app.protocol import PROMPTS
    from app.scribe import _FirstChunkContext
    sent = []

    class Socket:
        async def send(self, message):
            sent.append(json.loads(message))
    socket = _FirstChunkContext(Socket(), PROMPTS["ln"]["greeting"])
    for _ in range(2):
        await socket.send(json.dumps({"message_type": "input_audio_chunk", "commit": False}))
    assert sent[0]["previous_text"] == PROMPTS["ln"]["greeting"] and "previous_text" not in sent[1]
    assert "nandimi" not in sent[0]["previous_text"].lower()

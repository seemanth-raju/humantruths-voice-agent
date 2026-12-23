"""ElevenLabs live recognition, told what language the call is in.

The language hint alone is not enough for Lingala: short answers came back as Italian,
Hindi or Cyrillic. The API accepts preceding text with the first audio of a session, and
with the agent's own opening words there the spelling stays Lingala. Only what the agent
says is ever sent: priming it with expected answers could make it hear a consent.
"""
import json

from pipecat.services.elevenlabs.stt import ElevenLabsRealtimeSTTService

from app.turns import KeepsFinalWords


class _FirstChunkContext:
    """Websocket wrapper that adds `previous_text` to the first audio message only."""
    def __init__(self, socket, text):
        self._socket, self._text = socket, text

    def __getattr__(self, name):
        return getattr(self._socket, name)

    def __aiter__(self):
        return self._socket.__aiter__()

    async def send(self, message):
        if self._text:
            data = json.loads(message)
            if data.get("message_type") == "input_audio_chunk":
                data["previous_text"], self._text = self._text, None
                message = json.dumps(data)
        await self._socket.send(message)


class ContextualScribeSTTService(KeepsFinalWords, ElevenLabsRealtimeSTTService):
    def __init__(self, *, context="", **kwargs):
        super().__init__(**kwargs)
        self._context = context

    async def _connect_websocket(self):
        await super()._connect_websocket()
        if self._websocket and self._context and not isinstance(self._websocket, _FirstChunkContext):
            self._websocket = _FirstChunkContext(self._websocket, self._context)

"""Opt-in, local demo recording. Never enabled implicitly for study participants."""
import os
import wave
from pathlib import Path

from pipecat.processors.audio.audio_buffer_processor import AudioBufferProcessor


class DemoRecording:
    """Write the participant (left) / agent (right) server-side PCM tracks."""
    def __init__(self, directory: Path, session_id: str):
        self.path = Path(directory) / f"{session_id}.wav"
        self.processor = AudioBufferProcessor(sample_rate=16000, num_channels=2,
                                              buffer_size=16000 * 2 * 5)
        self._writer = None
        self.frames = 0

        @self.processor.event_handler("on_audio_data")
        async def write_audio(processor, audio, sample_rate, channels):
            self.write(audio, sample_rate, channels)

    def write(self, audio, sample_rate, channels):
        if not audio:
            return
        if self._writer is None:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            # Exclusive creation prevents accidental overwrites; private file permissions.
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            self._file = os.fdopen(fd, "wb")
            self._writer = wave.open(self._file, "wb")
            self._writer.setnchannels(channels)
            self._writer.setsampwidth(2)
            self._writer.setframerate(sample_rate)
        self._writer.writeframesraw(audio)
        self.frames += len(audio) // (2 * channels)

    async def start(self):
        await self.processor.start_recording()

    async def close(self):
        try:
            await self.processor.stop_recording()
        finally:
            if self._writer is not None:
                self._writer.close()
                self._file.close()
                self._writer = None
        if self.frames:
            return {"mode": "opt_in_local_demo", "file": str(self.path),
                    "sample_rate": 16000, "channels": 2,
                    "duration_seconds": round(self.frames / 16000, 2),
                    "note": "Server-side audio; actual browser playback may differ."}
        return None

"""Replay the participant channel of a consenting demo WAV through live STT (no call).

Run from the repo root. Only sends the selected test audio to configured STT.
"""
import argparse
import asyncio
import json
import wave
from array import array

from dotenv import load_dotenv
from pipecat.frames.frames import InputAudioRawFrame, TranscriptionFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.providers import build_stt
from simulations.live import wait_for  # Also installs the safe provider log filter.


class Results(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.final = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM and isinstance(frame, TranscriptionFrame):
            self.final.append({"text": frame.text, "language": str(frame.language or "unknown")})
        await self.push_frame(frame, direction)


def participant_pcm(path, start, seconds):
    with wave.open(path, "rb") as wav:
        if wav.getsampwidth() != 2 or wav.getframerate() != 16000 or wav.getnchannels() not in (1, 2):
            raise ValueError("Expected 16 kHz, 16-bit PCM mono or stereo demo WAV")
        wav.setpos(min(int(start * 16000), wav.getnframes()))
        samples = array("h")
        samples.frombytes(wav.readframes(int(seconds * 16000)))
        return samples[::wav.getnchannels()].tobytes()


async def replay(path, start, seconds, language):
    load_dotenv(override=False)
    pcm = participant_pcm(path, start, seconds)
    if not pcm:
        raise ValueError("Selected clip is empty")
    stt, results = build_stt(language), Results()
    connected = asyncio.Event()

    @stt.event_handler("on_connected")
    async def ready(service):
        connected.set()

    task = PipelineTask(Pipeline([stt, results]), params=PipelineParams(audio_in_sample_rate=16000))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await wait_for(connected.is_set, "STT connected", timeout=20)
        clip = bytes(6400) + pcm + bytes(64000)
        for offset in range(0, len(clip), 640):
            await task.queue_frames([InputAudioRawFrame(clip[offset:offset+640], 16000, 1)])
            await asyncio.sleep(.02)
        await wait_for(lambda: bool(results.final), "Final transcript received", timeout=10)
        print(json.dumps(results.final, ensure_ascii=False, indent=2))
        return 0
    except Exception as exc:
        print(f"STT replay failed: {type(exc).__name__}")
        return 1
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("wav")
    parser.add_argument("--start", type=float, default=0)
    parser.add_argument("--seconds", type=float, default=10)
    parser.add_argument("--language", choices=["ln", "fr", "en"], default="ln")
    args = parser.parse_args()
    if args.start < 0 or args.seconds <= 0:
        parser.error("start must be nonnegative, seconds must be positive")
    raise SystemExit(asyncio.run(replay(args.wav, args.start, args.seconds, args.language)))


if __name__ == "__main__":
    main()

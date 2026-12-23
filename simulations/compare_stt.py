"""Compare live speech recognisers on the same audio, inside the same pipeline.

Usage: python -m simulations.compare_stt RUN_DIR [--recording call.wav]
RUN_DIR is a voice_converse output: its participant clips have known text.
"""
import argparse
import asyncio
import json
import time
import unicodedata
import wave
from pathlib import Path

import numpy as np
from dotenv import load_dotenv
from pipecat.frames.frames import TranscriptionFrame, VADUserStoppedSpeakingFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameProcessor

from app.pipeline import make_aggregator, voice_detector
from app.providers import build_stt
from simulations.audio import RATE, Timeline, inject


def letters(text):
    """Spelling varies in transcribed Lingala: compare letters only, without accents or spaces."""
    text = unicodedata.normalize("NFKD", text.lower().replace("ɛ", "e").replace("ɔ", "o"))
    return "".join(c for c in text if c.isalnum())


def error_rate(reference, heard):
    row = list(range(len(heard) + 1))
    for i, a in enumerate(reference, 1):
        previous, row[0] = row[0], i
        for j, b in enumerate(heard, 1):
            previous, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, previous + (a != b))
    return row[-1] / max(1, len(reference))


class Heard(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.finals, self.start, self.stops = [], 0.0, []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame):
            self.finals.append((time.monotonic() - self.start, str(frame.language), frame.text))
        elif isinstance(frame, VADUserStoppedSpeakingFrame):
            self.stops.append(time.monotonic() - self.start)
        await self.push_frame(frame, direction)


async def transcribe(provider, language, pcm):
    stt, heard = build_stt(language, provider=provider), Heard()
    task = PipelineTask(Pipeline([stt, heard, make_aggregator(voice_detector())]),
                        params=PipelineParams(audio_in_sample_rate=RATE), enable_rtvi=False)
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    await asyncio.sleep(4)
    heard.start = time.monotonic()
    await inject(task, Timeline(), pcm, 3)
    await task.cancel()
    await asyncio.wait_for(runner, 6)
    waits = [min(d) for s in heard.stops if (d := [t - s for t, _, _ in heard.finals if 0 <= t - s < 4])]
    return heard.finals, sorted(waits)[len(waits) // 2] if waits else None


def read(path):
    with wave.open(str(path)) as w:
        assert w.getframerate() == RATE
        return np.frombuffer(w.readframes(w.getnframes()), dtype=np.int16).reshape(-1, w.getnchannels())[:, 0]


async def main(args):
    load_dotenv(override=False)
    turns = [t for t in json.loads((args.run / "report.json").read_text())["turns"] if len(t["intended"].split()) > 4]
    jobs = []
    for provider in ("gladia", "elevenlabs"):
        gap, parts, marks, at = np.zeros(RATE * 2, dtype=np.int16), [], [], 0.0
        for t in turns:
            clip = read(args.run / f"participant_{t['turn']:02}.wav")
            marks.append(at)
            parts += [clip, gap]
            at += len(clip) / RATE + 2
        jobs.append(("clips", provider, args.language, np.concatenate(parts), marks))
        if args.recording:
            jobs.append(("recording", provider, "en", read(args.recording), []))
    results = await asyncio.gather(*(transcribe(p, lang, pcm.tobytes()) for _, p, lang, pcm, _ in jobs),
                                   return_exceptions=True)
    for (kind, provider, _, _, marks), result in zip(jobs, results):
        if isinstance(result, BaseException):
            print(f"== {kind} {provider}: {type(result).__name__} {result}")
            continue
        finals, wait = result
        print(f"== {kind} {provider}: final text {wait or -1:.2f}s after speech")
        if kind == "recording":
            for t, _, text in finals:
                print(f"   {t:6.1f} {text}")
            continue
        rates = []
        for n, t in enumerate(turns):
            end = marks[n + 1] + 1 if n + 1 < len(marks) else 1e9
            got = " ".join(x for at, _, x in finals if marks[n] + 1 <= at < end)
            rates.append(error_rate(letters(t["intended"]), letters(got)))
            print(f"   [{rates[-1]:.0%}] said:  {t['intended'][:150]}\n          heard: {got[:150]}")
        whole = error_rate(letters("".join(t["intended"] for t in turns)), letters("".join(x for _, _, x in finals)))
        print(f"   letter error over all clips {whole:.0%}; language labels {sorted({l for _, l, _ in finals})}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run", type=Path)
    parser.add_argument("--language", default="ln")
    parser.add_argument("--recording", type=Path)
    asyncio.run(main(parser.parse_args()))

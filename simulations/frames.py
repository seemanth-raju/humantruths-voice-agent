"""Offline full-call frame harness. Real Pipecat, simulated STT and audio output."""
import argparse
import asyncio
import json
import tempfile
from pathlib import Path

from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InterruptionFrame,
    TTSAudioRawFrame, TTSSpeakFrame, TranscriptionFrame,
    VADUserStartedSpeakingFrame, VADUserStoppedSpeakingFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask, PipelineParams
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor

from app.interview import Interview, utc
from app.pipeline import InterviewProcessor, OutputTelemetry, make_aggregator, LanguageEvidence
from app.validation import validate_record
from simulations.scenarios import SCENARIOS
from app.storage import Store


class SyntheticTTS(FrameProcessor):
    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSSpeakFrame):
            # Silence is a transport-level placeholder, not synthesized speech.
            await self.push_frame(TTSAudioRawFrame(audio=b"\0" * 640, sample_rate=16000, num_channels=1))
        else:
            await self.push_frame(frame, direction)


class SyntheticSpeaker(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.responses = 0
        self.barge_ins = 0
        self.playing = False

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TTSAudioRawFrame):
            self.responses += 1
            self.playing = True
            await self.push_frame(BotStartedSpeakingFrame(), FrameDirection.UPSTREAM)
            # Leave the greeting intentionally in progress to exercise barge-in.
            if self.responses > 1:
                self.playing = False
                await self.push_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
        elif isinstance(frame, InterruptionFrame) and self.playing:
            self.barge_ins += 1
            self.playing = False
            await self.push_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
        await self.push_frame(frame, direction)


async def until(predicate, timeout=6):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(0.02)


async def run(db, name="mixed"):
    scenario = SCENARIOS[name]
    state = Interview(language=scenario.language)
    store = Store(db)
    evidence = LanguageEvidence()
    policy = InterviewProcessor(state, store, evidence, hold=0)
    speaker = SyntheticSpeaker()
    task = PipelineTask(Pipeline([evidence, make_aggregator(), policy, SyntheticTTS(),
                                  OutputTelemetry(policy), speaker]),
                        params=PipelineParams(allow_interruptions=True))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await task.queue_frames([TTSSpeakFrame(state.start())])
        await until(lambda: speaker.playing and state.transcript[-1]["delivery"] == "started")
        if not scenario.interrupt_greeting:
            # Synthetic speaker keeps the greeting open; only barge-in scenarios are selected here.
            raise ValueError("Frame simulation expects an interruption scenario")
        for i, utterance in enumerate(scenario.turns):
            await task.queue_frames([VADUserStartedSpeakingFrame()])
            if i == 0:
                await until(lambda: speaker.barge_ins == 1)
            await task.queue_frames([TranscriptionFrame(utterance, "test", utc(), finalized=True),
                                     VADUserStoppedSpeakingFrame()])
            await until(lambda: speaker.responses == i + 2 and state.transcript[-1]["delivery"] == "completed")
        assert state.status == scenario.expected_status
        assert len(state.interruptions) == 1
        record = store.read(state.id)
        assert record is not None
        record["verification"] = {
            "mode": "synthetic_pipecat_frames",
            "audio_measured": False,
            "note": "Measured server frame timings with fake audio. Not speech-provider or browser latency.",
            "synthetic_speaker_barge_ins": speaker.barge_ins,
            "scenario": name, "structural_validation": validate_record(record),
        }
        assert record["verification"]["structural_validation"]["passed"]
        return record
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 5)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["mixed", "english"], default="mixed")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as directory:
        print(json.dumps(asyncio.run(run(Path(directory) / "calls.sqlite", args.scenario)), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

"""Opt-in paid-provider smoke test: synthetic PCM only, no microphone or secrets in logs."""
import argparse
import aiohttp
import asyncio
import json
import logging
import re
import tempfile
import time
from pathlib import Path

from dotenv import load_dotenv
from loguru import logger

# Provider URLs and failure bodies can contain credentials/session secrets.
logger.remove()
def safe_diagnostic(message):
    record = message.record
    text = record["message"]
    codes = re.findall(r"(?<!\d)(?:400|401|403|404|408|429|500|502|503)(?!\d)", text)
    error = record.get("exception")
    kind = error.type.__name__ if error else "provider_error"
    print(f"Diagnostic {record['name']}: {kind}; HTTP candidates={','.join(codes) or 'none'}", flush=True)
logger.add(safe_diagnostic, level="ERROR")
logging.disable(logging.CRITICAL)

from pipecat.frames.frames import (
    BotStartedSpeakingFrame, BotStoppedSpeakingFrame, InputAudioRawFrame,
    TranscriptionFrame, TTSAudioRawFrame, TTSSpeakFrame, TTSStoppedFrame,
)
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineTask, PipelineParams
from pipecat.processors.frame_processor import FrameProcessor, FrameDirection

from app.interview import Interview
from app.pipeline import make_aggregator, voice_detector, InterviewProcessor, OutputTelemetry, LanguageEvidence
from app.providers import build_stt, build_tts
from app.interviewer import build_interviewer
from pipecat.services.elevenlabs.tts import ElevenLabsHttpTTSService
from app.storage import Store


class Capture(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.audio = bytearray()
        self.responses = []
        self.first_audio_ms = None
        self.started_at = None
        self.rate = None

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM:
            if isinstance(frame, TTSAudioRawFrame):
                if not self.audio:
                    self.first_audio_ms = round((time.monotonic() - self.started_at) * 1000, 2) if self.started_at else None
                    await self.push_frame(BotStartedSpeakingFrame(), FrameDirection.UPSTREAM)
                self.audio.extend(frame.audio)
                self.rate = frame.sample_rate
            elif isinstance(frame, TTSStoppedFrame) and self.audio:
                self.responses.append((bytes(self.audio), self.rate, self.first_audio_ms))
                self.audio.clear()
                await self.push_frame(BotStoppedSpeakingFrame(), FrameDirection.UPSTREAM)
        await self.push_frame(frame, direction)


class TranscriptProbe(FrameProcessor):
    def __init__(self):
        super().__init__()
        self.final = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if direction == FrameDirection.DOWNSTREAM and isinstance(frame, TranscriptionFrame):
            self.final.append(frame.text)
        await self.push_frame(frame, direction)


async def wait_for(predicate, what, timeout=25):
    async with asyncio.timeout(timeout):
        while not predicate():
            await asyncio.sleep(.02)
    print(what, flush=True)


async def run(language="en", participant=None):
    load_dotenv(override=False)
    async with aiohttp.ClientSession(trust_env=True) as http_session:
        return await run_with_session(http_session, language, participant)


async def run_with_session(http_session, language, participant):
    stt, tts = build_stt(language), build_tts(http_session, language=language)
    stt_connected, tts_connected = asyncio.Event(), asyncio.Event()
    @stt.event_handler("on_connected")
    async def on_stt(service):
        stt_connected.set()
        print("Gladia WebSocket connected", flush=True)
    if isinstance(tts, ElevenLabsHttpTTSService):
        tts_connected.set()
    else:
        @tts.event_handler("on_connected")
        async def on_tts(service):
            tts_connected.set()
            print("ElevenLabs WebSocket connected", flush=True)
    with tempfile.TemporaryDirectory() as tmp:
        state = Interview(language=language)
        store = Store(Path(tmp) / "smoke.sqlite")
        evidence = LanguageEvidence()
        policy = InterviewProcessor(state, store, evidence, build_interviewer(http_session))
        capture, probe = Capture(), TranscriptProbe()
        pipeline = Pipeline([stt, probe, evidence, make_aggregator(voice_detector()),
                             policy, tts, OutputTelemetry(policy), capture])
        task = PipelineTask(pipeline, params=PipelineParams(
            audio_in_sample_rate=16000, audio_out_sample_rate=16000,
            allow_interruptions=True, enable_metrics=True))
        runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
        stage = "provider connection"
        try:
            await wait_for(lambda: stt_connected.is_set() and tts_connected.is_set(),
                           "Gladia connected; ElevenLabs adapter ready")
            stage = "synthetic participant TTS"
            capture.started_at = time.monotonic()
            await task.queue_frames([TTSSpeakFrame(participant or ("Yes, I agree." if language == "en" else "Nandimi." if language == "ln" else "Oui, j’accepte."))])
            await wait_for(lambda: len(capture.responses) >= 1, "ElevenLabs synthetic participant audio received")
            pcm, rate, first_audio = capture.responses[0]
            if rate != 16000:
                raise RuntimeError("unexpected sample rate")
            print(json.dumps({"synthetic_tts_first_audio_ms": first_audio,
                              "synthetic_audio_ms": round(len(pcm) / 32, 2)}), flush=True)
            stage = "interview greeting"
            capture.started_at = time.monotonic()
            await task.queue_frames([TTSSpeakFrame(state.start())])
            await wait_for(lambda: len(capture.responses) >= 2, "Live interview greeting generated")
            stage = "Gladia audio transcription and interview response"
            # Real-time 20 ms PCM chunks with silence for VAD endpointing.
            clip = bytes(6400) + pcm + bytes(64000)
            capture.started_at = time.monotonic()
            for offset in range(0, len(clip), 640):
                await task.queue_frames([InputAudioRawFrame(clip[offset:offset+640], 16000, 1)])
                await asyncio.sleep(.02)
            await wait_for(lambda: bool(probe.final), "Gladia produced a final transcript")
            await wait_for(lambda: len(capture.responses) >= 3, "Live interview response generated")
            result = {"transcript": probe.final, "consent": state.consent, "phase": state.phase,
                      "turn_metrics": [x for x in state.latency if x.get("kind") == "turn"],
                      "greeting_audio_ms": round(len(capture.responses[1][0])/32, 2),
                      "reply_audio_ms": round(len(capture.responses[2][0])/32, 2),
                      "mode": "synthetic_audio_live_providers_no_browser"}
            print(json.dumps(result, indent=2), flush=True)
            if state.consent is not True:
                raise RuntimeError("synthetic consent not recognized")
        except Exception as exc:
            # Only report the stage and exception type; never echo provider response bodies.
            print(f"Smoke test failed at {stage}: {type(exc).__name__}", flush=True)
            return 1
        finally:
            await task.cancel()
            try:
                await asyncio.wait_for(runner, 5)
            except Exception:
                pass
    return 0


async def tts_only(text, language="en"):
    load_dotenv(override=False)
    async with aiohttp.ClientSession(trust_env=True) as http_session:
        return await tts_with_session(http_session, text, language)


async def tts_with_session(http_session, text, language="en"):
    tts = build_tts(http_session, language=language)
    connected = asyncio.Event()
    if isinstance(tts, ElevenLabsHttpTTSService):
        connected.set()
    else:
        @tts.event_handler("on_connected")
        async def on_tts(service):
            connected.set()
    capture = Capture()
    task = PipelineTask(Pipeline([tts, capture]), params=PipelineParams(
        audio_out_sample_rate=16000, enable_metrics=True))
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await wait_for(connected.is_set, "ElevenLabs adapter ready")
        capture.started_at = time.monotonic()
        await task.queue_frames([TTSSpeakFrame(text)])
        await wait_for(lambda: len(capture.responses) >= 1, "ElevenLabs PCM speech generated")
        pcm, rate, first_audio = capture.responses[0]
        print(json.dumps({"provider": "elevenlabs", "audio_bytes": len(pcm),
                          "sample_rate": rate, "audio_duration_ms": round(len(pcm) / (rate * 2) * 1000, 2),
                          "first_audio_ms": first_audio, "mode": "live_tts_no_browser"}))
        return 0
    except Exception as exc:
        print(f"TTS smoke test failed: {type(exc).__name__}")
        return 1
    finally:
        await task.cancel()
        try:
            await asyncio.wait_for(runner, 5)
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--tts-only", action="store_true")
    parser.add_argument("--text", default=None, help="Synthetic TTS text or consent utterance")
    parser.add_argument("--language", choices=["en", "ln", "fr"], default="en")
    args = parser.parse_args()
    raise SystemExit(asyncio.run(tts_only(args.text or "Hello, thank you for joining.", args.language) if args.tts_only else run(args.language,args.text)))


if __name__ == "__main__":
    main()

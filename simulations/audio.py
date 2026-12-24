"""Live speech-to-speech simulation with paced audio, real VAD and recorded barge-in.

Only fictional scripted speech. Uses configured provider credits; never a microphone.
"""
import argparse
import asyncio
import json
import os
import time
import wave
from array import array
from pathlib import Path
from uuid import uuid4

import aiohttp
from dotenv import load_dotenv
from pipecat.frames.frames import InputAudioRawFrame, InterruptionFrame, TTSSpeakFrame, TTSUpdateSettingsFrame, TranscriptionFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.processors.frame_processor import FrameDirection, FrameProcessor
from pipecat.transports.base_output import BaseOutputTransport
from pipecat.transports.base_transport import TransportParams

from app.interview import Interview
from app.language import normalize, detect_languages
from pipecat.services.settings import TTSSettings
from pipecat.transcriptions.language import Language
from app.pipeline import InterviewProcessor, LanguageEvidence, OutputTelemetry, make_aggregator, voice_detector
from app.providers import build_stt, build_tts
from app.storage import Store
from app.validation import validate_record
from simulations.live import Capture, wait_for  # Safe provider log filtering.
from simulations.scenarios import Scenario, SCENARIOS

RATE = 16000
CHUNK = 640  # 20 ms, mono PCM16
JOIN_SECONDS = 0.1  # Chunks closer than this are one continuous sound in the recording.
DEMO = Scenario("ln", (
    "Parlons français.", "Oui, j'accepte.", "Oui.",
    "Je fais confiance au médecin.", "Nazali na confiance na monganga.",
    "Je veux arrêter.",
), "withdrawn", True)
FULL = Scenario("ln", (
    "Parlons français.", "Oui, j'accepte.", "Oui.",
    "Je fais confiance au médecin.", "Nazali na confiance na monganga.",
    "Ma famille a parlé des vaccins.", "Je voulais entendre un médecin.",
    "Je demande des informations au médecin parce que je lui fais confiance.",
    "Le transport coûte cher et la clinique est loin.",
), "completed", True)
AUDIO_SCENARIOS = {"demo": DEMO, "full": FULL, "mixed": SCENARIOS["mixed"], "english": SCENARIOS["english"],
                   **{name: case for name, case in SCENARIOS.items() if name.startswith(("control_", "minor_"))}}


def edit_distance(a, b):
    row = list(range(len(b) + 1))
    for i, x in enumerate(a, 1):
        new = [i]
        for j, y in enumerate(b, 1):
            new.append(min(new[-1] + 1, row[j] + 1, row[j-1] + (x != y)))
        row = new
    return row[-1]


def error_rates(reference, hypothesis):
    ref, hyp = normalize(reference), normalize(hypothesis)
    return {"wer": round(edit_distance(ref.split(), hyp.split()) / max(1, len(ref.split())), 4),
            "cer": round(edit_distance(ref, hyp) / max(1, len(ref)), 4)}


def write_wav(path, pcm, channels=1):
    with wave.open(str(path), "wb") as wav:
        wav.setnchannels(channels)
        wav.setsampwidth(2)
        wav.setframerate(RATE)
        wav.writeframes(pcm)


class Timeline:
    """Timestamp actual PCM writes; overlapping tracks remain audible in stereo."""
    def __init__(self):
        self.start = time.monotonic()
        self.tracks = [array("h"), array("h")]

    def ms(self):
        return round((time.monotonic() - self.start) * 1000, 2)

    def add(self, channel, pcm):
        track = self.tracks[channel]
        offset = round((time.monotonic() - self.start) * RATE)
        if offset - len(track) < RATE * JOIN_SECONDS:
            offset = len(track)  # Late by scheduling only: a gap here would be heard as a click.
        track.extend(array("h", [0]) * (offset - len(track)))
        track.frombytes(pcm)

    def save(self, path):
        left, right = self.tracks
        n = max(len(left), len(right))
        for track in (left, right):
            track.extend(array("h", [0]) * (n - len(track)))
        stereo = array("h", [0]) * (n * 2)
        stereo[::2], stereo[1::2] = left, right
        write_wav(path, stereo.tobytes(), 2)
        return round(n / RATE, 2)


class Pacer:
    """Sleep to a schedule, so small delays do not add up over a long sentence."""
    def __init__(self):
        self.due = 0.0

    async def wait(self, seconds):
        now = time.monotonic()
        if now - self.due > JOIN_SECONDS:
            self.due = now
        self.due += seconds
        await asyncio.sleep(max(0, self.due - now))


class RecordingOutput(BaseOutputTransport):
    """Use Pipecat's actual media sender/interrupt clearing; pace PCM as playback."""
    def __init__(self, timeline):
        super().__init__(TransportParams(audio_out_enabled=True, audio_out_sample_rate=RATE))
        self.timeline = timeline
        self.interruptions = []
        self.latest_audio_ms = None
        self.pacer = Pacer()

    async def start(self, frame):
        await super().start(frame)
        await self.set_transport_ready(frame)

    async def write_audio_frame(self, frame):
        self.latest_audio_ms = self.timeline.ms()
        self.timeline.add(1, frame.audio)
        await self.pacer.wait(len(frame.audio) / (RATE * 2))
        return True

    async def process_frame(self, frame, direction):
        if isinstance(frame, InterruptionFrame) and direction == FrameDirection.DOWNSTREAM:
            self.interruptions.append({"at_ms": self.timeline.ms(), "last_bot_audio_ms": self.latest_audio_ms})
        await super().process_frame(frame, direction)


class STTProbe(FrameProcessor):
    def __init__(self, timeline):
        super().__init__()
        self.timeline = timeline
        self.final = []

    async def process_frame(self, frame, direction):
        await super().process_frame(frame, direction)
        if isinstance(frame, TranscriptionFrame) and direction == FrameDirection.DOWNSTREAM:
            self.final.append({"text": frame.text, "language": str(frame.language or "unknown"), "at_ms": self.timeline.ms()})
        await self.push_frame(frame, direction)


async def generate_clips(http, scenario, output):
    (output / "participant_manifest.json").write_text(json.dumps({"references": scenario.turns}, ensure_ascii=False, indent=2))
    tts = build_tts(http, voice_id=os.getenv("SIMULATION_VOICE_ID"), language=scenario.language)
    capture = Capture()
    task = PipelineTask(Pipeline([tts, capture]), params=PipelineParams(audio_out_sample_rate=RATE), enable_rtvi=False)
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    clips = []
    try:
        for i, text in enumerate(scenario.turns, 1):
            _, scores = detect_languages(text)
            hint = "en" if scenario.language == "en" else ("fr" if scores["fr"] > scores["ln"] else "ln")
            await task.queue_frames([TTSUpdateSettingsFrame(delta=TTSSettings(language=Language(hint))), TTSSpeakFrame(text)])
            await wait_for(lambda: len(capture.responses) >= i, f"Generated participant clip {i}/{len(scenario.turns)}", 35)
            pcm, rate, _ = capture.responses[-1]
            if rate != RATE or not pcm:
                raise ValueError("Expected 16 kHz participant PCM")
            clips.append(pcm)
            write_wav(output / f"participant_{i:02}.wav", pcm)
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 6)
    return clips


def reuse_clips(source, scenario, output):
    """Reuse the exact original inputs after a provider/call failure without paying TTS again."""
    source = Path(source)
    manifest = json.loads((source / "participant_manifest.json").read_text())
    if manifest.get("references") != list(scenario.turns):
        raise ValueError("Participant references do not match this scenario")
    clips = []
    for i in range(1, len(scenario.turns) + 1):
        filename = f"participant_{i:02}.wav"
        with wave.open(str(source / filename), "rb") as wav:
            if (wav.getnchannels(), wav.getsampwidth(), wav.getframerate()) != (1, 2, RATE):
                raise ValueError("Participant clip must be mono 16 kHz PCM16")
            pcm = wav.readframes(wav.getnframes())
        if not pcm:
            raise ValueError("Empty participant clip")
        clips.append(pcm)
        write_wav(output / filename, pcm)
    (output / "participant_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2))
    return clips


def snapshot(state):
    return {"phase": state.phase, "status": state.status, "prompt_id": state.last_prompt_key, "language": state.language,
            "consent": state.consent, "eligible": state.eligible, "answers": len(state.answers)}


async def inject(task, timeline, pcm, silence_seconds=2):
    # Inject audio, not fake VAD/transcript/interruption frames.
    pacer = Pacer()
    for offset in range(0, len(pcm), CHUNK):
        chunk = pcm[offset:offset + CHUNK].ljust(CHUNK, b"\0")
        timeline.add(0, chunk)
        await task.queue_frames([InputAudioRawFrame(chunk, RATE, 1)])
        await pacer.wait(.02)
    # Silence allows the actual VAD and STT endpointer to finalize speech.
    for _ in range(int(silence_seconds / .02)):
        await task.queue_frames([InputAudioRawFrame(bytes(CHUNK), RATE, 1)])
        await pacer.wait(.02)


async def run_call(http, scenario, clips, output):
    # Scripted clips cannot follow generated questions, so this harness runs the reviewed
    # fallback policy; it measures speech, turn-taking and interruption, not interviewing.
    state, reference = Interview(language=scenario.language), Interview(language=scenario.language)
    store = Store(output / "interviews.sqlite3")
    timeline = Timeline()
    speaker = RecordingOutput(timeline)
    stt, tts = build_stt(scenario.language), build_tts(http, language=scenario.language)
    probe, evidence = STTProbe(timeline), LanguageEvidence()
    policy = InterviewProcessor(state, store, evidence, idle_timeout=0, hold=0)
    connected = asyncio.Event()

    @stt.event_handler("on_connected")
    async def ready(service):
        connected.set()

    task = PipelineTask(Pipeline([stt, probe, evidence, make_aggregator(voice_detector(), user_speech_timeout=0.4), policy, tts,
                                  OutputTelemetry(policy), speaker]), params=PipelineParams(
        audio_in_sample_rate=RATE, audio_out_sample_rate=RATE, allow_interruptions=True, enable_metrics=True), enable_rtvi=False)
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    report = {"mode": "live_provider_audio_simulation_no_browser", "turns": [], "expected_status": scenario.expected_status,
              "note": "Synthetic audio, real streaming STT/TTS and VAD; simulated paced output, not browser playout or native-speaker accuracy."}
    stage = "connect"
    try:
        await wait_for(connected.is_set, "Live STT connected", 25)
        reference.start()
        await task.queue_frames([TTSSpeakFrame(state.start())])
        await wait_for(lambda: state.transcript[0]["delivery"] == "started", "Greeting playback started", 30)
        if scenario.interrupt_greeting:
            await asyncio.sleep(.6)
        else:
            await wait_for(lambda: state.transcript[0]["delivery"] == "completed", "Greeting finished", 45)
        for i, (text, pcm) in enumerate(zip(scenario.turns, clips, strict=True), 1):
            stage = f"turn {i}"
            previous_count = sum(t["role"] == "assistant" for t in state.transcript)
            first = len(probe.final)
            reference.respond(text)
            entry = {"turn": i, "reference": text, "input_start_ms": timeline.ms(), "expected": snapshot(reference)}
            report["turns"].append(entry)
            await inject(task, timeline, pcm, 2)
            await wait_for(lambda: sum(t["role"] == "assistant" for t in state.transcript) > previous_count
                           and state.transcript[-1].get("delivery") in {"completed", "interrupted"}, f"Turn {i} playback finished", 50)
            received = probe.final[first:]
            hypothesis = " ".join(item["text"] for item in received)
            entry.update(actual=snapshot(state), recognized=received, **error_rates(text, hypothesis))
            # Never continue a fixed script after a gate, stage or question diverges.
            entry["state_match"] = entry["actual"] == entry["expected"]
            print(f"Turn {i}: {hypothesis!r}; state_match={entry['state_match']}", flush=True)
            if not entry["state_match"]:
                report["failure"] = f"State diverged at {stage}"
                break
    except Exception as exc:
        report["failure"] = f"{stage}: {type(exc).__name__}"
        print(report["failure"], flush=True)
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 6)
        state.mark_unconfirmed()
        record = state.record()
        report.update(actual_status=state.status, interruptions=state.interruptions,
                      output_interruptions=speaker.interruptions, all_recognized=probe.final,
                      duration_seconds=timeline.save(output / "call.wav"),
                      structural_validation=validate_record(record))
        report["minimum_duration_seconds"] = scenario.min_duration_seconds
        report["duration_passed"] = report["duration_seconds"] >= scenario.min_duration_seconds
        report["passed"] = (not report.get("failure") and state.status == scenario.expected_status
                            and (not scenario.interrupt_greeting or bool(state.interruptions))
                            and report["structural_validation"]["passed"] and report["duration_passed"])
        if state.interruptions and speaker.interruptions and report["turns"]:
            report["greeting_barge_in"] = {
                "input_start_to_interrupt_signal_ms": round(speaker.interruptions[0]["at_ms"] - report["turns"][0]["input_start_ms"], 2),
                "definition": "From initial injected PCM to output interruption signal; not acoustic onset or browser cutoff.",
            }
        (output / "interview.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))
        (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
        print(f"Recording and report: {output}; passed={report['passed']}", flush=True)
    return report


async def run(name, output, clips_from=None):
    load_dotenv(override=False)
    case = AUDIO_SCENARIOS[name]
    async with aiohttp.ClientSession(trust_env=True) as http:
        output.mkdir(parents=True, exist_ok=False)
        clips = reuse_clips(clips_from, case, output) if clips_from else await generate_clips(http, case, output)
        return await run_call(http, case, clips, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=AUDIO_SCENARIOS, default="demo")
    parser.add_argument("--output", type=Path, default=None)
    parser.add_argument("--clips-from", type=Path, help="Reuse an earlier matching run's participant WAVs without new participant TTS")
    args = parser.parse_args()
    output = args.output or Path("data/simulations") / f"{args.scenario}-{uuid4().hex[:8]}"
    raise SystemExit(0 if asyncio.run(run(args.scenario, output, args.clips_from))["passed"] else 1)


if __name__ == "__main__":
    main()

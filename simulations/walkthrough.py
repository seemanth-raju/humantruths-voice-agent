"""Build a narrated 3–5 minute walkthrough from a real synthetic harness recording.

Requires the configured ElevenLabs key, PyAV and Pillow. Not a screen capture and
not a simulated provider transcript: the call segment is the original PCM.
"""
import argparse
import json
import math
import statistics
import os
import asyncio
import aiohttp
from dotenv import load_dotenv
import tempfile
from pathlib import Path

import av
import numpy as np
from PIL import Image, ImageDraw

from simulations.visualize import RATE, font, wrap, frame_image, load_session

FPS = 10
W, H = 1280, 720
BG, PANEL, WHITE, MUTED, ACCENT = "#10171d", "#19262e", "#f2f4f6", "#a8b8c3", "#7ce0c4"


def slide(section, heading, lead, rows, footer):
    im = Image.new("RGB", (W, H), BG)
    draw = ImageDraw.Draw(im)
    draw.text((56, 32), "HumanTruths  /  Voice engineering take-home", fill=MUTED, font=font(19, True))
    draw.text((1055, 32), section, fill=ACCENT, font=font(17, True))
    draw.line((56, 72, 1224, 72), fill="#31404a", width=1)
    draw.text((56, 94), heading, fill=WHITE, font=font(42, True))
    for index, line in enumerate(wrap(draw, lead, font(23), 1135)):
        draw.text((58, 157 + index*30), line, fill=MUTED, font=font(23))
    y = 237
    for label, body in rows:
        draw.rounded_rectangle((56, y, 1224, y+105), radius=13, fill=PANEL, outline="#31404a")
        draw.text((77, y+15), label, fill=ACCENT, font=font(21, True))
        for index, line in enumerate(wrap(draw, body, font(19), 1120)):
            draw.text((77, y+49+index*24), line, fill=WHITE, font=font(19))
        y += 118
    draw.text((58, 675), footer, fill=MUTED, font=font(16))
    return np.asarray(im)


def narration(text, directory, index):
    # Short generated narration, clearly not the candidate's own voice.
    load_dotenv(override=False)
    voice = os.environ["ELEVENLABS_VOICE_ID"]
    async def synthesize():
        async with aiohttp.ClientSession(trust_env=True, timeout=aiohttp.ClientTimeout(total=90)) as client:
            async with client.post(
                f"https://api.elevenlabs.io/v1/text-to-speech/{voice}/stream",
                params={"output_format": "pcm_16000"},
                headers={"xi-api-key": os.environ["ELEVENLABS_API_KEY"]},
                json={"text": text, "model_id": "eleven_flash_v2_5", "language_code": "en"},
            ) as response:
                if response.status != 200:
                    raise RuntimeError(f"Narration synthesis failed: HTTP {response.status}")
                return await response.read()
    pcm = np.frombuffer(asyncio.run(synthesize()), dtype="<i2").copy()
    if len(pcm) < RATE:
        raise RuntimeError("Missing narration audio")
    pcm = np.concatenate((np.zeros(RATE//2, dtype="<i2"), pcm, np.zeros(RATE, dtype="<i2")))
    return np.column_stack((pcm, pcm))


def metrics(record):
    values = [x["vad_stop_to_first_audio_ms"] for x in record["latency"]
              if x.get("kind") == "turn" and x.get("vad_stop_to_first_audio_ms") is not None]
    return statistics.median(values), max(values)


def build(mixed, english, output):
    mixed_data, pcm = load_session(mixed)
    report = json.loads((mixed / "report.json").read_text())
    record = json.loads((mixed / "interview.json").read_text())
    eng_report = json.loads((english / "report.json").read_text())
    eng_record = json.loads((english / "interview.json").read_text())
    if not report["passed"] or not eng_report["passed"]:
        raise ValueError("A walkthrough needs successful, explicitly validated recordings")
    med, maximum = metrics(record)
    eng_med, eng_max = metrics(eng_record)
    barge = report["greeting_barge_in"]["input_start_to_interrupt_signal_ms"]
    answers = len(record["answers"])
    matches = sum(t.get("state_match", False) for t in report["turns"])
    sections = [
        (slide("01 · DESIGN", "A voice research instrument",
               "Lingala-first qualitative interview about vaccine perceptions. One modular Python pipeline; no cloud deployment.",
               [("Research discipline", "Verbal consent, adult eligibility, open questions, neutral follow-ups and a voluntary exit."),
                ("Voice pipeline", "SmallWebRTC or paced audio harness → Gladia streaming STT → Pipecat turn policy → ElevenLabs TTS."),
                ("Structured output", "SQLite stores gate outcomes, answer evidence, language switches, delivery state and latency.")],
               "Narration: synthetic English voice · all participant audio is fictional."),
         "This is a local Pipecat voice research instrument for the HumanTruths assignment. The goal is to understand vaccine perceptions, not to advise participants. A deterministic interview policy makes consent, adult eligibility, question order and withdrawal testable. Either browser WebRTC or the local audio harness feeds the same streaming speech and interview pipeline. The record links extracted answers to the participant transcript and stores the delivery and timing events."),
        (slide("02 · PROVIDERS", "Choose language support by model",
               "Provider documentation establishes candidates, not pronunciation or recognition quality.",
               [("Recognition", "Gladia US Connect, solaria-1, Lingala and French code-switching, translation disabled."),
                ("Synthesis", "Eleven v3 for Lingala/French with per-prompt language hints; Flash v2.5 for English."),
                ("Run locally", "./scripts/simulate.sh audio --scenario full   |   ./scripts/verify.sh")],
               "Next: original recorded PCM from the live provider harness, not browser playout."),
         "The speech providers are replaceable without rewriting the research policy. Gladia is scoped to Lingala and French, and translation is disabled. Eleven v3 explicitly lists Lingala, and every language switch updates the synthesis hint. For English regression, the faster Flash model is used. Watch the original mixed interview recording now. The synthetic participant interrupts the greeting in French, then the agent changes language, obtains consent and eligibility, and continues through the questions."),
        ("call", pcm),
        (slide("03 · EVIDENCE", "The call record is inspectable",
               f"Completed mixed interview: {matches}/{len(report['turns'])} expected transitions matched; {answers} recorded research answers.",
               [("Delivery and interruptions", f"Actual VAD triggered interruption; signal reached output {barge:.0f} ms after the first injected participant PCM."),
                ("Evidence links", "Each research answer includes a question ID, exact recognized text, lexical themes and the transcript index."),
                ("Independent validator", "Checks evidence integrity and closed consent/eligibility gates, separate from the interview code.")],
               "examples/sample_mixed_live.json and examples/sample_mixed_live_report.json"),
         f"The recorded mixed call reached the completed state with {matches} matching transitions and {answers} research answers. The output interruption signal occurred {barge:.0f} milliseconds after the first injected participant audio chunk. This is not an acoustic cancellation measurement. Each substantive answer links to its exact transcript evidence. An independent validator verifies these links and verifies that research answers are absent when the consent or eligibility gate is closed."),
        (slide("04 · LIMITS", "Measured latency, not a promise",
               "Timing shown is server VAD-stop to first synthesized PCM. Network playout and subjective speech quality are not included.",
               [("Mixed v3", f"Median {med/1000:.2f} s · maximum {maximum/1000:.2f} s in this recorded synthetic run."),
                ("English Flash", f"Median {eng_med/1000:.2f} s · maximum {eng_max/1000:.2f} s; {sum(t.get('state_match', False) for t in eng_report['turns'])}/{len(eng_report['turns'])} transitions matched."),
                ("Next validation", "Native-speaker pronunciation and mixed utterances; lexical theme errors; browser playout timing.")],
               "Run instructions, validation harness and provider research are included in the repository."),
         f"Measured server-side median latency was {med/1000:.2f} seconds for the mixed call and {eng_med/1000:.2f} seconds for English. Outliers remain; endpointing, provider final transcription and synthesis startup contribute. These are individual recorded synthetic calls, not population benchmarks. Lexical themes can miss misspelled words and native speaker review is still needed. The repository includes run instructions, tests, structured sample records and the model selection rationale. Thank you for reviewing.")
    ]
    with tempfile.TemporaryDirectory() as tmp:
        segments = []
        for i, (visual, content) in enumerate(sections):
            audio = content if isinstance(visual, str) else narration(content, Path(tmp), i)
            segments.append((visual, audio))
        duration = sum(len(a) for _, a in segments) / RATE
        if not 180 <= duration <= 300:
            raise ValueError(f"Walkthrough duration {duration:.1f}s outside 3–5 minutes")
        print(f"Rendering {duration:.1f}s walkthrough", flush=True)
        cursor = 0
        output.parent.mkdir(parents=True, exist_ok=True)
        with av.open(str(output), "w") as container:
            video = container.add_stream("libx264", rate=FPS)
            video.width, video.height, video.pix_fmt = W, H, "yuv420p"
            video.options = {"preset":"veryfast", "crf":"24"}
            audio_stream = container.add_stream("aac", rate=RATE)
            audio_stream.layout = "stereo"
            audio_stream.bit_rate = 64000
            for visual, samples in segments:
                frame_count = math.ceil(len(samples)*FPS/RATE)
                for i in range(frame_count):
                    image = frame_image(mixed_data, i/FPS) if isinstance(visual, str) else visual
                    vf = av.VideoFrame.from_ndarray(image, format="rgb24")
                    vf.pts = cursor//(RATE//FPS)
                    for packet in video.encode(vf): container.mux(packet)
                    start, end = i*RATE//FPS, min(len(samples), (i+1)*RATE//FPS)
                    chunk = samples[start:end]
                    if len(chunk) < RATE//FPS:
                        chunk = np.pad(chunk, ((0, RATE//FPS-len(chunk)), (0,0)))
                    af = av.AudioFrame.from_ndarray(np.ascontiguousarray(chunk).reshape(1,-1), format="s16", layout="stereo")
                    af.sample_rate, af.pts = RATE, cursor
                    for packet in audio_stream.encode(af): container.mux(packet)
                    cursor += RATE//FPS
            for packet in video.encode(): container.mux(packet)
            for packet in audio_stream.encode(): container.mux(packet)
    print(f"Saved {output} ({cursor/RATE:.1f}s)", flush=True)


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("mixed", type=Path)
    ap.add_argument("english", type=Path)
    ap.add_argument("--output", type=Path, default=Path("examples/walkthrough.mp4"))
    args = ap.parse_args()
    build(args.mixed, args.english, args.output)

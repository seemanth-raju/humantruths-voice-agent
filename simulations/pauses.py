"""Does the agent wait while someone pauses mid-answer?

Speaks scripted answers with a silence inserted between their parts through the live
speech pipeline, and reports whether the agent was heard before the answer was over.
Usage: python -m simulations.pauses
"""
import asyncio
import tempfile
from pathlib import Path

import aiohttp
from dotenv import load_dotenv
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask

from app.interview import Interview
from app.interviewer import build_interviewer
from app.pipeline import (InterviewProcessor, LanguageEvidence, OutputTelemetry, make_aggregator, voice_detector,
                          smart_turn_enabled)
from app.providers import build_stt, build_tts
from app.storage import Store
from simulations.audio import RATE, RecordingOutput, STTProbe, Timeline, inject
from simulations.live import wait_for
from simulations.voice_converse import PERSONA_VOICES, ParticipantVoice

ANSWERS = [
    (1.0, ["I just went to my doctor because I was feeling some kind of cold.",
           "But he checked and he said it's not good."]),
    (1.5, ["He said it's better to get the vaccination done.", "So, you know, I won't feel sick again."]),
    (2.0, ["After I got those shots, I felt a little feverish.",
           "But the doctor said it was my body fighting."]),
    (0, ["My local doctor told me."]),
    (2.5, ["It was not so hard. The only issue was the transport.",
           "Because in my area the transport is not so good."]),
]


async def case(limit, *args):
    async with limit:   # speech providers cap concurrent live sessions
        return await _case(*args)


async def _case(http, gap, parts, pcms, folder):
    state = Interview(language="en")
    state.start(), state.respond("yes"), state.respond("yes")
    state.transcript[-1]["delivery"] = "completed"
    timeline = Timeline()
    stt, evidence = build_stt("en"), LanguageEvidence()
    policy = InterviewProcessor(state, Store(folder / f"{gap}.sqlite3"), evidence, build_interviewer(http), idle_timeout=0)
    aggregator = make_aggregator(voice_detector(), smart_turn=smart_turn_enabled())
    policy.turn_analyzer = aggregator.turn_analyzer
    connected = asyncio.Event()

    @stt.event_handler("on_connected")
    async def ready(service):
        connected.set()

    task = PipelineTask(Pipeline([stt, STTProbe(timeline), evidence,
                                  aggregator,
                                  policy, build_tts(http, language="en"), OutputTelemetry(policy),
                                  RecordingOutput(timeline)]),
                        params=PipelineParams(audio_in_sample_rate=RATE, audio_out_sample_rate=RATE,
                                              allow_interruptions=True), enable_rtvi=False)
    runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
    try:
        await wait_for(connected.is_set, f"{gap}s: STT connected", 25)
        await inject(task, timeline, (b"\0\0" * int(RATE * gap)).join(pcms), 8)
        await wait_for(lambda: state.transcript[-1]["delivery"] in {"started", "completed"}, f"{gap}s: replied", 15)
        turn = [m for m in state.latency if m.get("kind") == "turn"][-1]
        joined = len(state.answers) == 1
        return {"pause_s": gap, "waited": joined and not state.withdrawn, "agent_cut_in": len(state.withdrawn),
                "one_answer": joined, "quiet_required": turn["quiet_required_s"], "llm_ms": (turn.get("llm") or {}).get("latency_ms"), "reply_after_ms": turn["vad_stop_to_first_audio_ms"],
                "heard": state.answers[0]["text"], "reply": state.transcript[-1]["text"]}
    except TimeoutError:
        return {"pause_s": gap, "waited": False, "error": "timeout", "answers": [a["text"] for a in state.answers],
                "held": policy._held_text, "speaking": policy.user_speaking, "last": state.transcript[-1]}
    finally:
        await task.cancel()
        await asyncio.wait_for(runner, 6)


async def main():
    load_dotenv(override=False)
    limit = asyncio.Semaphore(1)
    async with aiohttp.ClientSession(trust_env=True) as http:
        voice = ParticipantVoice(http, "en", PERSONA_VOICES["reluctant"])
        try:
            clips = [[await voice.say(p) for p in parts] for _, parts in ANSWERS]
        finally:
            await voice.close()
        with tempfile.TemporaryDirectory() as folder:
            results = await asyncio.gather(*(case(limit, http, gap, parts, pcm, Path(folder))
                                             for (gap, parts), pcm in zip(ANSWERS, clips)), return_exceptions=True)
    for r in results:
        print("RESULT", r if isinstance(r, dict) else repr(r), flush=True)
    raise SystemExit(0 if all(isinstance(r, dict) and r["waited"] for r in results) else 1)


if __name__ == "__main__":
    asyncio.run(main())

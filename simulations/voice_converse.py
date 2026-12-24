"""Unscripted voice interview: real pipeline, model-played participant speaking aloud.

The participant's words are written by an LLM playing a persona, synthesised with a
separate ElevenLabs voice, and injected as paced 16 kHz PCM. From there everything is
the production path: Silero VAD, ElevenLabs streaming STT, the interview policy, the LLM
interviewer, ElevenLabs TTS and Pipecat interruption handling. One participant turn
deliberately starts while the interviewer is still asking, to exercise barge-in.

Uses provider credits (ElevenLabs and the configured LLM). Fictional persona, no microphone.

    ./scripts/simulate.sh voice_converse --persona mother --minutes 6
"""
import argparse
import asyncio
import json
import os
from pathlib import Path
from uuid import uuid4

import aiohttp
from dotenv import load_dotenv
from pipecat.frames.frames import TTSSpeakFrame, TTSUpdateSettingsFrame
from pipecat.pipeline.pipeline import Pipeline
from pipecat.pipeline.runner import PipelineRunner
from pipecat.pipeline.task import PipelineParams, PipelineTask
from pipecat.services.settings import TTSSettings
from pipecat.transcriptions.language import Language

from app.interview import Interview, utc
from app.interviewer import build_interviewer
from app.language import detect_languages
from app.pipeline import InterviewProcessor, LanguageEvidence, OutputTelemetry, make_aggregator, voice_detector, smart_turn_enabled
from app.providers import build_stt, build_tts
from app.storage import Store
from app.validation import validate_record
from simulations.audio import RATE, RecordingOutput, STTProbe, Timeline, error_rates, inject, write_wav
from simulations.converse import NAMES, PARTICIPANT, PERSONAS, STYLES, participant_reply
from simulations.live import Capture, wait_for

GATES = {"ln": ("Ee, nandimi.", "Ee, nazali na mbula tuku misato na minei."),
         "fr": ("Oui, j'accepte.", "Oui, j'ai trente-quatre ans."),
         "en": ("Yes, I agree.", "Yes, I'm thirty four.")}


# ElevenLabs premade voices, distinct from the interviewer's, so the recording is easy to follow.
PERSONA_VOICES = {"mother": "XrExE9yKIg1WjnnlVkGX", "nurse_trust": "pqHfZKP75CvOlQylNhV4",
                  "reluctant": "TX3LPaxmHKxFdv7VOQHJ"}


class ParticipantVoice:
    """A second TTS pipeline that turns the simulated participant's text into PCM."""

    def __init__(self, http, language, voice_id):
        self.language = language
        self.tts = build_tts(http, voice_id=voice_id, language=language)
        self.capture = Capture()
        self.task = PipelineTask(Pipeline([self.tts, self.capture]),
                                 params=PipelineParams(audio_out_sample_rate=RATE), enable_rtvi=False,
                                 idle_timeout_secs=None)  # it never "speaks", so Pipecat would cancel it after 300 s
        self.runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(self.task))

    async def say(self, text):
        _, scores = detect_languages(text)
        hint = "en" if self.language == "en" else ("fr" if scores["fr"] > scores["ln"] + 1 else "ln")
        count = len(self.capture.responses)
        await self.task.queue_frames([TTSUpdateSettingsFrame(delta=TTSSettings(language=Language(hint))),
                                      TTSSpeakFrame(text)])
        await wait_for(lambda: len(self.capture.responses) > count, "participant speech synthesised", 40)
        pcm, rate, _ = self.capture.responses[-1]
        if rate != RATE or not pcm:
            raise ValueError("Expected 16 kHz participant PCM")
        return pcm

    async def close(self):
        await self.task.cancel()
        await asyncio.wait_for(self.runner, 6)


async def run(persona, language, minutes, barge_in_turn, max_turns, output, participant_model, barge_in_language=None,
              barge_in_after=1.0):
    load_dotenv(override=False)
    output.mkdir(parents=True, exist_ok=True)
    async with aiohttp.ClientSession(trust_env=True) as http:
        interviewer = build_interviewer(http)
        if interviewer is None:
            raise SystemExit("Configure GROQ_API_KEY: this harness exists to test the LLM interviewer by voice.")
        if interviewer.provider == "gemini" and "/" in participant_model:
            participant_model = "gemini-2.5-flash"   # the participant shares the configured provider
        state = Interview(language=language)
        state.max_duration_seconds = int(minutes * 60)
        state.max_probes = 3   # answers per objective, as before the limit became exact
        store = Store(output / "interviews.sqlite3")
        timeline = Timeline()
        speaker = RecordingOutput(timeline)
        stt, tts = build_stt(language), build_tts(http, language=language)
        probe, evidence = STTProbe(timeline), LanguageEvidence()
        policy = InterviewProcessor(state, store, evidence, interviewer, idle_timeout=15)
        aggregator = make_aggregator(voice_detector(), smart_turn=smart_turn_enabled())
        policy.turn_analyzer = aggregator.turn_analyzer
        connected = asyncio.Event()

        @stt.event_handler("on_connected")
        async def ready(service):
            connected.set()

        task = PipelineTask(Pipeline([stt, probe, evidence, aggregator, policy, tts,
                                      OutputTelemetry(policy), speaker]),
                            params=PipelineParams(audio_in_sample_rate=RATE, audio_out_sample_rate=RATE,
                                                  allow_interruptions=True, enable_metrics=True),
                            enable_rtvi=False)
        runner = asyncio.create_task(PipelineRunner(handle_sigint=False).run(task))
        voice = ParticipantVoice(http, language, os.getenv("SIMULATION_VOICE_ID") or PERSONA_VOICES[persona])
        system = PARTICIPANT.format(persona=PERSONAS[persona], language=NAMES[language],
                                    style=STYLES[language], special="")
        dialogue, turns = [], []
        report = {"mode": "live_voice_simulated_participant", "persona": persona, "language": language,
                  "note": "Participant words written by an LLM and spoken by TTS; everything after the "
                          "injected audio is the production pipeline. Not native-speaker evidence."}
        try:
            await wait_for(connected.is_set, "STT connected", 25)
            await task.queue_frames([TTSSpeakFrame(state.start())])
            gate_lines = list(GATES[language])
            afterthought = None  # (text, gloss, pcm) prepared for the barge-in turn
            for n in range(1, max_turns + 1):
                if state.status != "active":
                    break
                # Wait for the interviewer's current prompt to start playing.
                await wait_for(lambda: state.transcript[-1]["role"] == "assistant"
                               and state.transcript[-1]["delivery"] in {"started", "completed", "interrupted"},
                               f"turn {n}: interviewer speaking", 60)
                prompt_index = len(state.transcript) - 1
                question = state.transcript[prompt_index]["text"]
                dialogue.append({"speaker": "interviewer", "text": question})
                research = state.phase in {"research", "wrapup"}
                barge = afterthought is not None
                if barge:
                    # Realistic barge-in: the participant remembers something about their
                    # last answer and talks over the start of the next question.
                    text, gloss, pcm = afterthought
                    afterthought = None
                    await asyncio.sleep(barge_in_after)
                else:
                    # Write and voice the reply while the question is still playing.
                    if research:
                        text, gloss = await participant_reply(interviewer, system, dialogue, participant_model)
                    else:
                        text = gate_lines.pop(0) if gate_lines else "Ee."
                        gloss = text
                    pcm = await voice.say(text)
                    await wait_for(lambda: state.transcript[prompt_index]["delivery"] in {"completed", "interrupted"},
                                   f"turn {n}: question finished", 90)
                    await asyncio.sleep(0.6)
                write_wav(output / f"participant_{n:02}.wav", pcm)
                sent_at, first_final = utc(), len(probe.final)
                entry = {"turn": n, "intended": text, "intended_en": gloss, "barge_in": barge,
                         "question": question, "input_start_ms": timeline.ms()}
                turns.append(entry)
                dialogue.append({"speaker": "participant", "text": text})
                print(f"PARTICIPANT{' (barge-in)' if barge else ''}: {text}", flush=True)
                injecting = asyncio.create_task(inject(task, timeline, pcm, 1.5))
                if research and n + 1 == barge_in_turn and state.phase == "research":
                    # Prepare the afterthought now, while the interviewer is thinking.
                    spoken = NAMES[barge_in_language or language]
                    extra = system + ("\nYou have just remembered one more thing about what you said. Begin with a short "
                                      f"'sorry' or 'wait' in {spoken}, then add it in one or two sentences.")
                    if barge_in_language:
                        extra += f" Say this one remark entirely in {spoken}, as bilingual speakers do."
                    a_text, a_gloss = await participant_reply(interviewer, extra, dialogue, participant_model)
                    afterthought = (a_text, a_gloss, await voice.say(a_text))
                await injecting
                await wait_for(lambda: state.transcript[-1]["role"] == "assistant" and state.transcript[-1]["at"] > sent_at or state.status != "active",
                               f"turn {n}: interviewer replied", 90)
                # The policy's fallback text is replaced if the LLM's proposal is accepted, so
                # report what was actually sent to speech, not the first draft.
                reply_index = len(state.transcript) - 1
                await wait_for(lambda: state.transcript[reply_index]["delivery"] != "generated" or state.status != "active",
                               f"turn {n}: reply spoken", 30)
                heard = " ".join(item["text"] for item in probe.final[first_final:])
                entry.update(recognized=heard, **error_rates(text, heard))
                if barge:
                    entry["question_delivery"] = state.transcript[prompt_index]["delivery"]
                reply = state.transcript[reply_index]
                entry.update(reply=reply["text"], reply_en=reply.get("gloss_en"), reply_source=reply.get("prompt_source", "policy"))
                print(f"   heard: {heard}\nINTERVIEWER [{reply.get('prompt_id')}]: {reply['text']}"
                      + (f"\n   EN: {reply['gloss_en']}" if reply.get("gloss_en") else ""), flush=True)
            # Let the closing line play, then let the post-call analysis finish.
            await wait_for(lambda: state.transcript[-1]["delivery"] in {"completed", "interrupted"}, "close played", 45)
            await asyncio.sleep(1)
        except Exception as exc:
            report["failure"] = f"{type(exc).__name__}: {exc}"
            print(report["failure"], flush=True)
        finally:
            await task.cancel()
            await asyncio.wait_for(runner, 6)
            await voice.close()
            await policy.drain()
            state.mark_unconfirmed()
            if state.status == "active":
                state.finish("disconnected")
            store.save(state)
            record = state.record()
            turn_metrics = [m for m in record["latency"] if m.get("kind") == "turn"]

            def median(values):
                values = sorted(v for v in values if v is not None)
                return values[len(values) // 2] if values else None

            report.update(
                turns=turns, status=state.status, duration_seconds=timeline.save(output / "call.wav"),
                interruptions=len(state.interruptions),
                replies_withdrawn=len(state.withdrawn),
                barge_in_turns=[t for t in turns if t["barge_in"]],
                latency_ms={
                    "end_of_speech_to_turn_median": median(m.get("vad_stop_to_turn_ms") for m in turn_metrics),
                    "llm_median": median(m["llm"]["latency_ms"] for m in turn_metrics if m.get("llm")),
                    "turn_to_first_audio_median": median(m.get("turn_to_first_audio_ms") for m in turn_metrics),
                    "end_of_speech_to_first_audio_median": median(m.get("vad_stop_to_first_audio_ms") for m in turn_metrics),
                    "end_of_speech_to_first_audio_max": max((m["vad_stop_to_first_audio_ms"] for m in turn_metrics
                                                            if m.get("vad_stop_to_first_audio_ms")), default=None),
                },
                llm={"attempted": sum(1 for m in turn_metrics if m.get("llm")),
                     "applied": sum(1 for m in turn_metrics if m.get("llm", {}).get("status") == "applied")},
                word_error_rate_mean=round(sum(t.get("wer", 0) for t in turns) / max(1, len(turns)), 3),
                structural_validation=validate_record(record),
            )
            # A barge-in is handled either by stopping the agent or by withdrawing its reply.
            report["passed"] = (not report.get("failure") and state.status == "completed"
                                and report["interruptions"] + report["replies_withdrawn"] >= 1 and report["structural_validation"]["passed"])
            (output / "interview.json").write_text(json.dumps(record, ensure_ascii=False, indent=2))
            (output / "report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2))
            print(json.dumps({k: report[k] for k in ("status", "duration_seconds", "interruptions", "latency_ms",
                                                     "llm", "word_error_rate_mean", "passed")}, indent=2), flush=True)
            print(f"Output: {output}", flush=True)
        return report


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--persona", choices=PERSONAS, default="mother")
    parser.add_argument("--language", choices=["ln", "fr", "en"], default="ln")
    parser.add_argument("--minutes", type=float, default=6, help="Interview time limit before wrap-up.")
    parser.add_argument("--barge-in-turn", type=int, default=6, help="Participant turn that talks over the question.")
    parser.add_argument("--barge-in-language", choices=["ln", "fr", "en"], help="Language of that remark, to test switching.")
    parser.add_argument("--barge-in-after", type=float, default=1.0, help="Seconds into the question when it starts.")
    parser.add_argument("--max-turns", type=int, default=18)
    parser.add_argument("--participant-model", default="openai/gpt-oss-120b")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    output = args.output or Path("data/simulations") / f"voice-{args.persona}-{args.language}-{uuid4().hex[:6]}"
    report = asyncio.run(run(args.persona, args.language, args.minutes, args.barge_in_turn, args.max_turns,
                             output, args.participant_model, args.barge_in_language, args.barge_in_after))
    raise SystemExit(0 if report["passed"] else 1)


if __name__ == "__main__":
    main()

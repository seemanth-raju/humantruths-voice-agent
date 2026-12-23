"""Text-only interview between the real interviewer and a model-played participant.

An evaluation tool, not part of the agent: it exercises the interview policy and the
live LLM interviewer with unscripted answers, so conversation quality can be read
(with English glosses) without speaking Lingala. No audio, no speech credits.

    ./scripts/simulate.sh converse --persona mother --language ln
    ./scripts/simulate.sh converse --persona nurse_trust --language ln --max-probes 8 --output out.json
"""
import argparse
import asyncio
import json
from pathlib import Path

import aiohttp
from dotenv import load_dotenv

from app.interview import Interview
from app.interviewer import ProviderError, analyze_interview, build_interviewer, refresh_summary, step
from app.validation import validate_record

PERSONAS = {
    "mother": "A 34-year-old market trader in Kinshasa with three children. She is not against vaccines herself, but her mother-in-law, who runs the household, distrusts them since a neighbour's baby had a high fever after an injection. The clinic is two taxi-bus rides away and the staff mostly speak French, which she follows only partly.",
    "nurse_trust": "A 52-year-old man, a carpenter in Kinshasa. He trusts one local nurse who has treated his family for years and explains things in Lingala. He distrusts messages on WhatsApp and is unsure about the government. His church pastor once preached against a vaccination campaign, which troubled him.",
    "reluctant": "A 23-year-old student. Polite but brief and guarded; often answers in a few words or says he doesn't know. He declines to talk about his family. He opens up a little about rumours he sees on social media.",
}

PARTICIPANT = """You are playing a research participant in a spoken interview, for testing an interviewer. Stay in character:
{persona}

Speak {language}. {style}
Answer only what you are asked, the way a real person talks: one to three sentences, sometimes hesitant, sometimes drifting to what matters to you. Do not volunteer your whole story at once. Never mention that you are an AI or a test. {special}
Return JSON: `text` is what you say, `text_en` is its English translation."""

STYLES = {
    "ln": "Use everyday Kinshasa Lingala and, as people really do, now and then drop in a French word or a short French phrase. Do not switch fully to French.",
    "fr": "Use everyday Congolese French.",
    "en": "Use plain English.",
}
NAMES = {"ln": "Lingala", "fr": "French", "en": "English"}
SCHEMA = {"type": "object", "additionalProperties": False,
          "properties": {"text": {"type": "string"}, "text_en": {"type": "string"}},
          "required": ["text", "text_en"]}
GATES = {"ln": ("Ee, nandimi.", "Nazali na mbula 34."), "fr": ("Oui, j'accepte.", "J'ai 34 ans."),
         "en": ("Yes, I agree.", "I am thirty four.")}


async def participant_reply(model, system, dialogue, participant_model):
    for attempt in range(4):
        try:
            raw = await model._chat(system, {"conversation_so_far": dialogue[-12:]}, "participant", SCHEMA,
                                    max_tokens=600, timeout=30, temperature=0.7, model=participant_model)
            return " ".join(raw["text"].split()), raw["text_en"]
        except ProviderError as exc:
            if exc.status != 429 or attempt == 3:
                raise
            wait = min(60, float(exc.retry_after or 20)) + 1
            print(f"(participant model rate-limited; retrying in {wait:.0f} s)", flush=True)
            await asyncio.sleep(wait)


async def run(persona, language, max_turns, max_probes, special="", pace=10.0, participant_model="openai/gpt-oss-120b"):
    load_dotenv(override=False)
    async with aiohttp.ClientSession(trust_env=True) as http:
        model = build_interviewer(http)
        if model is None:
            raise SystemExit("Configure GROQ_API_KEY in .env to run a simulated conversation.")
        session = Interview(language=language)
        if max_probes:
            session.max_probes = max_probes
        system = PARTICIPANT.format(persona=PERSONAS[persona], language=NAMES[language],
                                    style=STYLES[language], special=special)
        dialogue, latencies = [], []

        def show(speaker, text, gloss=None, tag=""):
            print(f"\n{speaker}{tag}: {text}")
            if gloss and gloss != text:
                print(f"    EN: {gloss}")

        show("INTERVIEWER", session.start(), tag=" [greeting]")
        for gate in GATES[language]:
            show("PARTICIPANT", gate)
            reply, _ = await step(session, model, gate)
            show("INTERVIEWER", reply, tag=f" [{session.transcript[-1]['prompt_id']}]")
        dialogue.append({"speaker": "interviewer", "text": session.transcript[-1]["text"]})
        for _ in range(max_turns):
            if session.status != "active":
                break
            await asyncio.sleep(pace)  # stay inside the provider's tokens-per-minute limit
            text, gloss = await participant_reply(model, system, dialogue, participant_model)
            show("PARTICIPANT", text, gloss)
            dialogue.append({"speaker": "participant", "text": text})
            reply, llm = await step(session, model, text)
            entry = session.transcript[-1]
            if llm:
                latencies.append(llm["latency_ms"])
                session.latency.append({"kind": "turn", "llm": llm})
            tag = f" [{entry['prompt_id']}" + (f", {llm['status']} {llm['latency_ms']:.0f} ms" if llm else "") + "]"
            show("INTERVIEWER", reply, entry.get("gloss_en"), tag)
            dialogue.append({"speaker": "interviewer", "text": reply})
            await refresh_summary(session, model)
        analysis = await analyze_interview(session, model)
        record = session.record()
        record["verification"] = {"mode": "simulated_text_participant", "audio_measured": False,
                                  "persona": persona, "structural_validation": validate_record(record)}
        print("\n" + "=" * 70)
        print(f"status={session.status}  research_turns={len(session.answers)}  "
              f"objectives={ {k: v['status'] + '/' + str(v['closed_by']) for k, v in session.objectives.items()} }")
        if latencies:
            ordered = sorted(latencies)
            print(f"interviewer LLM latency: median {ordered[len(ordered)//2]:.0f} ms, max {ordered[-1]:.0f} ms over {len(ordered)} turns; "
                  f"applied {sum(1 for x in session.latency if x['llm']['status'] == 'applied')}/{len(latencies)}")
        if session.summary:
            print(f"running notes: {session.summary}")
        if analysis:
            print(f"\nsummary: {analysis['summary_en']}")
            for finding in analysis["findings"]:
                print(f"- {finding['theme']}: {finding['finding_en']}")
                for quote in finding["quotes"]:
                    print(f"      [{quote['transcript_index']}] \"{quote['quote']}\"")
            print(f"dropped quotes: {analysis['dropped_quotes']}")
        print("validation:", record["verification"]["structural_validation"])
        return record


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--persona", choices=PERSONAS, default="mother")
    parser.add_argument("--language", choices=["ln", "fr", "en"], default="ln")
    parser.add_argument("--max-turns", type=int, default=40)
    parser.add_argument("--max-probes", type=int, default=0, help="Override probes per objective (longer interviews).")
    parser.add_argument("--special", default="", help="Extra instruction for the simulated participant.")
    parser.add_argument("--pace", type=float, default=10.0, help="Seconds between turns, for provider rate limits.")
    parser.add_argument("--participant-model", default="openai/gpt-oss-120b",
                        help="Model that plays the participant; a different one from the interviewer keeps their quotas apart.")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    record = asyncio.run(run(args.persona, args.language, args.max_turns, args.max_probes, args.special, args.pace, args.participant_model))
    if args.output:
        args.output.write_text(json.dumps(record, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()

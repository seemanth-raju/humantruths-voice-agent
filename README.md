# Pipecat Lingala Voice Interview

A Dockerized Python voice agent, built with Pipecat, that runs a short qualitative research interview about **vaccine perceptions**. It speaks Lingala, follows occasional French, and can run in English for testing. It runs locally through browser WebRTC or a local audio harness.

The interview has a greeting, verbal consent and an 18+ check. It then holds an open conversation that follows what the participant says, handles interruptions, silence, skipping and withdrawal, and closes warmly. Every call produces a structured record with the transcript, findings linked to verbatim quotes, and latency measurements.

| Deliverable | Where |
|---|---|
| Walkthrough video, 4:54 | [examples/walkthrough.mp4](examples/walkthrough.mp4): a live English call, the call record, a live interruption (2:57), Lingala with a French interruption (3:30), and the design |
| Sample call (full voice pipeline, Lingala, simulated participant) | [examples/sample_voice_call_ln.json](examples/sample_voice_call_ln.json) · [report](examples/sample_voice_call_ln_report.json) · [41 s of audio with an interruption](examples/sample_voice_call_ln_interruption.m4a) |
| Full Lingala call with a French interruption (simulated participant) | [Audio, 4:34](examples/sample_full_call_ln_fr.m4a) · [transcript with English](examples/sample_full_call_ln_fr.md) · [record](examples/sample_full_call_ln_fr.json) |
| Verification | `./scripts/verify.sh`, about 620 tests, no credentials needed · [docs/EVALUATION.md](docs/EVALUATION.md) |
| Interview design | [docs/INTERVIEW_GUIDE.md](docs/INTERVIEW_GUIDE.md) · provider research: [docs/LINGALA_RESEARCH.md](docs/LINGALA_RESEARCH.md) |

## Design in one paragraph

**The protocol is separate from the conversation.** A deterministic Python policy ([app/interview.py](app/interview.py)) owns everything that must not vary: consent, eligibility, withdrawal, skipping, silence, the time limit, and which research objectives are still open. An LLM interviewer ([app/interviewer.py](app/interviewer.py)) decides *how* to explore the participant's perspective within those boundaries. It sees the objectives, rolling notes on the earlier conversation and the recent turns, and proposes the next question. The policy accepts the proposal only if it passes checks; otherwise a fixed question is spoken instead. Any finding in the record must cite the participant's exact words.

### Speech providers for Lingala

Few providers support Lingala, so I started from the ones that list it and tested on the exact model and endpoint the agent uses.

**Speech recognition: ElevenLabs Scribe v2 Realtime.** I built the agent on Gladia `solaria-1` first, then compared the two:

| | ElevenLabs | Gladia |
|---|---:|---:|
| Wrong letters, 8 synthetic Lingala clips | 8–9% | 17% |
| Final text after speech ends, one recorded English call | 0.3 s | 0.8 s |

Gladia also labelled Lingala as French and spelled it like French, which once switched the whole interview to French. Scribe needs help too: without a language hint, short Lingala answers came back as Hindi. It is therefore told the language and shown the agent's own greeting as context, never an expected answer, so it cannot be primed to hear a consent.

**Voice: ElevenLabs Eleven v3.** It is the ElevenLabs model whose language list includes Lingala, and the same voice can continue in French when the participant switches. The cost is speed: about 0.8 s to start speaking, against 0.2 s for Flash v2.5, which is used for English only. Meta's MMS has a Lingala voice that runs locally, but its licence is non-commercial, so I did not pursue it.

**What this does not show.** The test clips were spoken by ElevenLabs voices, which may favour ElevenLabs. No native speaker has judged the voice or the transcripts, and longer Lingala answers still contain many errors (see [Limitations](#limitations)). Before real use I would repeat the comparison with recordings of native speakers. The provider is a setting (`STT_PROVIDER`), so that needs no code change. More detail: [evaluation](docs/EVALUATION.md#4-recognition-elevenlabs-against-gladia) and [provider research](docs/LINGALA_RESEARCH.md).

### Other choices

| Choice | Reason |
|---|---|
| **Gemini 3.6 Flash** as interviewer | In a replay of misheard answers it noticed when one made no sense; two faster models did not. It costs about 1 s more per turn |
| **Python policy around the model** | Consent, age and withdrawal must not depend on a prompt |
| **Pipecat with a silent reply** | Waiting for the model overlaps with waiting for the participant, so patience costs little extra delay |

```mermaid
flowchart LR
    B[Browser WebRTC / audio harness] --> N0[VoxLock speaker isolation]
    N0 --> V[Silero VAD + Smart Turn]
    V --> S[ElevenLabs Scribe realtime STT]
    S --> P[Interview policy<br/>consent · 18+ · stop · skip<br/>silence · time · objectives]
    P -->|after both gates| L[LLM interviewer<br/>Gemini 3.6 Flash]
    L -->|proposal| P
    P --> T[ElevenLabs TTS]
    T --> B
    P -.background.-> N[Rolling notes · post-call findings]
    P --> D[(SQLite JSON record)]
```

### Designing for natural conversation

A pause can mean someone is still thinking. The agent starts preparing a question during the pause. If the participant keeps talking, it discards the unsaid question and joins the two parts of the answer. When the participant has finished, a brief “Mm-hm” can acknowledge them while the next question is being prepared.

In the [recorded English interview](examples/walkthrough.mp4) (see 2:46), both timers start when the participant stops speaking.

| What the participant hears | Median | Maximum |
|---|---:|---:|
| First sound, including acknowledgements | **1.4 s** | 1.7 s |
| Agent reply, excluding acknowledgements | **2.5 s** | 3.4 s |

Five of the nine timed turns included an acknowledgement. On the other four, the reply itself was the first sound. Reporting both timings shows how long the silence lasted and how long the participant waited for the reply.

## Quick start

Python 3.11.

```bash
./scripts/bootstrap.sh          # venv + dependencies
./scripts/verify.sh             # unit tests + scripted scenarios, no credentials needed
```

Live voice: copy `.env.example` to `.env` and set two keys: `ELEVENLABS_API_KEY` (speech in and out) and `GEMINI_API_KEY` (the interviewer). `GROQ_API_KEY` works instead of Gemini. Without either, the agent still works but asks the fixed fallback questions only. The first native run downloads a 74 MB speaker-isolation model; the Docker image already contains it.

```bash
./scripts/run.sh
```

| URL | What it is |
|---|---|
| http://127.0.0.1:7860/client/ | Pipecat's playground, Lingala/French profile |
| http://127.0.0.1:7860/english | Same agent, English only, microphone |
| http://127.0.0.1:7860/test/ | Plays WAV files into a real WebRTC track, for reproducible tests |

Headphones are best. After a call, `./scripts/review.sh` prints the conversation, English glosses, objective coverage, per-turn latency and findings, then validates the record.

### Docker

```bash
docker build -t humantruths-voice .
docker run --rm --env-file .env --network host -v "$PWD/data:/app/data" humantruths-voice
```

Then open http://127.0.0.1:7860/client/ or http://127.0.0.1:7860/english. With the Compose plugin installed, `docker compose up --build` does the same.

Verified on macOS with Colima: the image builds, and a WebRTC client on the Mac held a ten-turn English call with the agent in the container, with audio in both directions: consent, age, an answer, an unclear stop, a skip and a withdrawal. The saved record passed validation. That client was a script, not a browser, and the Compose file itself has not been run. Host networking is needed for WebRTC's UDP: on macOS use Colima (`colima start`) or Docker Desktop with host networking enabled. If the connection fails, use the native run above.

## How the interview works

**Gates.** The interview starts with an AI disclosure and asks for consent, then for age. Only a clear yes is consent: "Oui, bien sûr, pas de problème" counts, while a hedge, a condition, a worry or a question ("I think so, but I'm not sure", "I am confused", "Nayebi te", "I have a question first") gets the question again. An opening "yes" does not override what follows: only plain agreement may follow it, so "Yes, I can't consent", "Yes, tell me more" and "Yes, I would prefer to leave" are asked again. A clear no ends the call politely. The age check reads the participant's own age: "I'm under 18", "Je suis mineur" and "Nazali na mbula 17" close the call, and an age below 18 counts even next to "I'm an adult". "My son is 18", "I think I'm 18" and contradictory ages get the question again. Before both gates pass, the participant's words are not stored (only `[consent: yes]`-style markers), and no LLM is called.

**Objectives, not a script.** The study has four objectives: perceptions, experiences, trust and influence, and barriers. Each starts *unexplored*, becomes *exploring*, and ends *covered* or *skipped*. One answer can cover several. The interviewer marks an objective covered only with a verbatim quote from the participant, and the policy checks that quote against the transcript. The interviewer stays on an objective for at least `INTERVIEW_MIN_PROBES_PER_TOPIC` (2) answers and at most `INTERVIEW_MAX_PROBES_PER_TOPIC` (4): the fourth answer closes it. An objective closed by `probe_limit` or `fallback` was asked about but not judged covered by evidence, and the record says which. Quotes are matched on whole words ("trust doctors" is not a quote from "I distrust doctors"), and only turns recorded as answers can be cited, never a gate reply, a skip or a "repeat that". When every objective is closed, or the time limit is reached, the agent asks "anything else?", answers a last question if there is one, says goodbye and hangs up.

**What the model may and may not do.** The model may phrase the next question, choose which open objective to pursue, and follow unexpected but relevant threads, such as family decision-making, a pastor's warning, or doctors who only speak French. It may not:
- decide consent or eligibility,
- reopen a closed objective,
- ask a question it already asked,
- say more than one question,
- give advice or include links or instructions,
- end the interview.

If it thinks the participant wants to stop, the policy asks "Would you like to stop?" and the participant decides. Leading sentences that only restate the participant's answer are trimmed. Anything that fails these checks, times out (3.5 s for Gemini, 2.5 s for Groq) or errors falls back to the fixed question for that objective.

If the transcript makes no sense, the model says so and asks again in simpler words instead of building on a misheard phrase. It answers "who are you?" from a fixed description of the study, and says it cannot advise when asked about health.

**Participant control.** The agent understands phrases in English, French and Lingala, matched anywhere in a short turn:
- **Stop:** "je veux arrêter maintenant", "nalingi kotika".
- **Skip:** "I don't want to answer that", "leka motuna".
- **Repeat:** "zongela".

Withdrawal is checked before anything else in every phase. An explicit request ("Please end this call", "Stop recording", "I don't wish to continue", "Je veux arrêter", "Nalingi kotika") closes the call at once. "They should stop giving vaccines", "I want to stop taking vaccines", "I don't want to continue vaccinating my kids" and "I don't want to stop" are not withdrawals and stay research data. When it is not clear ("Stop, I'm tired", "Goodbye" in the middle of the interview), the agent asks "Would you like to stop?". The interview resumes only on a clear "no" or "continue"; an unclear reply is asked once more in plain words, and a second unclear reply closes the call as withdrawn, because continuing without a clear wish to continue is the worse mistake.

A skip ("Please skip this question", "Passez cette question", "Leka motuna oyo") is final. The policy closes the objective itself and no model is consulted for that turn, so a model cannot reopen a topic the participant declined. The record validator also rejects any record in which that happened.

**Silence.** Timers run only while the agent waits for the participant. After `INTERVIEW_IDLE_TIMEOUT_SECONDS` (8 s) it checks in gently. After a second silence it offers to repeat or move on. After a third it closes. At a gate, it re-asks the gate question instead.

**Turn-taking.** People pause in the middle of a thought, and an interviewer who jumps in is the fastest way to end a good answer.
- The agent prepares its reply silently as soon as the participant pauses, but speaks only after enough quiet: 1.4 s if the answer sounded finished, 2.5 s if it did not. Pipecat's local Smart Turn model and the wording decide which.
- If the participant carries on, the unheard reply is dropped and both parts become one answer.
- If the agent had just started speaking, it stops, takes the question back and records it under `withdrawn`.

**Interruptions.** While the agent speaks, 0.6 s of continuous voice stops it, without waiting for recognised words, which take one to two seconds to arrive. A shorter "wait", "stop", "attends" or "zela" stops it once recognised. A short "mm-hm" or "okay" does not. An interrupted prompt is marked `interrupted` in the record. "Repeat" after a check-in repeats the real question, not the check-in.

**Language.** The agent starts in Lingala. It follows the participant into French after two clearly French turns. Borrowed French words inside a Lingala sentence do not flip the language. An explicit "parlons français" switches language and repeats the current question.

**Long interviews.** `INTERVIEW_MAX_DURATION_SECONDS` defaults to 1800. The LLM sees only the last `INTERVIEW_HISTORY_TURNS` exchanges plus running notes; the full transcript is always stored. Older turns are folded into the notes in the background, off the speech path.

**After the call.** One background call produces an English summary, findings under open-ended theme names, and English glosses of each participant turn. A finding survives only if its quotes appear in the transcript. Findings with unsupported quotes are dropped, and the count is reported.

## The call record

One JSON document per call, stored in SQLite (`DATABASE_PATH`) and exported with `python -m app.export [--id ID]`. Main fields:

| Field | Contents |
|---|---|
| `status` | `completed`, `withdrawn`, `consent_declined`, `ineligible`, `no_response`, `disconnected` |
| `transcript` | Every turn in the original language, delivery state (`completed`/`interrupted`), source (`llm` or fixed) and English gloss |
| `objectives` | Status, how each was closed (`llm`, `probe_limit`, `fallback`, `participant`) and verbatim evidence with transcript index |
| `answers` | Each substantive participant turn, the objective it served, and a link to the transcript |
| `analysis` | Summary, findings with quotes, dropped-quote count |
| `latency` | Per turn: end of speech → committed turn, policy time, LLM time and outcome, → first TTS audio; provider TTFB |
| `interruptions`, `withdrawn`, `idle_events`, `language_switches` | What happened and when |
| `dropped_segments` | Phrases the recogniser inserted at pauses ("Thank you", "Mm-hmm"), left out of answers but kept here |

`python -m app.validation record.json` checks the record independently:
- no research data exists without both gates,
- every answer and quote appears in the transcript,
- a model-closed objective has evidence,
- a completed call closed every objective or hit its time limit,
- a skipped objective stayed skipped, and no evidence cites a skipped or unclear turn.

It does not judge language quality.

Examples (fictional, simulated participants): [voice call](examples/sample_voice_call_ln.json) and [text-only conversation](examples/sample_simulated_conversation_ln.json).

The [audio excerpt](examples/sample_voice_call_ln_interruption.m4a) is from that voice call (transcript entries 8 to 10). The male voice is the interviewer; the female voice is the simulated participant, who cuts in with "Ah, wait" just after the interviewer starts a question. The interviewer stops, listens and asks again. The excerpt was cleaned for listening: small gaps added by the test recorder were removed and the volume was levelled.

**Full call with a French interruption.** [Listen to the whole call](examples/sample_full_call_ln_fr.m4a) (4:34) or [read it with English translations](examples/sample_full_call_ln_fr.md). At 1:39 the simulated participant cuts in with "Attends, n'oublie pas que…" and slides from French back into Lingala. The interviewer stops 0.7 s later, in the middle of its question, and asks about what she said. I recorded two takes. This is the first; in the second, the question had already finished when the participant spoke, so there was no interruption to hear. The transcript page also lists what went wrong in this call.

## Testing

| Tool | What it exercises |
|---|---|
| `./scripts/verify.sh` | ~620 unit tests and scripted scenarios: gates, withdrawal/skip phrasing, silence, time limit, model guardrails (invented evidence, closed objectives, repeated questions, stop confirmation, late proposals after barge-in), real Pipecat frame flow |
| `./scripts/simulate.sh converse --persona mother --language ln` | The real interviewer against a model-played participant, with English glosses: lets someone without Lingala read the conversation. Personas: `mother`, `nurse_trust`, `reluctant` |
| `./scripts/simulate.sh voice_converse --persona mother` | The full voice pipeline with an unscripted participant: an LLM persona speaks through ElevenLabs into the real VAD, speech recognition, LLM interviewer and Eleven v3, including a barge-in. Writes `call.wav` (participant left, agent right), the record and a report |
| `./scripts/simulate.sh audio --scenario mixed` | Scripted synthetic audio through the same pipeline with the fixed fallback questions; regression for gates, switching and barge-in |
| `./scripts/simulate.sh audio --scenario control_en` | Consent, age, stop and skip spoken in ways that once went wrong; also `control_fr`, `control_ln`, `minor_en`, `minor_ln` |
| `./scripts/simulate.sh pauses` | Pauses in the middle of sentences, through live recognition: does the agent wait? |
| `python -m simulations.compare_stt RUN_DIR` | The same clips through ElevenLabs and Gladia |
| `/test/` page | Recorded WAVs into a live WebRTC call |

## Measured so far

From the sample call: Lingala, simulated participant, 5.0 minutes, completed. Method, other runs and caveats are in [docs/EVALUATION.md](docs/EVALUATION.md).

| Measure | Result |
|---|---:|
| **End of speech → first audio of the next question** | **3.6 s median** (max 4.4 s) |
| LLM interviewer, running while the agent stays quiet | 2.1 s median, 10 of 10 proposals applied |
| Interruption | participant talked over the start of a question; the question was taken back and both parts of the answer joined |
| Lingala word error rate, intended vs recognised | 0.46 (often word boundaries: "na ngai" → "nangai") |

English, three browser calls with a human speaker (2.7 to 4.4 minutes): all completed and the agent never spoke over the participant. In the latest call the first sound came 1.7 s after the participant stopped, and the question itself after 2.8 s (medians). About 1.4 s of that is deliberate quiet, so that a pause is not mistaken for the end of an answer. The first two calls also had silences of 7–9 s. Two causes were found and fixed, and the longest wait in the third call was 4.3 s.

These times run from the end of the participant's speech to the *start* of the agent's audio. They are not model time-to-first-token: the agent waits for the model's complete reply, because it is checked before it is spoken.

## Limitations

- **Short replies over the agent are ignored.** While the agent speaks, less than 0.6 s of voice or three words does not stop it, so that "mm-hm" does not. A two-word answer given during the greeting is therefore lost, and the silence check-in asks again.
- **After a skip the next question is a fixed one**, because no model is consulted on that turn. If every remaining objective already has an answer, the interview moves to its closing question.
- **Consent, age, stop and skip are recognised by phrase lists**, tested in three languages. At the gates, wording outside the lists is asked again, so garbled Lingala ages are repeated more often. Later in the interview it is treated as an answer unless the model notices, and then the participant is asked.
- **Lingala quality is unverified.** The fixed Lingala prompts are drafts, and generated questions can contain wrong or unnatural words. The English gloss is written by the same model, so it shows what was *meant*, not what was said. A native speaker must review both before this is used with participants.
- **Lingala recognition is still weak.** Longer answers contain many misspelled or wrongly split words. The interviewer usually follows the meaning, but it can misread who did what. Quote checks prove a quote is in the transcript, not that the transcript is right. Transcripts are stored as recognised, never corrected.
- **Findings need a human reader.** Quotes are checked against the transcript; the wording of summaries and findings is not. In one English call the participant called waiting among sick patients "pain", and the summary reported physical pain from the injection.
- The simulated participant is an LLM with a synthetic voice, from the same company as the recogniser. That may flatter recognition.
- The next question starts about 3 s after an English answer and nearly 4 s after a Lingala one, where both the model and the voice are slower. A short listening sound ("Mm-hm") covers part of the wait in most turns.
- Speech providers process audio before consent is recognised. The LLM receives research turns only after both gates. ElevenLabs and Google (or Groq) are external processors; retention terms must be settled before real research.
- Not built: phone calls (SIP), deployment, authentication, resuming after a disconnect.

## Repository layout

```text
app/interview.py     policy: gates, control, silence, time, objectives, proposal checks
app/interviewer.py   LLM interviewer, rolling notes, post-call analysis
app/protocol.py      objectives and fixed prompts (en/fr/ln)
app/language.py      consent/age/command parsing, language evidence
app/pipeline.py      Pipecat processors: turn-taking, silence timer, timing
app/turns.py         when a turn is finished, what may interrupt the agent
app/fillers.py       listening sounds
app/scribe.py        ElevenLabs recognition with Lingala context
app/validation.py    independent record validator
bot.py               pipeline assembly; app/server.py local WebRTC server
simulations/         text, frame, audio and simulated-participant harnesses
tests/               unit and Pipecat pipeline tests
```

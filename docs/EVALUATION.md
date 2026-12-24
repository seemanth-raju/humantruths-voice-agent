# Evaluation

What has been measured, how, and what it does and does not show. Lingala participants were always synthetic: scripted lines, or an LLM playing a persona. English was also tested by a human in the browser. No native Lingala speaker has reviewed any of this yet.

## 1. Automated checks (no credentials)

`./scripts/verify.sh` runs about 620 tests and six scripted scenarios. They cover:

- **Gates:** consent and age in English, French and Lingala. Natural phrasing such as "Oui, bien sûr, pas de problème" passes. Hedges such as "I think so, but I'm not sure" get the question again. Confusion, conditions and worries are never consent ("I am confused", "Je ne sais pas", "Nayebi te"). A leading "yes" counts only when plain agreement follows, so it does not override a refusal, an inability or a request for information. An age below 18 beats "I'm an adult", and doubtful or contradictory ages are asked again. Minors are closed out however they say it ("I'm under 18", "Je suis mineur", "not 18 yet"); someone else's age ("My son is 18") is asked again. Nothing is stored before both gates pass.
- **Participant control:** withdrawal anywhere in a short turn ("Je veux arrêter maintenant") in every phase. Explicit requests ("Please end this call", "Stop recording") close the call; "I don't want to stop" and "I want to stop taking vaccines" do not. An unclear reply to "Would you like to stop?" never resumes the interview. An unrelated negation does not hide a request to end ("We never stop working. Please end this call."). A skip is final: no model proposal can reopen it. Repeat after a silence check-in repeats the real question. "They should stop giving vaccines" stays research data.
- **Silence and time:** check-in, offer, close; at a gate, re-ask the gate; the time limit moves to wrap-up, also when the participant only asks for repeats, and a hard limit (`INTERVIEW_HARD_LIMIT_GRACE_SECONDS` after it) closes the call in any phase.
- **Model guardrails:**
  - coverage claimed with an invented quote is ignored; quotes match whole words only and only answer turns can be cited,
  - proposals for closed objectives are rejected, as are repeated questions and anything other than one question,
  - a detected withdrawal becomes a confirmation question, not a closed call,
  - a proposal that arrives after a barge-in is discarded,
  - the model is never called before both gates or for commands,
  - findings with unsupported quotes are dropped,
  - a summary or analysis computed for a turn that was later taken back is discarded, and background work still running when the call closes is cancelled.
- **Language:** a real garbled Gladia transcript of Lingala, labelled French, does not switch the interview to French. Two clearly French turns, or an explicit request, do.
- **Turn-taking:** an unfinished answer is held and joined with what follows; an unheard reply is dropped; "wait" stops the agent and "mm-hm" does not; final words survive an interruption; a late last phrase does not cause a long silence.
- **Real Pipecat frames:** barge-in marks the prompt interrupted, the LLM question reaches TTS, and silence triggers a spoken check-in.

## 2. Simulated conversations, text only (`simulate.sh converse`)

The real interviewer against an LLM participant (a different model) with a persona, plus English glosses so the conversation can be read.

| Run | Turns | LLM applied | LLM latency median / max | Notes |
|---|---:|---:|---:|---|
| Lingala, "mother" (before fixes) | 7 | 7 | 852 / 1203 ms | Found an unscripted barrier: doctors speak French. Two bugs found and fixed: an objective left mid-way was never revisited, and a closing answer starting with "Te, …" was dropped |
| English, "nurse_trust" | 15 | 15 | 603 / 1566 ms | Followed nurse vs WhatsApp, then a pastor's warning (unscripted). Echoed answers back and re-asked the opening question; both now handled in code |
| Lingala, "mother" (after fixes) | 11 | 10 | 581 / 2463 ms | No echo openings. 7 evidence-linked findings (fees, transport, mother-in-law as decision-maker). Still circled one topic for a few turns |

## 3. Sample call: full voice pipeline, Lingala, simulated participant

[examples/sample_voice_call_ln.json](../examples/sample_voice_call_ln.json) and its [report](../examples/sample_voice_call_ln_report.json). An LLM persona (a mother who sells at a market) writes each reply, and a separate ElevenLabs voice speaks it into paced 16 kHz audio. Everything after that is the production path, except the VoxLock filter, the listening sounds and the browser.

| Measure | Result |
|---|---:|
| Outcome | completed, Lingala throughout, 5.0 min |
| LLM questions applied | 10 / 10, median 2.1 s |
| Objectives | 3 closed by the model with evidence, 1 by the probe limit |
| Talking over the agent | question withdrawn, answer joined |
| End of speech → first audio of the question | 3.6 s median, 4.4 s max |
| Word error rate, intended vs recognised | 0.46 mean |
| Structural validation | passed |

What went well: the questions follow the story, from a neighbour's child with a fever, to who the participant trusts, to two taxi-buses and nurses who speak mostly French, and then to how the participant copes when they do not understand.

What did not:
- One question offered a choice ("hard or easy"), which the interviewer's instructions forbid. Code checks that there is exactly one question, not that it is open.
- One finding says the participant talks with "their mother, and their husband". The transcript says "mamaia mobali na ngai", the husband's mother. The quote is real; the reading of it is wrong.

### Compared with the version before the pre-submission review

Same persona and harness. The participant improvises, so these are single conversations, not a controlled comparison.

| | English before | English after | Lingala before | Lingala after |
|---|---:|---:|---:|---:|
| Length | 2.0 min | 4.5 min | 3.8 min | 5.0 min |
| LLM questions applied | 5 / 5 | 11 / 11 | 6 / 6 | 10 / 10 |
| End of speech → question, median | 2.9 s | 2.8 s | 3.8 s | 3.6 s |
| Longest wait | 3.4 s | 4.0 s | 4.4 s | 4.4 s |
| Word error rate | 0.06 | 0.06 | 0.54 | 0.46 |

The first runs after the review fixes closed three objectives early: when one reached its probe limit, the others were closed after a single answer. That fallback existed before and the exact probe limit made it more frequent. Now the interviewer continues with the open ones, which is why the calls are longer. Every later run explored all four.

### Spoken checks of consent, age, stop and skip

Scripted clips through live recognition (`simulate.sh audio --scenario control_en` and similar).

| Scenario | Result |
|---|---|
| English: "I am confused", "My son is eighteen", "I want to stop taking vaccines", "Stop, I'm tired" → "I'm not sure" → "Let's continue", skip, "Please end this call" | passed |
| French: the same kinds of phrase, ending in "Je veux arrêter l'entretien" | passed |
| Minor, English and Lingala | both turned away; Lingala only after a fix |
| Lingala: "Nayebi te", consent, age, an answer, skip, stop | 2 of 3 repeats passed; in the third, "Ee, nandimi" was heard as "Eén. Nandi meen" and the agent asked again |

These found a fault that text tests had missed. "Nayebi te" (I don't know) was recognised as "Naye bi, te" and ended the call as a refusal, and an age of 17 written "nambula zomi nansambo" was not understood. Split words are now rejoined, and words that were not understood before "te" lead to the question being asked again.

### Final code

| | English | Lingala |
|---|---:|---:|
| Length, outcome | 3.7 min, completed | 5.6 min, completed |
| LLM questions applied | 10 / 10 | 9 / 10 |
| End of speech → question, median | 2.9 s | 3.8 s |
| Longest wait | 3.5 s | 5.3 s |
| Word error rate | 0.07 | 0.83 (see below) |

Consent, age, a barge-in, all four objectives and structural validation passed in both. The scripted checks above also passed again in all three languages. Across the English runs on nearly identical code the median was 2.8 to 3.3 s and the longest wait 3.5 to 4.5 s; it follows the speed of the model's replies.

- **Two Lingala runs before this one did not finish.** Pipecat cancels a pipeline that has been idle for 300 s, and the harness's participant voice counted as idle, so the simulated participant fell silent after five minutes. Real calls are not affected: speech from either side resets that timer. The harness is fixed.
- **Recognition sometimes writes Lingala in Cyrillic.** The app spells it back in Latin letters before using it and the conversations continued normally, but the word error rate compares the raw text, so those runs score 0.8 to 0.9.
- **Question style is still a weakness.** The Lingala interviewer asked several yes/no or either/or questions ("is it easy or hard for you to go to the health center?").

After these runs, one more rule was corrected: "I don't wish to continue" now ends the interview, and "I don't want to continue vaccinating my kids" no longer does. Later, a live call showed that "Uh, yes, it's fine" was asked again at the consent question; hesitation sounds are now ignored at the consent and age questions, while "uh-uh" and an unfinished "Yes, um..." are still asked again. Everyday answers such as "Yes, ma'am", "Okay, yes" and "Sure" were added for the same reason. These changes are covered by unit tests; the voice runs and the Docker call were not repeated.

**Faster interruption, and a full Lingala call with a French interruption.** After a human tester found the agent slow to stop, 0.6 s of continuous voice now stops it, without waiting for recognised words. Two Lingala calls were then recorded with a participant told to cut in in French:

| | Take 1 ([published](../examples/sample_full_call_ln_fr.md)) | Take 2 |
|---|---:|---:|
| Length, outcome | 4.6 min, completed | 3.7 min, completed |
| Interruption | agent stopped 0.7 s after the participant started | none: the question had already finished |
| LLM questions applied | 7 / 7 | 5 / 7 |
| End of speech → question, median (longest) | 3.3 s (4.2 s) | 2.9 s (5.1 s) |
| Word error rate | 0.75 | 0.72 |

Both had to repeat a gate question twice (age in take 1, consent in take 2), because short or garbled Lingala answers were not recognised. In both, the findings misread "mama na mobali na ngai" (my mother-in-law).

**Docker.** A scripted WebRTC client held a ten-turn English call with the container: "I am confused" and "My son is 18" were asked again, "Stop, I'm tired" → "I'm not sure" was clarified, "Skip this question" skipped the objective, and "Please end this call" ended it as withdrawn. The record passed validation.

## 4. Recognition: ElevenLabs against Gladia

| Test | ElevenLabs Scribe realtime | Gladia solaria-1 |
|---|---:|---:|
| Lingala, 8 synthetic clips, character error | 8–9% | 17% |
| Recorded English call: final text after speech ends | 0.32 s | 0.80 s |
| Same call: "I'm 18" | correct | "I make it" |

The clips use ElevenLabs voices, which may favour ElevenLabs. Two settings mattered as much as the provider:

- **Pause length.** Pipecat finalises text after 0.2 s of quiet, which cut sentences into fragments. The recogniser then dropped phrases and invented "Mm-hmm" at the joins. On six English clips, waiting 0.5 s cut word errors from about 6% to 0.4% (one usable run at 0.5 s). In Lingala they fell from about 62% to 49% (averages of three and four runs).
- **Minimum speech.** A bare "Ee" (yes) was often too short for the voice detector. Lowering its threshold from 0.2 s to 0.1 s caught all six test utterances, with no extra triggers on a recorded human call.

## 5. English calls with a human in the browser

| | Call 1 | Call 2 | Call 3, after the fixes below |
|---|---:|---:|---:|
| Length, outcome | 4.4 min, completed | 3.8 min, completed | 2.7 min, completed |
| Agent spoke before the participant had finished | 0 | 0 | 0 |
| End of speech → first audio of the question, median | 2.7 s | 2.9 s | 2.8 s |
| Longest wait | 8.6 s | 7.8 s | 4.3 s |

In calls 2 and 3 the first sound of any kind came after 1.7 s (median), because a listening sound plays while the question is prepared.

The long waits had two causes. Pipecat's 5 s fallback ran when the last words arrived late; it is now 1 s. And when live and final text arrived within milliseconds of each other, Pipecat's interruption handling discarded the final text. Replaying 72 event timings, the old code lost words in 9 and the current code in none. The second is the likely cause in call 2, not a proven one. In call 3 the longest wait was one slow model reply (3.4 s, just inside the 3.5 s deadline). One call is encouraging, not proof.

Call 3 also showed two weaknesses. The participant said that waiting among sick patients was "pain"; the summary turned this into physical pain from the injection, which nobody said. Quotes are verified, the wording around them is not, so findings need a human reader. And one question was yes/no ("Was there anything about that hour of waiting that made it feel long or difficult?").

## 6. Latency

What happens between the participant's last word and the next question:

1. About 0.6 s: a 0.5 s pause ends the phrase and the final text arrives.
2. The model writes the next question, 2.0–2.5 s. The agent uses the same time to stay quiet, 1.4 s or 2.5 s, in case the participant is only pausing.
3. Speech synthesis starts: about 0.8 s for Lingala (Eleven v3) and 0.2 s for English (Flash v2.5).

All figures run to the *start* of the audio. The model's reply is checked before it is spoken, so its time-to-first-token does not help. A faster model would: two were about 1 s quicker but did not notice when a misheard answer made no sense, and that matters more here.

## 7. Earlier version: Gladia and Groq

The participant's words come from an LLM persona and are spoken with a separate ElevenLabs voice into paced 16 kHz PCM. Everything after that is the production path: Silero VAD, Gladia, policy, LLM interviewer, Eleven v3, and Pipecat interruptions. One turn talks over the start of the interviewer's next question.

Run 1 found two agent bugs, both fixed and covered by tests:

- **The interview switched to French.** Gladia labels Lingala as French and spells it like French ("est à la", "n'a pas"). The agent now follows into French only on request or after two clearly French turns.
- **The fallback re-asked an opening question** for a half-explored objective. It now closes that objective instead.

Run 2, with Gladia recognition and a Groq-hosted interviewer:

| Measure | Run 2 |
|---|---:|
| Outcome | completed, in Lingala throughout, 4.6 min |
| Interruptions | 2 (one deliberate barge-in, recovered) |
| LLM questions applied | 5 / 5, median 573 ms |
| Objectives | 3 closed by the model with evidence, 1 by probe limit |
| End of speech → committed turn | 1.29 s (every turn) |
| Committed turn → first agent audio | 1.16 s median (LLM + Eleven v3 time to first byte ≈ 0.75 s) |
| **End of speech → agent's voice** | **2.59 s median, 2.98 s max** |
| Word error rate, intended vs recognised | 0.79 mean |
| Structural validation | passed |

**Recognition is the weakest link.** Gladia's Lingala output is largely phonetic French spelling ("Mama Yangai Alinghi Koyeba" for "Mama ya ngai alingi koyeba"). Word error rate overstates the damage, because word boundaries are often all that is wrong. Even so, the interviewer usually understood the meaning and asked relevant follow-ups. But one post-call finding was wrong: it said "the participant's mother" was ill after an injection, when it was a neighbour's child. The quote check cannot catch this, because the quote really is in the (wrong) transcript. Findings drawn from Lingala ASR need human review.

Caveats: the participant's Lingala was written by an LLM and spoken by a non-native synthetic voice. Real speakers may be recognised better or worse.

## 8. Not yet verified

- Native-speaker review of the fixed Lingala prompts and of generated questions. Model glosses are not a check: in one earlier case the Lingala said "who is stealing your news" and the gloss said "who gives you information".
- Recognition of real Lingala speakers.
- A call from a browser to the Docker container. A scripted WebRTC client on the host completed a ten-turn call with the container (Colima, macOS).
- Interviews longer than about 5 minutes with audio. The text simulator and the time limit are the evidence for the 30-minute design.

Earlier results for the v1 fixed questionnaire are in [archive/EVALUATION_v1.md](archive/EVALUATION_v1.md).

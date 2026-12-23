# Lingala speech provider investigation

Goal: recognize Lingala with occasional French, preserve the original transcript, and speak natural Lingala. Provider claims below establish candidates, not measured quality.

## Shortlist

| Component | Candidate | Evidence | Practical decision |
|---|---|---|---|
| STT | Gladia live transcription | [Lingala real-time support](https://www.gladia.io/exclusive-languages/lingala-c97db) | First experiment: existing Pipecat Gladia adapter supports a language list and code-switching. Verify live API accepts Lingala and French (check exact language codes) and mixed utterances. |
| STT | ElevenLabs Scribe | [Supported languages](https://elevenlabs.io/docs/overview/capabilities/speech-to-text/) and [realtime language options](https://elevenlabs.io/docs/eleven-api/guides/how-to/speech-to-text/realtime/language-options) | Scribe lists Lingala (lin). Scribe v3 Live documents multilingual mode and secondary languages. Confirm Lingala is supported on the exact real-time endpoint and evaluate; new options may need a small adapter on pinned Pipecat. |
| TTS | ElevenLabs Eleven v3 | [Model languages](https://elevenlabs.io/docs/overview/models) lists Lingala (ln). [WebSocket documentation](https://elevenlabs.io/docs/eleven-api/guides/how-to/websockets/realtime-tts) excludes v3 on its ordinary TTS stream-input endpoint. | First experiment: Pipecat ElevenLabs HTTP streaming TTS with eleven_v3 and a suitable voice. One full prompt per request fits the deterministic policy. Validate time-to-first-audio and interruption. If unsuitable, consider the dialogue WebSocket API. |
| TTS | Meta MMS (local) | [MMS-TTS](https://huggingface.co/facebook/mms-tts), including model [mms-tts-lin](https://huggingface.co/facebook/mms-tts-lin). | Offline fallback for an evaluation demo if needed. Noncommercial CC BY-NC 4.0 model license; do not assume commercial deployment rights. Lingala/French pronunciation and quality require testing. |

English baseline remains Deepgram Nova-3 + Cartesia Sonic-3 for the initial integration; no evidence here that those exact models support Lingala. English alternates: Gladia STT + ElevenLabs Flash v2.5 TTS.

Do not select a provider just because it lists a language in a marketing page: language support must be confirmed for the exact model, endpoint and voice.

## Next steps

1. Add a Lingala interview script (native speaker review of greeting, consent, adult eligibility, neutral probes and close). Keep state transitions deterministic; add conservative affirmative/negative recognition in Lingala and French; clarify ambiguity.
2. Collect 10–15 short **synthetic/consenting** audio samples: Lingala-only, French-only, same-sentence combinations, background noise, hesitation, yes/no and age gates.
3. Measure STT word/character errors and gate classification accuracy separately; preserve text as spoken, not machine-translated. For each provider, capture actual provider metrics and VAD-to-first-audio.
4. Compare native speaker TTS intelligibility/naturalness, French loanwords, time-to-first-audio and audio cut-off when interrupted. Do not claim mixed-language success until tested.
5. Run full interviews (including declined consent, ineligible, and interrupted greeting), export examples, and record walkthrough.

Initial planning note: at this stage there were no provider calls or measured results. See the dated checkpoints below.

## Initial v4 validation checkpoint (historical, 2026-12-22)

- Gladia Connect US endpoint: https://us.api.gladia.io/v2/live. Session creation authenticated (HTTP 201); actual English streaming transcription verified through Pipecat.
- ElevenLabs model `eleven_v4`, user-selected voice, Pipecat HTTP streaming adapter: synthesized "Mbote! Sango nini?" into 16 kHz PCM. This proves audio generation, not native-speaker pronunciation quality.
- One synthetic English consent turn completed with both live providers and advanced to eligibility. See `examples/archive-v1-fixed-questionnaire/live_english_consent_smoke.json`. VAD-stop-to-first-audio 2431.94 ms on this one run; browser playback, full interview, Lingala STT and French code-switching remain untested.

## Multilingual checkpoint

Gladia Connect US accepted the default and explicit `solaria-1` requests with Lingala/French languages and code-switching enabled. The `solaria-3` request rejected the configuration, so we retained the tested model rather than relying on broad product language support. See [language detection](https://eu.docs.gladia.io/languages/language-detection/) and [model-specific languages](https://eu.docs.gladia.io/languages/supported-languages/). Actual Gladia transcription of a generated "Oui, nandimi" clip returned "Oui." and "Nandimi"; the runtime accepted the affirmative consent and advanced to eligibility. One clip is not evidence of general mixed-language recognition accuracy.

## Browser test follow-up

The first manual browser interview delivered audio but did not reliably recognize the operator's consent utterances. The original `ln/fr/en` detection scope was broader than required. Restrict the production demo to `ln/fr` with translation explicitly off; use the documented single-language diagnostic and replay script to compare difficult clips. Native-speaker references and measured recognition accuracy remain necessary before claiming quality.

A six-second participant-only excerpt from the opt-in synthetic demo was replayed through both modes. On this one clip, multilingual detection returned French (`Merci.`); forced Lingala returned `Zongana` and `Sousu` with `ln` labels. The intended utterance has not been independently confirmed, so this demonstrates sensitivity to language constraints, not measured accuracy or a faithful transcript. The original audio stays local and is not a committed example.


## Final model selection correction (2026-12-22)

The initial v4 trial returned PCM but did not establish Lingala support. The [current model-specific language list](https://elevenlabs.io/docs/help-center/other/what-languages-do-you-support) includes Lingala for v3, not the v4 family. The [streaming endpoint](https://elevenlabs.io/docs/api-reference/text-to-speech/stream) accepts `language_code` for supported models. The final multilingual adapter uses v3 with explicit `ln` and updates the setting to `fr` on a language switch; the pinned Pipecat adapter's v3 allowlist is patched for this field. English uses Flash v2.5 by default. The corrected full mixed and English calls both matched all expected transitions using identical participant clips from earlier runs. They do not establish native Lingala pronunciation or robust same-utterance recognition. See [evaluation](EVALUATION.md) for current timing, recognition and interruption limitations.


## Change of recogniser (2026-12-23)

Recognition moved from Gladia `solaria-1` to ElevenLabs `scribe_v2_realtime`. The live endpoint needs the three-letter code `lin`. Without a hint, short Lingala answers came back as Hindi; with it, some still came back in Cyrillic or Japanese script. Giving the agent's own greeting as `previous_text` and spelling Cyrillic back into Latin letters fixed most of this. Results are in the [evaluation](EVALUATION.md).
